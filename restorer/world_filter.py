"""Skip unnecessary block placements using live in-process world block reads."""
from __future__ import annotations

import re
import time
from typing import Callable

from .planner import Point
from .schematic import AIR_BLOCKS, BlockState

_BLOCK_ID_RE = re.compile(r"(?<![a-zA-Z0-9_])([a-z0-9_.-]+:[a-z0-9_./]+)")
_PROP_RE = re.compile(r"([a-zA-Z0-9_]+)=([a-zA-Z0-9_.+-]+)")


class WorldScanCancelled(RuntimeError):
    pass


def parse_world_block_text(text: str | None) -> tuple[str, dict[str, str]] | None:
    """Extract (block_id, properties) from game BlockState.toString() output.

    Compatible with Block{minecraft:stone}, Block{minecraft:oak_log}[axis=y],
    and modded namespaces. Returns None for unknown/unloaded positions.
    """
    if not text:
        return None
    m = _BLOCK_ID_RE.search(text)
    if not m:
        return None
    block_id = m.group(1)
    props = dict(_PROP_RE.findall(text))
    return block_id, props


def should_skip_existing(world_text: str | None, desired: BlockState, replace_mode: str) -> bool:
    """True only when placing this command is unnecessary given the live world state.

    Unknown positions (None) are NEVER skipped for non-air targets.
    """
    parsed = parse_world_block_text(world_text)
    if parsed is None:
        return False
    block_id, props = parsed
    world_is_air = block_id in AIR_BLOCKS

    if desired.is_air:
        # Clearing air: only skip when we positively know the space is already air.
        return world_is_air
    if replace_mode == "keep":
        # /setblock ... keep is a no-op when target is already non-air.
        return not world_is_air
    # replace mode: skip only when block ID and full property map already match.
    return block_id == desired.name and props == dict(desired.properties)


def scan_and_filter_blocks(
    query_func: Callable[[list[Point]], list[str | None]],
    blocks: dict[Point, BlockState],
    replace_mode: str,
    is_stopped: Callable[[], bool] | None = None,
    wait_if_paused: Callable[[], None] | None = None,
    on_progress: Callable[[int, int, int], None] | None = None,
    batch_size: int = 800,
) -> tuple[dict[Point, BlockState], dict]:
    """Scan positions in deterministic batches and return blocks still needing placement."""
    ordered = sorted(blocks.items(), key=lambda item: (item[0][1], item[0][2], item[0][0]))
    total = len(ordered)
    filtered: dict[Point, BlockState] = {}
    skipped = 0
    unknown = 0
    step = max(1, min(1000, int(batch_size)))

    for start in range(0, total, step):
        if is_stopped is not None and is_stopped():
            raise WorldScanCancelled("世界方块检测已被停止")
        if wait_if_paused is not None:
            wait_if_paused()
        batch = ordered[start:start + step]
        texts = query_func([p for p, _ in batch])
        if len(texts) != len(batch):
            raise RuntimeError("世界方块检测返回数量不一致")
        for (pos, desired), text in zip(batch, texts):
            if text is None and is_stopped is not None and is_stopped():
                raise WorldScanCancelled("世界方块检测已被停止")
            if text is None:
                unknown += 1
            if should_skip_existing(text, desired, replace_mode):
                skipped += 1
            else:
                filtered[pos] = desired
        if on_progress is not None:
            on_progress(min(total, start + len(batch)), total, skipped)

    stats = {
        "scanned_blocks": total,
        "skipped_blocks": skipped,
        "unknown_blocks": unknown,
        "remaining_blocks": len(filtered),
    }
    return filtered, stats
