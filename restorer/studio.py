"""Edits only affect the active build plan. Reads never send commands."""

from collections import Counter
from dataclasses import replace
from itertools import product
from math import prod, floor
import re
import uuid

from . import fieldbook
from .agent_executor import AgentExecutor
from .contents import shifted, tile_at, inspect
from .planner import plan_commands, create_plan, PlacementConfig
from .schematic import BlockState, LitematicSchematic
from .world_filter import parse_world_block_text
from .writer import encode, structure

AIR = BlockState("minecraft:air")


def point(raw):
    if (
        not isinstance(raw, list)
        or len(raw) != 3
        or any(type(n) != int or abs(n) > 30000000 for n in raw)
    ):
        raise ValueError("请输入三个有效整数坐标")
    return tuple(raw)


def bounds(req):
    a, b = point(req.get("a")), point(req.get("b"))
    return tuple(map(min, a, b)), tuple(map(max, a, b))


def cells(lo, hi, limit=500000):
    if prod(b - a + 1 for a, b in zip(lo, hi)) > limit:
        raise ValueError(f"单次选区最多 {limit:,} 格，请缩小范围")
    return product(*(range(a, b + 1) for a, b in zip(lo, hi)))


def state_of(text):
    match = re.fullmatch(
        r"((?:[a-z0-9_.-]+:)?[a-z0-9_./-]+)(?:\[([a-z0-9_]+=[a-z0-9_-]+(?:,[a-z0-9_]+=[a-z0-9_-]+)*)\])?",
        str(text or "").strip(),
    )
    if not match:
        raise ValueError("请填写方块 ID，例如 stone 或 oak_log[axis=y]")
    name, props = match.groups()
    return BlockState.from_nbt(
        {
            "Name": name,
            "Properties": dict(s.split("=") for s in props.split(",")) if props else {},
        }
    )


