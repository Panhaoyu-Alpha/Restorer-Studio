"""Read-only comparison of an exact, positioned plan with a Java save backup."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from .world_copy import (
    checked_chunk, decode_states, region_targets, section_index, section_updates, stage_region,
)

# A stacked column or a bin in a large map shows the highest-priority result.
# Totals and examples are computed before spatial aggregation.
PRIORITY = {"same": 1, "added": 2, "kept": 3, "changed": 4, "removed": 5, "tile": 6}
SIDE = 48
SAMPLES = 12


def outcome(before, after, keep):
    if keep and not before.is_air:
        return "kept"
    if before == after or before.is_air and after.is_air:
        return "same"
    if before.is_air:
        return "added"
    return "removed" if after.is_air else "changed"


def compare_save(archive, meta, dim, plan, version):
    """Only read targeted MCA files. Never serialize old inventories or raw NBT."""
    x0, _, z0 = plan.world_min
    x1, _, z1 = plan.world_max
    scale = max(x1 - x0, z1 - z0) // SIDE + 1
    width, height = (x1 - x0) // scale + 1, (z1 - z0) // scale + 1
    grid = [0] * (width * height)
    totals = Counter({k: 0 for k in (*PRIORITY, "slots")})
    examples = {k: [] for k in ("tile", "removed", "changed", "kept")}
    keep = plan.config.replace_mode == "keep"

    def inspect(chunk, items):
        sections = {s["Y"]: s for s in chunk["sections"]}
        existing = {tuple(t[k] for k in "xyz"): t for t in chunk.get("block_entities", [])}
        for states, pairs in section_updates(sections, items, plan):
            palette, indices = decode_states(states)
            for pos, desired in pairs:
                original = palette[indices[section_index(pos)]]
                kind = outcome(original, desired, keep)
                totals[kind] += 1
                if pos in existing and kind != "kept":
                    kind = "tile"
                    totals[kind] += 1
                    inventory = existing[pos].get("Items")
                    if isinstance(inventory, list):
                        totals["slots"] += len(inventory)
                x, _, z = pos
                cell = (z - z0) // scale * width + (x - x0) // scale
                grid[cell] = max(grid[cell], PRIORITY[kind])
                if kind in examples and len(examples[kind]) < SAMPLES:
                    examples[kind].append(dict(
                        point=pos, before=original.command()[:128],
                        after=desired.command()[:128], kind=kind,
                    ))

    try:
        with TemporaryDirectory(dir=Path(archive).parent) as scratch, ZipFile(archive) as src:
            for name, updates in region_targets(src, meta, dim, plan).items():
                ent = name.split("/")[-2] == "entities"
                file = Path(scratch) / name.split("/")[-1]
                stage_region(src, name, file, ent)
                if file.stat().st_size < 8192 or file.stat().st_size % 4096:
                    raise ValueError("MCA 区域长度无效")
                for coord, items in updates.items():
                    chunk = checked_chunk(file, coord, ent, version)
                    if not ent:
                        inspect(chunk, items)
                file.unlink()
    except (KeyError, IndexError, TypeError, AttributeError, BadZipFile, EOFError) as exc:
        raise ValueError("无法读取落点区块，请核对存档结构和版本") from exc
    if sum(totals[k] for k in PRIORITY if k != "tile") != len(plan.blocks):
        raise ValueError("未能核对全部方块，请重新预览")
    return dict(
        counts=dict(totals), written=len(plan.blocks) - totals["kept"],
        map=dict(width=width, height=height, scale=scale, cells=grid),
        examples=[row for group in examples.values() for row in group][:SAMPLES],
    )
