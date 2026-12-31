"""Transactional ZIP -> ZIP Anvil editor. Never extract user-controlled paths."""

import math, shutil, struct, tempfile, time, uuid, zipfile, zlib
from collections import defaultdict
from pathlib import Path
from .capture import read_region
from .catalog import Catalog, RELEASES as VERSIONS
from .nbt import Compound as C, NBTList as L, loads_nbt, payload_bytes
from .schematic import BlockState

MIB = 1 << 20
DIMS = {"overworld": "", "the_nether": "DIM-1/", "the_end": "DIM1/"}


def inspect_world(path, catalog=None):
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        if len(entries) > 40000 or sum(i.file_size for i in entries) > 8192 * MIB:
            raise ValueError("存档过大，解压后上限 8 GiB / 40000 项")
        seen = set()
        levels = []
        for i in entries:
            n = i.filename
            if (
                n.casefold() in seen
                or i.flag_bits & 1
                or (i.external_attr >> 16) & 0o170000 == 0o120000
                or any(c in n for c in "\\:\0")
                or any(p in ("", ".", "..") for p in n.rstrip("/").split("/"))
            ):
                raise ValueError("压缩包包含重复、加密、链接或异常路径")
            seen.add(n.casefold())
            if n.split("/")[-1] == "level.dat":
                levels.append(n)
        if len(levels) != 1:
            raise ValueError("请压缩单个 Java 世界，需包含唯一的 level.dat")
        level = levels[0]
        if z.getinfo(level).file_size > 8 * MIB:
            raise ValueError("level.dat 过大")
        root = loads_nbt(z.read(level), max_bytes=32 * MIB)[1]
        data = root.get("Data", root)
        dv = data.get("DataVersion") or data.get("Version", {}).get("Id")
        rows = (catalog or Catalog()).rows
        version = next((k for k, row in rows.items() if row[2] is not None and dv == row[2]), None)
        if not version:
            raise ValueError(
                f"无法识别世界 DataVersion {dv}，请刷新版本列表并使用 26.1 系列起的已支持版本备份"
            )
        return dict(
            prefix=level[:-9],
            version=version,
            name=str(data.get("LevelName") or level[:-10] or "Java 世界")[:96],
        )


def set_tag(obj, key, val, kind):
    obj[key] = val
    obj.types[key] = kind


def entity_copy(tag):
    out = C(tag)
    set_tag(out, "UUID", list(struct.unpack(">4i", uuid.uuid4().bytes)), 11)
    for key in ("UUIDLeast", "UUIDMost"):
        out.pop(key, None)
    if "Passengers" in tag:
        out["Passengers"] = L([entity_copy(t) for t in tag["Passengers"]], 10)
    return out