def edit(plan, req):
    op = req.get("op")
    lo, hi = bounds(req)
    src = plan.blocks

    def inside(p):
        return all(a <= n <= b for a, n, b in zip(lo, p, hi))

    selected = {p: v for p, v in src.items() if inside(p)}
    out = src.copy()
    tiles = plan.tiles.copy()
    entities = list(plan.entities)

    def anchor(t):
        return tuple(map(floor, t["Pos"]))

    moving = [t for t in entities if inside(anchor(t))]
    if op in ("move", "omit"):
        entities = [t for t in entities if not inside(anchor(t))]
    if op == "crop":
        entities = moving
    if op == "move":
        for p in selected:
            tiles.pop(p, None)
    extra = []
    if op == "merge":
        source = LitematicSchematic.loads(req["file"])
        if source.data_version != req["version"]:
            extra.append("合并了不同数据版本，导出沿用主投影版本，未进行方块 ID 转换")
        other = create_plan(
            source, PlacementConfig(center=lo, rotation=req["rotation"])
        )
        extra.extend(other.warnings)
        out.update(other.blocks)
        for p in other.blocks:
            tiles.pop(p, None)
        tiles.update(other.tiles)
        entities.extend(other.entities)
    elif op == "orient":
        direction = req.get("direction")
        if direction not in ("north", "east", "south", "west", "x", "y", "z"):
            raise ValueError("方向无效")
        key = "axis" if len(direction) == 1 else "facing"
        for p, v in selected.items():
            props = dict(v.properties)
            if key in props and props[key] not in ("up", "down"):
                props[key] = direction
                out[p] = BlockState(v.name, tuple(sorted(props.items())))
    elif op in fieldbook.PATTERNS:
        spacing = req.get("spacing", 1)
        if type(spacing) != int or not 1 <= spacing <= 256:
            raise ValueError("间距需为 1 至 256 的整数")
        if op == "stairs" and hi[1] - lo[1] > hi[0] - lo[0]:
            raise ValueError("台阶的 X 跨度不能小于高度")
        main = state_of(req.get("block"))
        accent = state_of(req.get("accent")) if op in ("checker", "bands") else main
        for p in cells(lo, hi):
            index = fieldbook.pattern(op, p, lo, hi, spacing)
            if index:
                out[p] = main if index == 1 else accent
    elif op == "line":
        a, b = point(req["a"]), point(req["b"])
        length = max(abs(x - y) for x, y in zip(a, b))
        if length > 50000:
            raise ValueError("线段过长")
        new = state_of(req.get("block"))
        for i in range(length + 1):
            pos = tuple(x + round(i * (y - x) / max(1, length)) for x, y in zip(a, b))
            out[pos] = new
    elif op == "crop":
        out = selected
    elif op == "omit":
        for p in selected:
            del out[p]
    elif op in ("move", "copy", "stack"):
        d = point(req.get("delta"))
        times = int(req.get("times", 1)) if op == "stack" else 1
        if not 1 <= times <= 128 or len(selected) * times > 2000000:
            raise ValueError("最多重复 128 次，复制总量不超过 200 万格")
        if op == "move":
            for p in selected:
                del out[p]
        if len(moving) * times > 100000:
            raise ValueError("复制实体超过 10 万")
        for k in range(1, times + 1):
            entities.extend(shifted(t, tuple(k * v for v in d)) for t in moving)
            for p, v in selected.items():
                target = point([n + k * t for n, t in zip(p, d)])
                out[target] = v
                tiles.pop(target, None)
                if p in plan.tiles:
                    tiles[target] = tile_at(plan.tiles[p], target)
    elif op == "replace":
        mask = state_of(req.get("mask"))
        new = state_of(req.get("block"))
        for p, v in selected.items():
            if v.name == mask.name and (not mask.properties or mask == v):
                out[p] = new
    elif op in ("fill", "walls", "shell", "ball", "cylinder", "clear", "hollow"):
        new = AIR if op in ("clear", "hollow") else state_of(req.get("block"))
        for p in cells(lo, hi):
            edge = [x in (a, b) for x, a, b in zip(p, lo, hi)]
            if op == "walls" and not (edge[0] or edge[2]):
                continue
            if op == "shell" and not any(edge):
                continue
            if op == "hollow" and (any(edge) or p not in selected):
                continue
            if (
                op in ("ball", "cylinder")
                and sum(
                    ((2 * x - a - b) / (b - a + 1)) ** 2
                    for j, (x, a, b) in enumerate(zip(p, lo, hi))
                    if op == "ball" or j != 1
                )
                > 1
            ):
                continue
            out[p] = new
    else:
        raise ValueError("未识别操作")
    tiles = {
        p: t
        for p, t in tiles.items()
        if p in out
        and not out[p].is_air
        and (op in ("move", "stack", "copy", "merge") or out[p].name == src[p].name)
    }
    if (not out and not entities) or (
        out == src and tiles == plan.tiles and entities == plan.entities
    ):
        raise ValueError("没有变化或结果为空，请检查选区和参数")
    if len(out) > 2000000:
        raise ValueError("计划超过 200 万格")
    from itertools import chain

    def positions():
        return chain(out, map(anchor, entities))

    low = tuple(min(p[j] for p in positions()) for j in range(3))
    high = tuple(max(p[j] for p in positions()) for j in range(3))
    # Preserve empty margins used to align a schematic on re-import.
    if op not in ("crop", "move"):
        low = tuple(map(min, low, plan.world_min))
        high = tuple(map(max, high, plan.world_max))
    if op == "merge":
        low = tuple(map(min, low, other.world_min))
        high = tuple(map(max, high, other.world_max))
    cmds, f, s, n = plan_commands(out, plan.config, tiles, entities)
    materials = Counter(v.name for v in out.values() if not v.is_air)
    notes = list(dict.fromkeys(plan.warnings + extra))
    if sum(materials.values()) < len(out):
        if plan.config.replace_mode == "keep":
            raise ValueError("仅放置到空气模式无法清除方块")
        notes.append("计划包含空气，执行时将清除对应位置的方块")
    if low[1] < -64 or high[1] > 319:
        notes.append("编辑后超出常见世界高度")
    return replace(
        plan,
        blocks=out,
        tiles=tiles,
        entities=entities,
        world_min=low,
        world_max=high,
        commands=cmds,
        materials=materials,
        fill_count=f,
        setblock_count=s,
        filled_blocks=n,
        warnings=list(dict.fromkeys(notes)),
    )


def scan(req, points):
    executor = AgentExecutor(
        int(req.get("pid") or 0), java_path=str(req.get("jdk_path") or "")
    )
    try:
        executor.start()
        if not executor.ping().get("in_world"):
            raise ValueError("请先进入世界")
        for i in range(0, len(points), 800):
            batch = points[i : i + 800]
            result = executor.query_world_blocks(batch)
            if len(result) != len(batch):
                raise ValueError("方块读取不完整")
            for p, text in zip(batch, result):
                parsed = parse_world_block_text(text)
                yield p, (
                    BlockState(parsed[0], tuple(sorted(parsed[1].items())))
                    if parsed
                    else None
                )
    finally:
        executor.close()


