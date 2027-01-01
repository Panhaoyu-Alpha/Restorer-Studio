"""Read-only construction reports over the full plan, never the sampled model."""
from collections import Counter
from math import floor, prod

from .writer import encode


def flags(plan, pos, state):
    x, y, z = pos
    name = state.name.removeprefix("minecraft:")
    if state.is_air:
        yield "clear"
        return
    if ":" in name:
        yield "custom"
    if pos in plan.tiles:
        yield "tile"
    if name in {"command_block", "chain_command_block", "repeating_command_block",
                "structure_block", "jigsaw", "spawner", "trial_spawner", "tnt"}:
        yield "special"
    if name in {"water", "lava", "bubble_column"} or ("waterlogged", "true") in state.properties:
        yield "fluid"
    if name in {"sand", "red_sand", "gravel", "dragon_egg", "suspicious_sand",
                "suspicious_gravel", "anvil", "chipped_anvil", "damaged_anvil"} or name.endswith("_concrete_powder"):
        base = plan.blocks.get((x, y - 1, z))
        if not base or base.is_air or base.name in ("minecraft:water", "minecraft:lava"):
            yield "fall"
    if name.startswith("redstone_") or name in {"observer", "piston", "sticky_piston",
            "repeater", "comparator", "dispenser", "dropper", "hopper", "lever", "target"}:
        yield "circuit"


def report(plan, previous, req, lo, hi):
    mode = req.get("mode")
    page = req.get("page", 0)
    if type(page) is not int or not 0 <= page <= 2_000_000:
        raise ValueError("页码无效")
    size = 40
    start = size * page
    rows = []
    totals = Counter()
    counts = Counter()
    total = solid = 0
    kind = req.get("kind", "")
    material = req.get("material", "")
    if mode == "change" and previous is None:
        raise ValueError("尚无可比较的上一步编辑")
    if mode == "change":
        lo = tuple(map(min, lo, previous.world_min))
        hi = tuple(map(max, hi, previous.world_max))
    if mode not in ("layers", "chunks", "check", "find", "change", "palette"):
        raise ValueError("请选择检查项目")

    def found(p, label):
        nonlocal total
        if start <= total < start + size:
            rows.append([list(p), label])
        total += 1

    def inside(p):
        return lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1] and lo[2] <= p[2] <= hi[2]

    for p, state in plan.blocks.items():
        if not inside(p):
            continue
        if mode == "check":
            tags = tuple(flags(plan, p, state))
            totals.update(tags)
            if tags and (not kind or kind in tags):
                found(p, state.command())
        elif mode == "change":
            old = previous.blocks.get(p)
            if old != state:
                totals["added" if old is None else "changed"] += 1
                found(p, (old.command() if old else "未规划") + " → " + state.command())
        elif not state.is_air:
            solid += 1
            if mode == "find":
                if state.name == material:
                    found(p, state.command())
            else:
                key = p[1] if mode == "layers" else (p[0] // 16, p[2] // 16) if mode == "chunks" else state.name
                counts[key] += 1
                if len(counts) > 100_000:
                    raise ValueError("分组超过 10 万项，请缩小选区")
    if mode == "change":
        for p, old in previous.blocks.items():
            if p not in plan.blocks and inside(p):
                totals["removed"] += 1
                found(p, old.command() + " → 未规划")
    if counts:
        total = len(counts)
        items = counts.most_common() if mode == "palette" else sorted(counts.items())
        rows = items[start:start + size]
    return dict(rows=rows, total=total, size=size, totals=totals, solid=solid,
                levels=sorted(counts) if mode == "layers" else [])


def export_box(plan, lo, hi, version, name, bare):
    if prod(b - a + 1 for a, b in zip(lo, hi)) > 4_000_000:
        raise ValueError("导出包围盒超过 400 万格，请缩小选区")

    def inside(p):
        return all(a <= n <= b for n, a, b in zip(p, lo, hi))

    blocks = {p: s for p, s in plan.blocks.items() if inside(p) and not s.is_air}
    tiles = {} if bare else {p: t for p, t in plan.tiles.items() if p in blocks}
    entities = [] if bare else [t for t in plan.entities if inside(map(floor, t["Pos"]))]
    if not blocks and not entities:
        raise ValueError("选区内没有可导出的方块或实体")
    return encode(blocks, lo, hi, version, name, tiles, entities)


def pattern(op, pos, lo, hi, spacing):
    """Return 0 to preserve, 1 for the main block or 2 for the accent."""
    x, y, z = (n - a for n, a in zip(pos, lo))
    w, h, d = (b - a + 1 for a, b in zip(lo, hi))
    if op == "frame":
        return sum((x in (0, w-1), y in (0, h-1), z in (0, d-1))) >= 2
    if op == "checker":
        return 1 + (x // spacing + z // spacing) % 2
    if op == "bands":
        return 1 + (y // spacing) % 2
    if op == "pillars":
        return x % spacing == 0 and z % spacing == 0
    if op == "stairs":
        return y == (x * h // w)
    if op == "gable":
        return y == (min(x, w-1-x) * (h-1) // max(1, (w-1)//2))

    def within(i, j, k):
        height = (2*j+1-h)/h if op == "globe" else (j+.5)/h if op == "dome" else 0
        return ((2*i+1-w)/w)**2 + ((2*k+1-d)/d)**2 + height**2 <= 1

    return within(x,y,z) and not (
        within(x-1,y,z) and within(x+1,y,z) and within(x,y,z-1) and within(x,y,z+1)
        and within(x,y+1,z) and (op == "dome" or within(x,y-1,z))
    )


PATTERNS = {"frame", "checker", "bands", "pillars", "stairs", "gable", "globe", "dome", "tube"}
