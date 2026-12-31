"""Read-only RCON capture. No console text or selectors supplied by the browser."""

import gzip
import io
import json
import math
import re
import socket
import time
import zipfile

from . import java_remote
from .capture import inside, normalize, positions
from .contents import CONTAINERS, inventory_unknown
from .nbt import Compound, NBTList, payload_bytes
from .snbt_reader import Reader, parse
from .studio import state_of
from .world_copy import DIMS
from .catalog import Catalog
from .writer import encode

MAX_CELLS = 4096
MAX_ENTITIES = 128
MAX_TEXT = 12 * 1024**2


def prepare(req, app, lo, hi):
    if req.get("authorized") is not True:
        raise ValueError("请先确认有权使用此服务器的 RCON 读取选区")
    version, dim = req.get("version"), req.get("dim")
    if (
        not isinstance(version, str)
        or not isinstance(dim, str)
        or dim not in DIMS
    ):
        raise ValueError("请选择受支持的版本和维度")
    catalog=getattr(app,"catalog",None) or Catalog()
    dv=catalog.resolve(version)[0]
    if math.prod(b - a + 1 for a, b in zip(lo, hi)) > MAX_CELLS:
        raise ValueError("RCON 逐格读取每次最多 4096 格，请缩小选区")
    bottom, top = (-64, 319) if dim == "overworld" else (0, 255)
    if not bottom <= lo[1] <= hi[1] <= top:
        raise ValueError("选区超出该维度的原版建造高度")
    password = req.get("password")
    if (
        not isinstance(password, str)
        or not password
        or "\0" in password
        or len(password.encode()) > 1400
    ):
        raise ValueError("请输入有效的 RCON 密码")
    server = java_remote.endpoint(req)
    if server["load"]:
        raise ValueError("只读采集不能强制加载区块")
    types = set()
    for name in re.split(r"[,，\s]+", str(req.get("entity_types", "")).strip()):
        if name:
            types.add(name.removeprefix("minecraft:"))
    blocks = None
    if req.get("output") == "plan":
        with app._lock:
            plan = app.plan
            if not plan or req.get("plan_id") != app.plan_id:
                raise ValueError("请先生成投影预演并重新取范围")
            if plan.world_min != lo or plan.world_max != hi:
                raise ValueError("请点「取当前投影范围」，并核对投影的实际世界坐标")
            if app.schematic.data_version != dv:
                raise ValueError(
                    "参照投影数据版本与服务器不同，请使用同版本可见数据投影"
                )
            blocks = {p: b for p, b in plan.blocks.items() if not b.is_air}
            if not blocks or not all(inside(p, lo, hi) for p in blocks):
                raise ValueError("参照投影缺少有效方块")
            for block in set(blocks.values()):
                if (
                    not block.name.startswith("minecraft:")
                    or state_of(block.command()) != block
                    or len(block.command()) > 800
                ):
                    raise ValueError("仅可核对原版方块和有效状态")
            types.update(
                str(t.get("id", "")).removeprefix("minecraft:") for t in plan.entities
            )
    elif req.get("output") != "records":
        raise ValueError("请选择采集输出格式")
    if len(types) > 16 or any(
        n == "player" or not re.fullmatch("[a-z0-9_]{1,64}", n) for n in types
    ):
        raise ValueError("仅支持最多 16 种原版非玩家实体，使用英文 ID 并以逗号分隔")
    return dict(
        catalog=catalog, data_version=dv,
        server=server,
        version=version,
        dim=dim,
        password=password,
        types=sorted(types),
        blocks=blocks,
    )


def block_data(reply, p):
    if reply == "The target block is not a block entity":
        return None
    marker = " has the following block data: "
    prefix, ok, raw = reply.partition(marker)
    if not ok or prefix != ", ".join(map(str, p)):
        raise ValueError(
            f"{p} 未返回可识别的原版方块实体回执，请检查权限、区块和英文反馈"
        )
    tag = parse(raw)
    if not isinstance(tag.get("id"), str) or any(
        tag.types.get(k) != 3 or tag[k] != v for k, v in zip("xyz", p)
    ):
        raise ValueError(f"{p} 的方块实体坐标或 ID 不完整")
    if "Items" in tag and not isinstance(tag["Items"], NBTList):
        raise ValueError("库存标签类型不正确")
    return tag


def entity_data(ask, prefix, name, lo, hi, remaining):
    # /data omits the root entity id. Constrain each query to a single type.
    region = ",".join(f"{k}={v},d{k}={b-v}" for k, v, b in zip("xyz", lo, hi))
    selector = f"@e[type=minecraft:{name},{region},limit={remaining+1}]"
    count = ask(prefix + "if entity " + selector)
    if count in ("Test failed", "Test failed. Count: 0"):
        return []
    m = re.fullmatch("Test passed,? count: ([0-9]+)", count, re.I) or re.fullmatch(
        r"Test passed\. Count: ([0-9]+)", count
    )
    if not m:
        raise ValueError(f"无法核对 {name} 的数量，请检查实体 ID 和版本")
    n = int(m[1])
    if n > remaining:
        raise ValueError("选区内目标实体超过 128 个，请缩小范围")
    if not n:
        return []
    raw = ask(prefix + "as " + selector + " run data get entity @s")
    reader = Reader(raw)
    result = []
    marker = " has the following entity data: "
    for _ in range(n):
        j = raw.find(marker, reader.i)
        if j < 0:
            raise ValueError("实体数量发生变化或返回不完整，请重新采集")
        reader.i = j + len(marker)
        tag = reader.compound()
        pos = tag.get("Pos")
        if (
            not isinstance(pos, NBTList)
            or len(pos) != 3
            or pos.item_type != 6
            or not all(math.isfinite(x) for x in pos)
        ):
            raise ValueError("实体位置缺失或无效")
        if tag.get("id", "minecraft:" + name) != "minecraft:" + name:
            raise ValueError("实体类型变化")
        tag["id"] = "minecraft:" + name
        tag.types["id"] = 8
        if inside(pos, lo, hi):
            result.append(tag)
    if reader.peek():
        raise ValueError("实体数量与回执不一致，请重试")
    return result


