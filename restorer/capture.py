"""Read-only capture from the local Java Agent or a modern Anvil dimension."""

from __future__ import annotations
import io
import json
import math
from pathlib import Path
import shutil
import threading
import time
import uuid
import zlib

from .nbt import NBTList, load_nbt, read_nbt_stream
from .schematic import BlockState
from .studio import bounds
from .writer import encode

ROOT = Path.home() / ".lr-studio" / "capture-v3"
phone = None
LIMIT = 64 * 1024 * 1024

from .contents import CONTAINERS, inventory_unknown


def clients():
    result = []
    for f in ROOT.glob("*/status.json"):
        try:
            if (
                f.parent.is_symlink()
                or not f.parent.name.isdigit()
                or abs(time.time() - f.stat().st_mtime) > 8
            ):
                continue
            item = json.loads(f.read_text("utf8"))
            result.append(dict(item, pid=f.parent.name))
        except (ValueError, TypeError, OSError):
            continue
    return result


_menu_lock = threading.Lock()


def menu_action(req):
    with _menu_lock:
        peer = next(
            (
                c
                for c in clients()
                if c.get("session") == req.get("session")
                and c["pid"] == str(req.get("pid"))
            ),
            None,
        )
        if not peer or peer["mode"] != "multiplayer" or peer["busy"]:
            raise ValueError("请先连接多人游戏，并等待上次任务结束")
        action = req.get("action")
        if action not in ("record", "clear"):
            raise ValueError("未知的容器操作")
        if action == "record" and (
            not peer.get("menu") or peer["menu"] != req.get("menu")
        ):
            raise ValueError("容器窗口已变化，请重新检查")
        base = ROOT / peer["pid"]
        token = uuid.uuid4().hex
        job = base / token
        job.mkdir(mode=0o700)
        try:
            item = dict(
                id=token,
                session=peer["session"],
                menu=peer.get("menu"),
                action=action,
                expires=int(time.time() * 1000) + 5000,
            )
            tmp = job / "menu.tmp"
            tmp.write_text(json.dumps(item), encoding="utf8")
            if phone:
                phone("MENU", peer["pid"], job, item)
            else:
                tmp.replace(base / "menu.json")
            reply = job / "menu-result.json"
            for _ in range(60):
                if phone:
                    phone("PULL", peer["pid"], job)
                if reply.is_file():
                    result = json.loads(reply.read_text("utf8"))
                    if "error" in result:
                        raise ValueError(result["error"])
                    return result
                time.sleep(0.1)
            raise ValueError("容器记录超时，请保持原版容器界面打开")
        finally:
            if phone:
                phone("END", peer["pid"], job)
            shutil.rmtree(job, ignore_errors=True)


def stop_client(req):
    for c in clients():
        if c["pid"] == str(req.get("pid")) and c["session"] == req.get("session"):
            if c["busy"]:
                raise ValueError("请先取消正在进行的采集")
            if phone:
                phone("STOP", c["pid"], payload=c["session"])
            else:
                (ROOT / c["pid"] / "stop").write_text(c["session"], encoding="utf8")
            return {"ok": True}
    raise ValueError("游戏会话已变化，请刷新采集端")


