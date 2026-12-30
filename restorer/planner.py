"""Placement maths and optimized setblock/fill command planning."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from .contents import entity_at, tile_at, summon, tile_commands, overview
from .schematic import BlockState, LitematicSchematic, RawBlock, SchematicError

Point = tuple[int, int, int]


class PlanningError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PlacementConfig:
    center: Point = (0, 64, 0)
    y_mode: str = "base"  # base | center
    rotation: int = 0
    mirror: str = "none"  # none | x | z
    include_air: bool = False
    replace_mode: str = "replace"  # replace | keep
    regions: tuple[str, ...] = ()
    command_limit: int = 250
    write_tiles: bool = True
    write_entities: bool = True

    def validate(self, schematic: LitematicSchematic) -> tuple[str, ...]:
        if len(self.center) != 3 or any(
            not isinstance(v, int) or isinstance(v, bool) for v in self.center
        ):
            raise PlanningError("中心点必须是三个整数坐标")
        if self.y_mode not in {"base", "center"}:
            raise PlanningError("Y 对齐方式只支持 base 或 center")
        if self.rotation not in {0, 90, 180, 270}:
            raise PlanningError("旋转角度只支持 0、90、180、270")
        if self.mirror not in {"none", "x", "z"}:
            raise PlanningError("镜像只支持 none、x、z")
        if self.replace_mode not in {"replace", "keep"}:
            raise PlanningError("替换模式只支持 replace 或 keep")
        if not 32 <= self.command_limit <= 32500:
            raise PlanningError("指令长度限制无效")
        selected = self.regions or tuple(schematic.regions)
        unknown = set(selected) - set(schematic.regions)
        if unknown:
            raise PlanningError("选择的区域不存在: " + ", ".join(sorted(unknown)))
        if not selected:
            raise PlanningError("至少选择一个区域")
        return selected


@dataclass(slots=True)
class BuildPlan:
    config: PlacementConfig
    commands: list[str]
    blocks: dict[Point, BlockState] = field(repr=False)
    materials: Counter
    world_min: Point
    world_max: Point
    offset: Point
    selected_regions: tuple[str, ...]
    duplicate_count: int
    fill_count: int
    setblock_count: int
    filled_blocks: int
    warnings: list[str]
    tiles: dict = field(default_factory=dict)
    entities: list = field(default_factory=list)

    @property
    def block_count(self) -> int:
        return len(self.blocks)

    @property
    def size(self) -> Point:
        return tuple(self.world_max[i] - self.world_min[i] + 1 for i in range(3))

    def summary(self) -> dict:
        return {
            "contents": overview(self),
            "block_count": self.block_count,
            "command_count": len(self.commands),
            "fill_count": self.fill_count,
            "setblock_count": self.setblock_count,
            "filled_blocks": self.filled_blocks,
            "duplicate_count": self.duplicate_count,
            "world_min": list(self.world_min),
            "world_max": list(self.world_max),
            "size": list(self.size),
            "offset": list(self.offset),
            "selected_regions": list(self.selected_regions),
            "materials": [
                {"name": name, "count": count}
                for name, count in self.materials.most_common()
            ],
            "warnings": self.warnings,
            "command_preview": self.commands[:100],
            "config": {
                "center": list(self.config.center),
                "y_mode": self.config.y_mode,
                "rotation": self.config.rotation,
                "mirror": self.config.mirror,
                "include_air": self.config.include_air,
                "replace_mode": self.config.replace_mode,
            },
        }

    def layer_preview(self, y: int, limit: int = 60000) -> dict:
        cells = []
        for (x, block_y, z), state in self.blocks.items():
            if block_y == y and not state.is_air:
                cells.append([x, z, state.name])
        truncated = len(cells) > limit
        if truncated:
            stride = (len(cells) + limit - 1) // limit
            cells = cells[::stride][:limit]
        return {"y": y, "cells": cells, "truncated": truncated}

    def to_mcfunction(self, name: str = "Litematica 建筑") -> str:
        if overview(self)["bad"]:
            raise PlanningError("数据含指令不能表示的字符，请导出原版结构 NBT")
        name = " ".join(name.splitlines())
        header = [
            f"# {name}",
            f"# Blocks: {self.block_count}; commands: {len(self.commands)}",
            f"# Bounds: {self.world_min} -> {self.world_max}",
            "# 由 Litematica Restorer 生成；函数内指令不带斜杠",
        ]
        return (
            "\n".join(header + [cmd.removeprefix("/") for cmd in self.commands]) + "\n"
        )


def create_plan(schematic: LitematicSchematic, config: PlacementConfig) -> BuildPlan:
    selected = config.validate(schematic)
    source_min, source_max = schematic.bounds
    transformed_bounds = []
    for name in selected:
        region = schematic.regions[name]
        rmin, rmax = region.bounds
        corners = [
            _transform_point((x, y, z), source_min, source_max, config)
            for x in (rmin[0], rmax[0])
            for y in (rmin[1], rmax[1])
            for z in (rmin[2], rmax[2])
        ]
        transformed_bounds.append((_min_point(corners), _max_point(corners)))
    transformed_min = tuple(min(b[0][i] for b in transformed_bounds) for i in range(3))
    transformed_max = tuple(max(b[1][i] for b in transformed_bounds) for i in range(3))
    offset = (
        config.center[0] - (transformed_min[0] + transformed_max[0]) // 2,
        config.center[1]
        - (
            transformed_min[1]
            if config.y_mode == "base"
            else (transformed_min[1] + transformed_max[1]) // 2
        ),
        config.center[2] - (transformed_min[2] + transformed_max[2]) // 2,
    )
    world_min = tuple(transformed_min[i] + offset[i] for i in range(3))
    world_max = tuple(transformed_max[i] + offset[i] for i in range(3))

    blocks: dict[Point, BlockState] = {}
    tiles, entities = {}, []

    def project(p):
        return tuple(
            n + d
            for n, d in zip(_transform_point(p, source_min, source_max, config), offset)
        )

    duplicates = 0
    for region_name in selected:
        region = schematic.regions[region_name]
        for entity in region.entities:
            if "Pos" not in entity:
                raise PlanningError(f"{region_name} 实体缺少 Pos，无法定位")
            entities.append(entity_at(entity, region.position, project, config))
        for raw in region.iter_blocks():
            transformed = _transform_point(
                (raw.x, raw.y, raw.z), source_min, source_max, config
            )
            point = tuple(transformed[i] + offset[i] for i in range(3))
            if tiles:
                tiles.pop(point, None)
            if not config.include_air and raw.state.is_air:
                if point in blocks:
                    duplicates += 1
                    del blocks[point]
                continue
            if point in blocks:
                duplicates += 1
            blocks[point] = raw.state.transform(config.rotation, config.mirror)
            if len(blocks) > 2_000_000:
                raise PlanningError("实际待放置方块超过 200 万，请分区域或分次构建")

        for tile in region.tiles:
            if not all(type(tile.get(k)) == int for k in "xyz"):
                raise PlanningError(f"{region_name} 方块实体缺少坐标")
            local = tuple(tile[k] for k in "xyz")
            if all(0 <= n < s for n, s in zip(local, region.absolute_size)):
                origin = region.bounds[0]
            else:
                origin = region.position
            coords = tuple(n + o for n, o in zip(local, origin))
            pos = project(coords)
            if (
                not all(a <= n <= b for n, a, b in zip(coords, *region.bounds))
                or pos not in blocks
                or blocks[pos].is_air
            ):
                raise PlanningError(
                    f"{region_name} 方块实体 {local} 对应位置无方块，请检查源文件"
                )
            tiles[pos] = tile_at(tile, pos)
    warnings = list(schematic.warnings)
    namespaces = sorted(
        {
            s.name.split(":", 1)[0]
            for s in blocks.values()
            if not s.name.startswith("minecraft:")
        }
    )
    if namespaces:
        warnings.append(
            "包含模组方块命名空间: "
            + ", ".join(namespaces)
            + "；目标游戏必须安装对应模组"
        )
    if config.include_air:
        warnings.append("已启用空气放置：投影中的空气会清除对应位置的现有方块")
    if duplicates:
        warnings.append(f"多区域重叠产生 {duplicates:,} 次覆盖，已只保留最后区域的状态")
    if world_min[1] < -64 or world_max[1] > 319:
        warnings.append(
            "建筑超出常见世界高度 -64～319；请核对目标版本和维度，否则部分指令会失败"
        )

    commands, fill_count, setblock_count, filled_blocks = plan_commands(
        blocks, config, tiles, entities
    )
    materials = Counter(state.name for state in blocks.values() if not state.is_air)
    if not commands:
        warnings.append("没有需要放置的非空气方块")
    return BuildPlan(
        config=config,
        commands=commands,
        blocks=blocks,
        materials=materials,
        world_min=world_min,
        world_max=world_max,
        offset=offset,
        selected_regions=selected,
        duplicate_count=duplicates,
        fill_count=fill_count,
        setblock_count=setblock_count,
        filled_blocks=filled_blocks,
        warnings=warnings,
        tiles=tiles,
        entities=entities,
    )


def _transform_point(
    point: Point, source_min: Point, source_max: Point, config: PlacementConfig
) -> Point:
    x, y, z = point
    if config.mirror == "x":
        x = source_min[0] + source_max[0] - x
    elif config.mirror == "z":
        z = source_min[2] + source_max[2] - z
    if config.rotation == 90:
        x, z = source_min[0] + source_max[2] - z, source_min[2] + x - source_min[0]
    elif config.rotation == 180:
        x, z = source_min[0] + source_max[0] - x, source_min[2] + source_max[2] - z
    elif config.rotation == 270:
        x, z = source_min[0] + z - source_min[2], source_min[2] + source_max[0] - x
    return x, y, z


def build_commands(
    blocks: dict[Point, BlockState], replace_mode: str, command_limit: int = 250
) -> tuple[list[str], int, int, int]:
    """Pack same-state positions into maximal cuboids and emit setblock/fill.

    Uses two exact-cover stages (X runs -> per-layer rectangles -> 3D boxes) so
    contiguous walls, floors, and volumes collapse into very few /fill commands.
    """
    commands: list[str] = []
    fill_count = setblock_count = filled_blocks = 0

    by_state: dict[BlockState, list[Point]] = {}
    for point, state in blocks.items():
        by_state.setdefault(state, []).append(point)

    boxes: list[tuple[tuple[int, int, int, int, int, int], BlockState]] = []
    for state, points in by_state.items():
        for box in _merge_state_boxes(points):
            boxes.append((box, state))
    # Bottom-up spatial order keeps support layers earlier than upper layers.
    boxes.sort(key=lambda item: (item[0][2], item[0][4], item[0][0], item[1].command()))

    def emit_box(box: tuple[int, int, int, int, int, int], state: BlockState) -> None:
        nonlocal fill_count, setblock_count, filled_blocks
        x0, x1, y0, y1, z0, z1 = box
        volume = (x1 - x0 + 1) * (y1 - y0 + 1) * (z1 - z0 + 1)
        if volume == 1:
            command = f"/setblock {x0} {y0} {z0} {state.command()} {replace_mode}"
            _check_length(command, command_limit)
            commands.append(command)
            setblock_count += 1
            return
        command = (
            f"/fill {x0} {y0} {z0} {x1} {y1} {z1} {state.command()} {replace_mode}"
        )
        if len(command) > command_limit:
            # Rare long block-state strings: bisect box until each command fits.
            left, right = _bisect_box(box)
            emit_box(left, state)
            emit_box(right, state)
            return
        _check_length(command, command_limit)
        commands.append(command)
        fill_count += 1
        filled_blocks += volume

    for box, state in boxes:
        for piece in _split_by_volume(box):
            emit_box(piece, state)
    return commands, fill_count, setblock_count, filled_blocks


def _merge_state_boxes(
    points: list[Point],
) -> list[tuple[int, int, int, int, int, int]]:
    # Stage 1: contiguous X runs per (y, z).
    xs_by_yz: dict[tuple[int, int], list[int]] = {}
    for x, y, z in points:
        xs_by_yz.setdefault((y, z), []).append(x)

    # Stage 2: group identical X intervals over consecutive z into layer rectangles.
    rects_by_y: dict[int, list[tuple[int, int, int, int]]] = {}
    ys_present: set[int] = set()
    for (y, z), xs in xs_by_yz.items():
        ys_present.add(y)
        xs.sort()
        runs: list[tuple[int, int]] = []
        start = prev = xs[0]
        for x in xs[1:]:
            if x == prev + 1:
                prev = x
            else:
                runs.append((start, prev))
                start = prev = x
        runs.append((start, prev))
        rects_by_y.setdefault(y, []).extend((x0, x1, z, z) for x0, x1 in runs)

    # Merge identical rectangles at consecutive z within each y (row strips -> rects).
    layer_rects: dict[int, list[tuple[int, int, int, int]]] = {}
    for y in sorted(ys_present):
        zs_by_xspan: dict[tuple[int, int], list[int]] = {}
        for x0, x1, z0, z1 in rects_by_y[y]:
            zs_by_xspan.setdefault((x0, x1), []).append(z0)
        merged: list[tuple[int, int, int, int]] = []
        for (x0, x1), zs in zs_by_xspan.items():
            zs.sort()
            zstart = zprev = zs[0]
            for z in zs[1:]:
                if z == zprev + 1:
                    zprev = z
                else:
                    merged.append((x0, x1, zstart, zprev))
                    zstart = zprev = z
            merged.append((x0, x1, zstart, zprev))
        layer_rects[y] = merged

    # Stage 3: group identical (x0,x1,z0,z1) rectangles over consecutive y into 3D boxes.
    ys_by_rect: dict[tuple[int, int, int, int], list[int]] = {}
    for y, rects in layer_rects.items():
        for x0, x1, z0, z1 in rects:
            ys_by_rect.setdefault((x0, x1, z0, z1), []).append(y)

    boxes: list[tuple[int, int, int, int, int, int]] = []
    for (x0, x1, z0, z1), ys in ys_by_rect.items():
        ys.sort()
        ystart = yprev = ys[0]
        for y in ys[1:]:
            if y == yprev + 1:
                yprev = y
            else:
                boxes.append((x0, x1, ystart, yprev, z0, z1))
                ystart = yprev = y
        boxes.append((x0, x1, ystart, yprev, z0, z1))
    return boxes


def _bisect_box(
    box: tuple[int, int, int, int, int, int],
) -> tuple[tuple[int, int, int, int, int, int], tuple[int, int, int, int, int, int]]:
    x0, x1, y0, y1, z0, z1 = box
    dims = (x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1)
    axis = max(range(3), key=lambda i: dims[i])
    if dims[axis] < 2:
        axis = next(i for i in range(3) if dims[i] >= 2)
    if axis == 0:
        mid = (x0 + x1) // 2
        return (x0, mid, y0, y1, z0, z1), (mid + 1, x1, y0, y1, z0, z1)
    if axis == 1:
        mid = (y0 + y1) // 2
        return (x0, x1, y0, mid, z0, z1), (x0, x1, mid + 1, y1, z0, z1)
    mid = (z0 + z1) // 2
    return (x0, x1, y0, y1, z0, mid), (x0, x1, y0, y1, mid + 1, z1)


def _split_by_volume(
    box: tuple[int, int, int, int, int, int],
) -> list[tuple[int, int, int, int, int, int]]:
    volume = (box[1] - box[0] + 1) * (box[3] - box[2] + 1) * (box[5] - box[4] + 1)
    if volume <= 32768:
        return [box]
    x0, x1, y0, y1, z0, z1 = box
    dims = (x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1)
    best_axis = -1
    best_slices = 10**9
    best_chunk = 1
    for axis in range(3):
        other_area = 1
        for i in range(3):
            if i != axis:
                other_area *= dims[i]
        if other_area <= 32768:
            chunk = min(dims[axis], 32768 // other_area)
            slices = (dims[axis] + chunk - 1) // chunk
            if slices < best_slices:
                best_axis, best_chunk, best_slices = axis, chunk, slices
    if best_axis == -1:
        left, right = _bisect_box(box)
        return _split_by_volume(left) + _split_by_volume(right)

    out: list[tuple[int, int, int, int, int, int]] = []
    start = [box[0], box[2], box[4]][best_axis]
    end = [box[1], box[3], box[5]][best_axis]
    pos = start
    while pos <= end:
        last = min(pos + best_chunk - 1, end)
        coords_lo = [x0, y0, z0]
        coords_hi = [x1, y1, z1]
        coords_lo[best_axis] = pos
        coords_hi[best_axis] = last
        out.append(
            (
                coords_lo[0],
                coords_hi[0],
                coords_lo[1],
                coords_hi[1],
                coords_lo[2],
                coords_hi[2],
            )
        )
        pos = last + 1
    return out


_commands_from_blocks = build_commands


def _check_length(command: str, limit: int) -> None:
    if len(command.splitlines()) != 1 or "\n" in command or "\r" in command:
        raise PlanningError("方块数据包含换行符")
    if len(command) > limit:
        raise PlanningError(
            f"指令长度为 {len(command)}，超过聊天栏上限 {limit}。请导出 mcfunction 执行，或减少方块状态。\n{command[:180]}..."
        )


def _min_point(points: Iterable[Point]) -> Point:
    values = list(points)
    return tuple(min(p[i] for p in values) for i in range(3))


def _max_point(points: Iterable[Point]) -> Point:
    values = list(points)
    return tuple(max(p[i] for p in values) for i in range(3))


def plan_commands(blocks, config, tiles, entities):
    active = tiles if config.write_tiles else {}
    plain = {p: v for p, v in blocks.items() if p not in active} if active else blocks
    commands, fills, sets, filled = build_commands(
        plain, config.replace_mode, config.command_limit
    )
    for p, tag in active.items():
        if p in blocks:
            commands.extend(
                tile_commands(
                    p, blocks[p], tag, config.replace_mode, config.command_limit
                )
            )
            sets += 1
    if config.write_entities:
        commands.extend(summon(t) for t in entities)
    return commands, fills, sets, filled