def decode_states(states):
    """Read and validate a section without changing the underlying NBT."""
    palette = states["palette"]
    keys = [BlockState.from_nbt(t) for t in palette]
    if not 1 <= len(keys) <= 4096:
        raise ValueError("无效的区段调色板")
    bits = max(4, (len(keys) - 1).bit_length())
    per = 64 // bits
    words = states.get("data", [])
    cells = [0] * 4096
    if len(keys) > 1:
        if len(words) != (4095 // per) + 1:
            raise ValueError("存档区段长度不匹配")
        cells = [
            (words[i // per] >> (i % per * bits)) & ((1 << bits) - 1)
            for i in range(4096)
        ]
        if max(cells) >= len(keys):
            raise ValueError("区段方块索引损坏")
    return keys, cells


def section_index(pos):
    x, y, z = pos
    return (y % 16) * 256 + (z % 16) * 16 + x % 16


def change_states(states, updates, keep):
    palette = states["palette"]
    keys, cells = decode_states(states)
    ids = {s: i for i, s in enumerate(keys)}
    changed = set()
    for pos, state in updates:
        i = section_index(pos)
        if keep and not keys[cells[i]].is_air:
            continue
        if state not in ids:
            ids[state] = len(palette)
            entry = C(dict(Name=state.name), Name=8)
            if state.properties:
                props = dict(state.properties)
                set_tag(entry, "Properties", C(props, **{k: 8 for k in props}), 10)
            palette.append(entry)
        cells[i] = ids[state]
        changed.add(pos)
    if not changed:
        return changed
    # Compact unused entries and repack. Java discards padding at each long boundary.
    used = sorted(set(cells))
    remap = {v: i for i, v in enumerate(used)}
    states["palette"] = L([palette[i] for i in used], 10)
    if len(used) == 1:
        states.pop("data", None)
    else:
        bits = max(4, (len(used) - 1).bit_length())
        per = 64 // bits
        words = [0] * (4095 // per + 1)
        for i, v in enumerate(cells):
            words[i // per] |= remap[v] << (i % per * bits)
        set_tag(
            states, "data", [w - (1 << 64) if w >= 1 << 63 else w for w in words], 12
        )
    return changed


def section_updates(sections, updates, plan):
    by_y = defaultdict(list)
    for p in updates:
        by_y[p[1] // 16].append((p, plan.blocks[p]))
    for y, pairs in by_y.items():
        states = sections.get(y, {}).get("block_states")
        if not states:
            raise ValueError(f"目标缺少 Y={y} 区段，请检查高度或换用完整存档")
        yield states, pairs


def edit_chunk(chunk, updates, plan):
    sections = {s["Y"]: s for s in chunk["sections"]}
    changed = set()
    for states, pairs in section_updates(sections, updates, plan):
        changed.update(change_states(states, pairs, plan.config.replace_mode == "keep"))
    if not changed:
        return 0
    for key in ("block_ticks", "fluid_ticks", "block_entities"):
        if key in chunk or key == "block_entities":
            set_tag(
                chunk,
                key,
                L(
                    [
                        t
                        for t in chunk.get(key, [])
                        if tuple(t.get(k) for k in "xyz") not in changed
                    ],
                    10,
                ),
                9,
            )
    if plan.config.write_tiles:
        for p in sorted(changed):
            if p in plan.tiles:
                chunk["block_entities"].append(plan.tiles[p])
    chunk.pop("Heightmaps", None)
    set_tag(chunk, "isLightOn", 0, 1)
    for s in sections.values():
        for key in ("SkyLight", "BlockLight"):
            s.pop(key, None)
    return len(changed)


def append_chunk(file, coord, chunk):
    blob = zlib.compress(b"\x0a\0\0" + payload_bytes(10, chunk))
    record = struct.pack(">IB", len(blob) + 1, 2) + blob
    sectors = (len(record) + 4095) // 4096
    if sectors > 255:
        raise ValueError(f"区块 {coord} 超过单区块写入限制")
    slot = 4 * (coord[0] % 32 + 32 * (coord[1] % 32))
    with file.open("r+b") as f:
        size = f.seek(0, 2)
        if size % 4096 or size < 8192:
            raise ValueError("MCA 区域长度无效")
        f.write(record.ljust(4096 * sectors, b"\0"))
        f.seek(slot)
        f.write(struct.pack(">I", (size // 4096) * 256 + sectors))
        f.seek(4096 + slot)
        f.write(struct.pack(">I", int(time.time())))
    if read_region(file.parent, *coord) != chunk:
        raise ValueError(f"区块 {coord} 写入复核失败")


def layout(plan):
    blocks = defaultdict(list)
    entities = defaultdict(list)
    for p in plan.blocks:
        blocks[p[0] // 16, p[2] // 16].append(p)
    if plan.config.write_entities:
        for e in plan.entities:
            x, _, z = e["Pos"]
            pos = math.floor(x / 16), math.floor(z / 16)
            entities[pos].append(e)
            blocks.setdefault(pos, [])
    return blocks, entities


def region_targets(src, meta, dim, plan):
    names = set(src.namelist())
    base = meta["prefix"] + "dimensions/minecraft/" + dim + "/"
    if not any(n.startswith(base + "region/") for n in names):
        base = meta["prefix"] + DIMS[dim]
    targets = defaultdict(dict)
    for typ, group in zip(("region", "entities"), layout(plan)):
        for (x, z), items in group.items():
            targets[base + typ + f"/r.{x//32}.{z//32}.mca"][x, z] = items
    return targets


def stage_region(src, name, file, ent):
    """Use a single scratch region. Never extract a whole save or use ZIP paths."""
    if name in src.NameToInfo:
        with src.open(name) as a, file.open("wb") as b:
            shutil.copyfileobj(a, b, 256 * 1024)
    elif ent:
        file.write_bytes(bytes(8192))
    else:
        raise ValueError(f"找不到 {name}，请先生成目标区块")


def checked_chunk(file, coord, ent, version):
    try:
        chunk = read_region(file.parent, *coord, optional=ent)
    except FileNotFoundError:
        raise ValueError("目标含外置 .mcc 区块，暂不支持写入")
    if chunk is None:
        chunk = C(
            dict(
                Position=list(coord),
                DataVersion=version,
                Entities=L([], 10),
            ),
            Position=11,
            DataVersion=3,
            Entities=9,
        )
    if chunk.get("DataVersion", 0) != version:
        raise ValueError(
            f"区块 {coord} 与世界版本不一致，请先用同版本加载并保存该区域"
        )
    if ent:
        if tuple(chunk["Position"]) != coord:
            raise ValueError("实体区块位置不一致")
    else:
        if (chunk["xPos"], chunk["zPos"]) != coord or chunk.get(
            "Status", ""
        ).split(":")[-1] != "full":
            raise ValueError(f"区块 {coord} 未生成完毕或坐标不符")
    return chunk


def build_copy(archive, out, meta, dim, plan, progress, catalog=None):
    version = (catalog or Catalog()).resolve(meta["version"])[0]
    count = 0
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(archive) as src:
        targets = region_targets(src, meta, dim, plan)
        total = sum(map(len, targets.values()))
        step = 0
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as dst:
            for name, updates in targets.items():
                ent = name.split("/")[-2] == "entities"
                file = Path(tmp) / name.split("/")[-1]
                stage_region(src, name, file, ent)
                for coord, items in updates.items():
                    progress(step, total, "检查并写入副本 · 区块 " + str(coord))
                    chunk = checked_chunk(file, coord, ent, version)
                    if ent:
                        set_tag(
                            chunk,
                            "Entities",
                            L(
                                list(chunk["Entities"])
                                + [entity_copy(t) for t in items],
                                10,
                            ),
                            9,
                        )
                    else:
                        count += edit_chunk(chunk, items, plan)
                    if items:
                        append_chunk(file, coord, chunk)
                    step += 1
                dst.write(file, name)
                file.unlink()
            remaining = [
                i
                for i in src.infolist()
                if i.filename not in targets
                and i.filename != meta["prefix"] + "session.lock"
            ]
            size = sum(i.file_size for i in remaining)
            copied = 0
            for i in remaining:
                # Already packed region/backup files usually gain little from another compression pass.
                info = zipfile.ZipInfo(i.filename, i.date_time)
                info.file_size = i.file_size
                info.compress_type = (
                    zipfile.ZIP_STORED
                    if i.compress_type == zipfile.ZIP_STORED
                    or i.compress_size >= i.file_size * 0.99
                    else zipfile.ZIP_DEFLATED
                )
                with src.open(i) as a, dst.open(info, "w") as b:
                    while buf := a.read(512 * 1024):
                        b.write(buf)
                        copied += len(buf)
                        if dst.fp.tell() > 1536 * MIB:
                            raise ValueError("结果超过 1.5 GiB，请缩小世界备份")
                        progress(
                            copied // MIB, max(1, size // MIB), "封装存档副本 · MiB"
                        )
        if out.stat().st_size > 1536 * MIB:
            raise ValueError("结果超过 1.5 GiB，请缩小世界备份")
        progress(1, 1, "复核 ZIP 完整性")
        with zipfile.ZipFile(out) as check:
            total = sum(i.file_size for i in check.infolist())
            verified = 0
            for entry in check.infolist():
                with check.open(entry) as stream:
                    while buf := stream.read(512 * 1024):
                        verified += len(buf)
                        progress(
                            verified // MIB, max(1, total // MIB), "复核存档副本 · MiB"
                        )
    return f"副本已生成 · 写入 {count} 格，跳过 {len(plan.blocks)-count} 格，新增 {len(plan.entities) if plan.config.write_entities else 0} 个实体"