def chunks(lo, hi):
    if math.prod(b - a + 1 for a, b in zip(lo, hi)) > 250000:
        raise ValueError("单次采集上限 25 万格")
    out = [
        (x, z)
        for x in range(lo[0] // 16, hi[0] // 16 + 1)
        for z in range(lo[2] // 16, hi[2] // 16 + 1)
    ]
    if len(out) > 128:
        raise ValueError("选区最多横跨 128 个区块")
    return out


def positions(lo, hi, x, z):
    for y in range(lo[1], hi[1] + 1):
        for k in range(max(z * 16, lo[2]), min(z * 16 + 15, hi[2]) + 1):
            for i in range(max(x * 16, lo[0]), min(x * 16 + 15, hi[0]) + 1):
                yield (i, y, k)


def read_region(path, x, z, optional=False):
    file = path / f"r.{x//32}.{z//32}.mca"
    if optional and not file.exists():
        return None
    if not file.is_file():
        raise ValueError(f"缺少区块文件 {file.name}")
    with file.open("rb") as stream:
        stream.seek(((x % 32) + (z % 32) * 32) * 4)
        address = stream.read(4)
        if len(address) != 4:
            raise ValueError("Anvil 区域头不完整")
        if not any(address) and optional:
            return None
        off = int.from_bytes(address[:3], "big")
        if off < 2 or not address[3]:
            raise ValueError(f"区块 {x},{z} 尚未生成")
        stream.seek(off * 4096)
        length = int.from_bytes(stream.read(4), "big")
        kind = stream.read(1)
        if not kind or not 1 <= length <= (address[3] * 4096 - 4):
            raise ValueError("Anvil 区块长度异常")
        kind = kind[0]
        if kind & 128:
            with (path / f"c.{x}.{z}.mcc").open("rb") as ext:
                data = ext.read(LIMIT + 1)
            kind &= 127
        else:
            data = stream.read(length - 1)
            if len(data) != length - 1:
                raise ValueError("区块被截断")
    if kind in (1, 2):
        d = zlib.decompressobj(31 if kind == 1 else 15)
        data = d.decompress(data, LIMIT + 1)
        if not d.eof:
            raise ValueError("区块压缩数据不完整或过大")
    elif kind != 3:
        raise ValueError(f"未支持的 Anvil 压缩格式 {kind}，可改用游戏内采集")
    if len(data) > LIMIT:
        raise ValueError("区块数据超过 64 MiB")
    return read_nbt_stream(io.BytesIO(data), max_bytes=LIMIT)[1]


def offline(path, lo, hi, x, z):
    data = read_region(path / "region", x, z)
    if (
        data.get("DataVersion", 0) < 2860
        or (data.get("xPos"), data.get("zPos")) != (x, z)
        or "sections" not in data
    ):
        raise ValueError(f"区块 {x},{z} 版本或坐标不匹配，需现代 Java 版 Anvil 存档")
    if data.get("Status", "").split(":")[-1] != "full":
        raise ValueError(f"区块 {x},{z} 尚未生成完毕")
    sections = {}
    for section in data["sections"]:
        block = section.get("block_states")
        if not block:
            continue
        palette = [BlockState.from_nbt(t) for t in block["palette"]]
        if not palette:
            raise ValueError("区块调色板为空")
        bits = max(4, (len(palette) - 1).bit_length())
        sections[section["Y"]] = (palette, bits, block.get("data", []))
    states = {}
    for p in positions(lo, hi, x, z):
        a, b, c = p
        if b // 16 not in sections:
            raise ValueError(f"缺少 Y={b//16} 区段，请核对选区高度和存档格式")
        palette, bits, words = sections[b // 16]
        idx = (b % 16) * 256 + (c % 16) * 16 + a % 16
        word, j = divmod(idx, 64 // bits)
        k = 0 if len(palette) == 1 else (words[word] >> (j * bits)) & ((1 << bits) - 1)
        states[p] = palette[k]
    tile_positions = {tuple(t[k] for k in "xyz") for t in data["block_entities"]}
    for p, state in states.items():
        if (
            state.name.startswith("minecraft:")
            and (
                state.name.split(":")[-1] in CONTAINERS
                or state.name.endswith("_shulker_box")
            )
            and p not in tile_positions
        ):
            raise ValueError(f"存档中的容器 {p} 缺少方块实体，已停止采集")
    edata = read_region(path / "entities", x, z, True)
    if edata is not None and tuple(edata["Position"]) != (x, z):
        raise ValueError("实体区块坐标不匹配")
    return (
        states,
        data["block_entities"],
        edata["Entities"] if edata is not None else [],
        data["DataVersion"],
    )


def unpack(part, lo, hi, x, z, remote):
    reply = part["Reply"]
    if (reply.get("chunkX"), reply.get("chunkZ")) != (x, z) or reply.get("Task") != (
        "BulkEntityReply" if remote else "LocalReply"
    ):
        raise ValueError("回复的区块或采集方式不匹配")
    palette = [BlockState.from_nbt(t) for t in part["Palette"]]
    points = list(positions(lo, hi, x, z))
    indices = part["Indices"]
    if len(points) != len(indices) or any(not 0 <= n < len(palette) for n in indices):
        raise ValueError("方块数据不完整")
    blocks = {p: palette[k] for p, k in zip(points, indices)}
    required = {points[i] for i in part["Expected"]}
    tiles = reply["TileEntities"]
    received = {tuple(t[k] for k in "xyz") for t in tiles}
    if not required <= received:
        raise ValueError(
            f"服务端未返回 {len(required-received)} 个方块实体，如 {min(required-received)}。已停止，未按空箱处理"
        )
    if (received & blocks.keys()) - required:
        raise ValueError("方块与实体不一致，采集时世界可能已变化")
    entities = reply["Entities"]
    if remote:
        for t in entities:
            # Servux rewrites only the top-level Pos to be relative to the requested slab.
            t["Pos"] = NBTList(
                [v + d for v, d in zip(t["Pos"], (x * 16, lo[1], z * 16))], 6
            )
    return blocks, tiles, entities


def inside(p, lo, hi):
    return len(p) == 3 and all(a <= v < b + 1 for v, a, b in zip(p, lo, hi))


def identity(t):
    if "UUID" in t:
        return str(t["UUID"])
    if "entityId" in t:
        return ("runtime", t["entityId"])
    return None


def normalize(entities, lo, hi):
    seen = set()
    output = []

    def riders(t):
        for rider in t.get("Passengers", []):
            k = identity(rider)
            if k is not None:
                seen.add(k)
            riders(rider)

    for t in entities:
        if inside(t["Pos"], lo, hi) and t.get("id") != "minecraft:player":
            riders(t)
    for t in entities:
        if t.get("id") == "minecraft:player" or not inside(t["Pos"], lo, hi):
            continue
        key = identity(t)
        if key is not None and key in seen:
            continue
        if key is not None:
            seen.add(key)
        t.pop("entityId", None)
        output.append(t)
    return output


class Capture:
    def __init__(self):
        self.lock = threading.Lock()
        self.info = {"state": "idle"}
        self.data = None
        self.stop = threading.Event()

    def status(self):
        with self.lock:
            return self.info.copy()

    def mark(self, **kw):
        with self.lock:
            self.info.update(kw)

    def cancel(self):
        self.stop.set()
        return self.status()

    def download(self, token):
        with self.lock:
            if self.info.get("id") != token or self.data is None:
                raise ValueError("采集已过期或尚未完成")
            return self.data

    def start(self, req, app=None, *, transient=False):
        lo, hi = bounds(req)
        parts = chunks(lo, hi)
        source = req.get("source")
        if source == "rcon":
            from . import remote_capture

            world = remote_capture.prepare(req, app, lo, hi)
            mode = "rcon"
        elif source == "disk":
            world = Path(str(req.get("world") or "")).expanduser()
            if not req.get("world") or not (world / "region").is_dir():
                raise ValueError("请选择含 region 子目录的维度目录")
            if not (world / "entities").is_dir():
                raise ValueError("找不到 entities 目录，请提供完整的维度备份")
            mode = "disk"
        else:
            world = next(
                (
                    c
                    for c in clients()
                    if c["pid"] == str(source) and c["session"] == req.get("session")
                ),
                None,
            )
            if not world:
                raise ValueError("游戏会话已变化，请刷新采集端")
            mode = world["mode"]
            if mode == "multiplayer":
                mode = req.get("protocol")
                if mode == "vanilla" and world.get("canQuery") is False:
                    raise ValueError("游戏未报告原版 NBT 权限，请刷新或改用可见数据")
                if mode not in ("servux", "vanilla", "visible"):
                    raise ValueError("请选择多人采集协议")
            if (
                mode not in ("servux", "integrated", "vanilla", "visible")
                or world["busy"]
            ):
                raise ValueError("该采集端不可用或正忙")
        token = uuid.uuid4().hex
        with self.lock:
            if self.info["state"] == "running":
                raise ValueError("已有采集任务正在运行")
            self.data = None
            self.info = dict(
                state="running",
                mode=mode,
                id=token,
                total=len(parts),
                done=0,
                message="正在读取选区",
                lo=lo,
                hi=hi,
            )
            self.stop.clear()
        threading.Thread(
            target=self.run, args=(token, mode, world, lo, hi, parts, transient), daemon=True
        ).start()
        return self.status()

    def run(self, token, mode, world, lo, hi, parts, transient=False):
        directory = None
        try:
            if mode == "rcon":
                from . import remote_capture

                return remote_capture.run(self, world, lo, hi, parts)
            blocks, tiles, entities = {}, {}, []
            versions = set()
            if mode != "disk":
                parent = ROOT / world["pid"]
                directory = parent / token
                directory.mkdir(mode=0o700)
                request = dict(
                    session=world["session"],
                    mode=mode,
                    id=token,
                    low=lo,
                    high=hi,
                    expires=int(time.time() * 1000) + 15000,
                )
                tmp = directory / "job.tmp"
                tmp.write_text(json.dumps(request), encoding="utf8")
                if phone:
                    phone("JOB", world["pid"], directory, request)
                else:
                    tmp.replace(parent / "request.json")
                last = None
                while True:
                    self.check()
                    if phone:
                        phone("PULL", world["pid"], directory)
                    if (directory / "error.json").exists():
                        raise ValueError(
                            json.loads((directory / "error.json").read_text("utf8"))[
                                "error"
                            ]
                        )
                    if (directory / "done.json").exists():
                        break
                    n = sum(1 for _ in directory.glob("*.nbt"))
                    progress = directory / "progress.json"
                    queries = (
                        json.loads(progress.read_text("utf8"))["queries"]
                        if mode == "vanilla" and progress.is_file()
                        else 0
                    )
                    if (n, queries) != last:
                        last = n, queries
                        deadline = time.monotonic() + 25
                        self.mark(
                            done=n,
                            message=(
                                "等待服务端返回区块"
                                if mode == "servux"
                                else (
                                    f"正在逐项查询原版 NBT，已收到至少 {queries} 条"
                                    if mode == "vanilla"
                                    else (
                                        "采集客户端可见数据"
                                        if mode == "visible"
                                        else "内置服务端采集中"
                                    )
                                )
                            ),
                        )
                    if time.monotonic() > deadline:
                        raise ValueError(
                            "采集超时，请保持游戏运行、退出暂停菜单并检查服务端权限"
                        )
                    time.sleep(0.15)
                result = json.loads((directory / "done.json").read_text("utf8"))
                if (
                    result["count"] != len(parts)
                    or result["session"] != world["session"]
                ):
                    raise ValueError("会话或区块数不匹配")
                versions.add(result["version"])
            for i, (x, z) in enumerate(parts):
                self.check()
                if directory:
                    _, part = load_nbt(directory / f"{x}_{z}.nbt", max_bytes=LIMIT)
                    states, bes, mobs = unpack(part, lo, hi, x, z, mode == "servux")
                else:
                    states, bes, mobs, version = offline(world, lo, hi, x, z)
                    versions.add(version)
                blocks.update(states)
                for t in bes:
                    p = tuple(t[k] for k in "xyz")
                    if inside(p, lo, hi):
                        if p not in states or states[p].is_air:
                            raise ValueError(f"{p} 的方块实体与方块不一致")
                        tiles[p] = t
                entities.extend(mobs)
                self.mark(
                    message="正在核对数据", done=len(parts) if directory else i + 1
                )
            if len(versions) != 1:
                raise ValueError(
                    "选区内存档数据版本不一致，请使用统一版本保存的备份或游戏内采集"
                )
            entities = normalize(entities, lo, hi)
            version = versions.pop()
            data = encode(
                blocks,
                lo,
                hi,
                version,
                "Studio Visible (Partial)" if mode == "visible" else "Studio Capture",
                tiles=tiles,
                entities=entities,
            )
            self.check()
            slots = sum(len(t.get("Items", [])) for t in tiles.values())
            with self.lock:
                self.data = data
                self.info.update(
                    state="ready",
                    message="采集完成",
                    tiles=len(tiles),
                    entities=len(entities),
                    slots=slots,
                    unknown=sum(inventory_unknown(t) for t in tiles.values()),
                    missing=[list(p) for p, t in tiles.items() if inventory_unknown(t)][
                        :100
                    ],
                    version=version,
                    blocks=sum(not s.is_air for s in blocks.values()),
                )
        except Exception as exc:
            self.mark(
                state="cancelled" if self.stop.is_set() else "error",
                message=str(exc) or "采集失败",
            )
        finally:
            if mode == "disk" and transient:
                shutil.rmtree(world, ignore_errors=True)
            if directory and directory.is_dir():
                if phone:
                    phone("END", world["pid"], directory)
                shutil.rmtree(directory, ignore_errors=True)

    def check(self):
        if self.stop.is_set():
            raise ValueError("采集已取消")


def compare(snapshot, token, app, plan_id):
    """Compare the last complete selection without replacing the user's edited plan."""
    from collections import Counter
    from .schematic import LitematicSchematic
    from .nbt import payload_bytes

    with app._lock:
        if app.plan is None or plan_id != app.plan_id:
            raise ValueError("请先在编辑器打开要核对的投影")
        plan = app.plan
    info = snapshot.status()
    if info.get("records"):
        raise ValueError("记录包没有完整方块信息，不能比较投影")
    if (
        tuple(info.get("lo", ())) != plan.world_min
        or tuple(info.get("hi", ())) != plan.world_max
    ):
        raise ValueError("请先点「取当前投影范围」，按相同世界坐标重新采集")
    reg = LitematicSchematic.loads(snapshot.download(token)).regions["Studio"]

    def absolute(p):
        return tuple(x + d for x, d in zip(p, plan.world_min))

    live_tiles = {absolute([t[k] for k in "xyz"]): t for t in reg.tiles}
    differences = Counter()
    examples = []

    def record(key, p, detail):
        differences[key] += 1
        if len(examples) < 150:
            examples.append(f"{key}  {p}  {detail}")

    for b in reg.iter_blocks():
        p = absolute((b.x, b.y, b.z))
        state = plan.blocks.get(p)
        if state is None:
            continue
        if b.state != state and not (state.is_air and b.state.is_air):
            record("方块或状态", p, f"{state.command()} → {b.state.command()}")

    def items(t):
        return sorted(payload_bytes(10, s) for s in t["Items"])

    for p, t in plan.tiles.items():
        other = live_tiles.get(p)
        if other is None:
            record("缺少方块实体", p, t.get("id", "?"))
        elif inventory_unknown(t) or inventory_unknown(other):
            record("库存待确认", p, "至少一方缺少 Items")
        elif "Items" in t and "Items" in other and items(t) != items(other):
            record(
                "库存差异",
                p,
                f"{len(t['Items'])} → {len(other['Items'])} 条，含槽位、数量及组件",
            )

    def groups(entities):
        return Counter(e.get("id", "?") for e in entities)

    a, b = groups(plan.entities), groups(reg.entities)
    for name in sorted(set(a) | set(b)):
        if a[name] != b[name]:
            record("实体数量", name, f"{a[name]} → {b[name]}")
    return dict(counts=differences, rows=examples)