def verify(plan, req):
    counts = Counter()
    rows = []
    for p, v in scan(req, list(plan.blocks)):
        target = plan.blocks[p]
        if v is None:
            kind = "未知"
        elif v == target or v.is_air and target.is_air:
            kind = "一致"
        elif v.is_air:
            kind = "缺失"
        elif target.is_air:
            kind = "多余"
        elif v.name == target.name:
            kind = "状态错误"
        else:
            kind = "方块错误"
        counts[kind] += 1
        if kind != "一致" and len(rows) < 2000:
            rows.append([kind, *p, target.command(), v.command() if v else "?"])
    return dict(counts=counts, rows=rows)


def studio(app, req):
    op = req.get("op")
    with app._lock:
        app._ensure_not_building()
        if op == "capture":
            lo, hi = bounds(req)
            version = int(req.get("version") or 0)
            if not 1631 <= version < 2**31:
                raise ValueError("请填写游戏存档 DataVersion")
            blocks = dict(scan(req, list(cells(lo, hi, 250000))))
            if None in blocks.values():
                raise ValueError("有未加载或无法读取的方块，请靠近选区重试")
            return encode(blocks, lo, hi, version, "Capture")
        plan = app.plan
        if plan is None or req.get("id") != app.plan_id:
            raise ValueError("预演已过期，请重新生成")
        if op in ("report", "selection"):
            lo, hi = bounds(req)
            if op == "report":
                return fieldbook.report(plan, app.history[-1] if app.history else None, req, lo, hi)
            partial = app.schematic.name == "Studio Visible (Partial)"
            return fieldbook.export_box(plan, lo, hi, app.schematic.data_version,
                app.schematic.name if partial else "Studio Selection", req.get("bare") is True)
        if op == "structure":
            return structure(plan, app.schematic.data_version)
        if op == "inspect":
            return {"rows": inspect(plan)}
        if op == "save":
            return encode(
                plan.blocks,
                plan.world_min,
                plan.world_max,
                app.schematic.data_version,
                name="Studio Visible (Partial)" if app.schematic.name == "Studio Visible (Partial)" else "Studio",
                tiles=plan.tiles,
                entities=plan.entities,
            )
        if op == "verify":
            return verify(plan, req)
        if op == "model":
            step = max(1, (len(plan.blocks) + 23999) // 24000)
            return dict(
                step=step,
                markers=[
                    [*p, t.get("id", plan.blocks[p].name), "tile"]
                    for p, t in list(plan.tiles.items())[:2000]
                ]
                + [
                    [*map(floor, t["Pos"]), t.get("id", "?"), "entity"]
                    for t in plan.entities[:2000]
                ],
                cells=[
                    [*p, v.name]
                    for i, (p, v) in enumerate(plan.blocks.items())
                    if i % step == 0 and not v.is_air
                ],
            )
        if op == "policy":
            cfg = replace(
                plan.config,
                write_tiles=req.get("write_tiles") is True,
                write_entities=req.get("write_entities") is True,
            )
            cmds, f, s, n = plan_commands(plan.blocks, cfg, plan.tiles, plan.entities)
            app.plan = replace(
                plan,
                config=cfg,
                commands=cmds,
                fill_count=f,
                setblock_count=s,
                filled_blocks=n,
            )
            app.plan_id = uuid.uuid4().hex
            return dict(
                app.plan.summary(),
                plan_id=app.plan_id,
                undo=len(app.history),
                redo=len(app.redo),
            )
        if op == "merge":
            if not isinstance(req.get("file"), bytes):
                raise ValueError("请选择要合并的投影")
            req["version"] = app.schematic.data_version
        history, redo = app.history, app.redo
        if op in ("undo", "redo"):
            source, dest = (history, redo) if op == "undo" else (redo, history)
            if not source:
                raise ValueError("没有更多历史记录")
            dest.append(plan)
            old = source.pop()
            if old.config != plan.config:
                cmds, f, s, n = plan_commands(
                    old.blocks, plan.config, old.tiles, old.entities
                )
                old = replace(
                    old,
                    config=plan.config,
                    commands=cmds,
                    fill_count=f,
                    setblock_count=s,
                    filled_blocks=n,
                )
            app.plan = old
        else:
            changed = edit(plan, req)
            history.append(plan)
            redo.clear()
            while len(history) > 1 and (
                len(history) > 20 or sum(len(h.blocks) for h in history) > 2000000
            ):
                history.pop(0)
            app.plan = changed
        app.plan_id = uuid.uuid4().hex
        return dict(
            app.plan.summary(), plan_id=app.plan_id, undo=len(history), redo=len(redo)
        )