def archive(job, lo, hi, tiles, entities):
    doc = Compound(
        dict(
            DataVersion=job["data_version"],
            Dimension="minecraft:" + job["dim"],
            Min=list(lo),
            Max=list(hi),
            BlockEntities=NBTList(tiles.values(), 10),
            Entities=NBTList(entities, 10),
        ),
        DataVersion=3,
        Dimension=8,
        Min=11,
        Max=11,
        BlockEntities=9,
        Entities=9,
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("records.nbt", gzip.compress(b"\x0a\0\0" + payload_bytes(10, doc)))
        z.writestr("records.json", json.dumps(doc, ensure_ascii=True, indent=2))
        z.writestr(
            "README.txt",
            "Restorer Studio · RCON 只读记录。records.nbt 为保留标签类型的复合 NBT，records.json 用于查看。\n"
            "不含普通方块和朝向，不能当作结构文件、存档或投影导入。\n查询的实体类型："
            + (", ".join(job["types"]) or "未选择实体")
            + "\n",
        )
    return buf.getvalue()


def run(capture, job, lo, hi, parts):
    server = job["server"]
    tiles, entities = {}, []
    blocks = job["blocks"]
    password = job.pop("password")
    capture.mark(message="核对游戏版本，尚未连接管理端口")
    capture.check()
    java_remote.ping(server, job["version"], job["catalog"])
    capture.check()
    prefix = f'execute in minecraft:{job["dim"]} '
    total = math.prod(b - a + 1 for a, b in zip(lo, hi))
    used = 0
    last = 0
    with socket.create_connection((server["host"], server["port"]), timeout=10) as sock:
        remote = java_remote.Console(sock)
        capture.check()
        remote.send(password, 3)
        del password

        def ask(command):
            nonlocal used, last
            # Keep at most one outstanding request and cap command rate.
            capture.stop.wait(max(0, last + 0.05 - time.monotonic()))
            capture.check()
            last = time.monotonic()
            reply = remote.send(command)
            used += len(reply.encode())
            if used > MAX_TEXT:
                raise ValueError("RCON 采集文本超过 12 MiB，请缩小选区")
            return reply

        for x, z in parts:
            if ask(prefix + f"if loaded {16*x} {lo[1]} {16*z}") != "Test passed":
                raise ValueError(f"区块 {x},{z} 未加载或无法核实，未改变加载状态")
        i = 0
        for x, z in parts:
            for p in positions(lo, hi, x, z):
                capture.mark(
                    message=f"读取方块实体 · 已找到 {len(tiles)} 个",
                    done=i,
                    total=total,
                )
                xyz = " ".join(map(str, p))
                if blocks is not None:
                    block = blocks.get(p)
                    expected = block.command() if block else "minecraft:air"
                    verdict = ask(prefix + f"if block {xyz} {expected}")
                    if verdict != "Test passed":
                        if block or not any(
                            ask(prefix + f"if block {xyz} minecraft:{air}")
                            == "Test passed"
                            for air in ("cave_air", "void_air")
                        ):
                            raise ValueError(
                                f"参照投影与服务器在 {p} 不匹配，已停止。请刷新投影或改选记录包"
                            )
                    if not block:
                        i += 1
                        continue
                tile = block_data(ask(prefix + "run data get block " + xyz), p)
                if tile is not None:
                    tiles[p] = tile
                elif blocks is not None and (
                    block.name.split(":")[-1] in CONTAINERS
                    or block.name.endswith("_shulker_box")
                ):
                    raise ValueError(f"参照容器 {p} 未返回方块实体，未按空箱处理")
                i += 1
        for name in job["types"]:
            capture.mark(message="读取实体 · " + name, done=total, total=total)
            entities.extend(
                entity_data(ask, prefix, name, lo, hi, MAX_ENTITIES - len(entities))
            )
    capture.check()
    entities = normalize(entities, lo, hi)
    version = job["data_version"]
    if blocks is None:
        data = archive(job, lo, hi, tiles, entities)
    else:
        data = encode(
            blocks,
            lo,
            hi,
            version,
            "Studio RCON (Reference)",
            tiles=tiles,
            entities=entities,
        )
    unknown = [list(p) for p, t in tiles.items() if inventory_unknown(t)]
    info = dict(
        message="RCON 只读采集完成",
        version=version,
        done=total,
        total=total,
        tiles=len(tiles),
        entities=len(entities),
        slots=sum(len(t.get("Items", [])) for t in tiles.values()),
        blocks=len(blocks or {}),
        unknown=len(unknown),
        missing=unknown[:100],
        records=blocks is None,
        entityTypes=job["types"],
    )
    with capture.lock:
        capture.check()
        capture.data = data
        capture.info.update(state="ready", **info)
