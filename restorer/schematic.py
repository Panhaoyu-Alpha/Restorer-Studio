"""Litematica model, packed block decoding and block-state transforms."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .nbt import NBTError, load_nbt, loads_nbt

AIR_BLOCKS = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air"}
CARDINALS = ("north", "east", "south", "west")
MASK64 = (1 << 64) - 1


class SchematicError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class BlockState:
    name: str
    properties: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_nbt(cls, tag: dict) -> "BlockState":
        if not isinstance(tag, dict) or not isinstance(tag.get("Name"), str):
            raise SchematicError("调色板条目缺少有效的 Name")
        name = tag["Name"]
        if ":" not in name:
            name = "minecraft:" + name
        raw_props = tag.get("Properties", {})
        if not isinstance(raw_props, dict):
            raise SchematicError(f"方块 {name} 的 Properties 无效")
        props = tuple(sorted((str(k), str(v)) for k, v in raw_props.items()))
        return cls(name, props)

    @property
    def is_air(self) -> bool:
        return self.name in AIR_BLOCKS

    def command(self) -> str:
        if not self.properties:
            return self.name
        return self.name + "[" + ",".join(f"{k}={v}" for k, v in self.properties) + "]"

    def transform(self, rotation: int = 0, mirror: str = "none") -> "BlockState":
        rotation %= 360
        if rotation not in (0, 90, 180, 270):
            raise SchematicError("旋转角度只支持 0、90、180、270")
        if mirror not in ("none", "x", "z"):
            raise SchematicError("镜像只支持 none、x、z")
        if rotation == 0 and mirror == "none":
            return self

        def direction(value: str) -> str:
            result = value
            if mirror == "x":
                result = {"east": "west", "west": "east"}.get(result, result)
            elif mirror == "z":
                result = {"north": "south", "south": "north"}.get(result, result)
            for _ in range(rotation // 90):
                if result in CARDINALS:
                    result = CARDINALS[(CARDINALS.index(result) + 1) % 4]
            return result

        transformed = []
        for original_key, value in self.properties:
            key = direction(original_key) if original_key in CARDINALS else original_key
            if key in {"facing", "direction"} and value in CARDINALS:
                value = direction(value)
            elif key == "axis" and rotation % 180 and value in {"x", "z"}:
                value = {"x": "z", "z": "x"}[value]
            elif key == "shape":
                if value.startswith("ascending_"):
                    value = "ascending_" + direction(value.removeprefix("ascending_"))
                elif value in {"north_south", "east_west"} and rotation % 180:
                    value = "east_west" if value == "north_south" else "north_south"
                elif mirror != "none" and value.endswith(("_left", "_right")):
                    stem = value.rsplit("_", 1)[0]
                    value = stem + ("_right" if value.endswith("_left") else "_left")
            elif key == "hinge" and mirror != "none" and value in {"left", "right"}:
                value = "left" if value == "right" else "right"
            elif key == "rotation" and value.isdigit():
                steps = int(value) % 16
                if mirror == "x":
                    steps = (-steps) % 16
                elif mirror == "z":
                    steps = (4 - steps) % 16
                steps = (steps + 4 * (rotation // 90)) % 16
                value = str(steps)
            transformed.append((key, value))
        return BlockState(self.name, tuple(sorted(transformed)))


@dataclass(frozen=True, slots=True)
class RawBlock:
    x: int
    y: int
    z: int
    state: BlockState


@dataclass(slots=True)
class Region:
    name: str
    position: tuple[int, int, int]
    size: tuple[int, int, int]
    palette: list[BlockState]
    block_states: list[int]
    entity_count: int = 0
    block_entity_count: int = 0
    entities: list = field(default_factory=list)
    tiles: list = field(default_factory=list)

    def __post_init__(self) -> None:
        if any(v == 0 for v in self.size):
            raise SchematicError(f"区域 {self.name} 的尺寸包含 0")
        if not self.palette:
            raise SchematicError(f"区域 {self.name} 的调色板为空")
        volume = self.volume
        if volume > 100_000_000:
            raise SchematicError(f"区域 {self.name} 体积 {volume:,} 超过安全上限")
        bits = max(2, (len(self.palette) - 1).bit_length())
        expected = (volume * bits + 63) // 64
        if not self.block_states and len(self.palette) != 1:
            raise SchematicError(f"区域 {self.name} 缺少 BlockStates")
        if self.block_states and len(self.block_states) < expected:
            raise SchematicError(
                f"区域 {self.name} 的 BlockStates 长度不足：需要 {expected}，实际 {len(self.block_states)}"
            )

    @property
    def absolute_size(self) -> tuple[int, int, int]:
        return tuple(abs(v) for v in self.size)

    @property
    def volume(self) -> int:
        x, y, z = self.absolute_size
        return x * y * z

    @property
    def bounds(self) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
        end = tuple(
            p + s - (1 if s > 0 else -1) for p, s in zip(self.position, self.size)
        )
        return tuple(min(a, b) for a, b in zip(self.position, end)), tuple(
            max(a, b) for a, b in zip(self.position, end)
        )

    def palette_index(self, index: int) -> int:
        if len(self.palette) == 1 and not self.block_states:
            return 0
        bits = max(2, (len(self.palette) - 1).bit_length())
        start = index * bits
        first = start >> 6
        offset = start & 63
        end = ((index + 1) * bits - 1) >> 6
        word = self.block_states[first] & MASK64
        if first == end:
            value = (word >> offset) & ((1 << bits) - 1)
        else:
            carried = 64 - offset
            value = (word >> offset) | ((self.block_states[end] & MASK64) << carried)
            value &= (1 << bits) - 1
        if value >= len(self.palette):
            raise SchematicError(f"区域 {self.name} 的索引 {value} 超出调色板范围")
        return value

    def iter_blocks(self) -> Iterator[RawBlock]:
        sx, sy, sz = self.absolute_size
        px, py, pz = self.bounds[0]
        for y in range(sy):
            for z in range(sz):
                row = (y * sz + z) * sx
                for x in range(sx):
                    state = self.palette[self.palette_index(row + x)]
                    yield RawBlock(px + x, py + y, pz + z, state)


@dataclass(slots=True)
class LitematicSchematic:
    name: str
    author: str
    description: str
    version: int
    data_version: int
    regions: dict[str, Region]
    metadata: dict = field(default_factory=dict)
    source_path: str = ""
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> "LitematicSchematic":
        _, root = load_nbt(path)
        return cls.from_root(root, source_path=str(Path(path).resolve()))

    @classmethod
    def loads(cls, data: bytes, *, name: str = "上传的投影") -> "LitematicSchematic":
        _, root = loads_nbt(data)
        return cls.from_root(root, source_path=name)

    @classmethod
    def from_root(cls, root: dict, *, source_path: str = "") -> "LitematicSchematic":
        try:
            if "size" in root and "blocks" in root and "Regions" not in root:
                from .writer import from_structure

                root = from_structure(root)
            if "Regions" not in root and isinstance(root.get("Schematic"), dict):
                root = root["Schematic"]
            version = int(root.get("Version", 0))
            data_version = int(root.get("MinecraftDataVersion", 0))
            metadata = root.get("Metadata", {})
            raw_regions = root.get("Regions")
            if (
                not isinstance(metadata, dict)
                or not isinstance(raw_regions, dict)
                or not raw_regions
            ):
                raise SchematicError(
                    "缺少 Metadata 或 Regions；这不是有效的 Litematica 投影"
                )
            if version < 5 or data_version < 1631:
                raise SchematicError(
                    "这是 1.12 或更早格式的投影，请先用 Litematica 转换并另存为新版"
                )
            warnings = []
            if metadata.get("Name") == "Studio Visible (Partial)":
                warnings.append("可见数据投影仅含已同步的实体字段和手动记录的物品，库存未知的容器可能缺少内容。建议仅放置到空气。")
            if version > 7:
                warnings.append(
                    f"投影格式 Version={version} 高于已验证版本，将尝试兼容读取"
                )
            regions = {}
            total_volume = 0
            for region_name, tag in raw_regions.items():
                if not isinstance(tag, dict):
                    raise SchematicError(f"区域 {region_name} 数据无效")
                pos = _vec3(tag.get("Position"), f"区域 {region_name} Position")
                size = _vec3(tag.get("Size"), f"区域 {region_name} Size")
                palette_tag = tag.get("BlockStatePalette", tag.get("Palette"))
                if not isinstance(palette_tag, list):
                    raise SchematicError(f"区域 {region_name} 缺少 BlockStatePalette")
                palette = [BlockState.from_nbt(item) for item in palette_tag]
                block_states = tag.get("BlockStates")
                if not isinstance(block_states, list):
                    raise SchematicError(
                        f"区域 {region_name} 缺少 BlockStates 长整型数组"
                    )
                entities = tag.get("Entities", [])
                tiles = tag.get("TileEntities", tag.get("BlockEntities", []))
                if not all(
                    isinstance(items, list) and all(isinstance(t, dict) for t in items)
                    for items in (entities, tiles)
                ):
                    raise SchematicError(f"区域 {region_name} 的实体列表无效")
                region = Region(
                    str(region_name),
                    pos,
                    size,
                    palette,
                    block_states,
                    len(entities) if isinstance(entities, list) else 0,
                    len(tiles),
                    entities,
                    tiles,
                )
                total_volume += region.volume
                if total_volume > 200_000_000:
                    raise SchematicError("投影总体积超过 2 亿方块的安全上限")
                regions[region.name] = region
            name = str(metadata.get("Name") or Path(source_path).stem or "未命名投影")
            schematic = cls(
                name=name,
                author=str(metadata.get("Author", "未知")),
                description=str(metadata.get("Description", "")),
                version=version,
                data_version=data_version,
                regions=regions,
                metadata=metadata,
                source_path=source_path,
                warnings=warnings,
            )
            if schematic.entity_count:
                warnings.append(
                    f"检测到 {schematic.entity_count} 个实体；重复执行会再次生成实体"
                )
            if schematic.block_entity_count:
                warnings.append(
                    f"检测到 {schematic.block_entity_count} 个方块实体；还原可能覆盖现有物品，请先备份"
                )
            return schematic
        except (NBTError, KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, SchematicError):
                raise
            raise SchematicError(f"投影解析失败: {exc}") from exc

    @property
    def total_volume(self) -> int:
        return sum(r.volume for r in self.regions.values())

    @property
    def entity_count(self) -> int:
        return sum(r.entity_count for r in self.regions.values())

    @property
    def block_entity_count(self) -> int:
        return sum(r.block_entity_count for r in self.regions.values())

    @property
    def bounds(self) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
        bounds = [r.bounds for r in self.regions.values()]
        return (
            tuple(min(b[0][axis] for b in bounds) for axis in range(3)),
            tuple(max(b[1][axis] for b in bounds) for axis in range(3)),
        )

    def summary(self) -> dict:
        minimum, maximum = self.bounds
        return {
            "name": self.name,
            "author": self.author,
            "description": self.description,
            "version": self.version,
            "data_version": self.data_version,
            "source_path": self.source_path,
            "region_count": len(self.regions),
            "total_volume": self.total_volume,
            "declared_blocks": int(self.metadata.get("TotalBlocks", 0)),
            "size": [maximum[i] - minimum[i] + 1 for i in range(3)],
            "bounds": [list(minimum), list(maximum)],
            "entity_count": self.entity_count,
            "block_entity_count": self.block_entity_count,
            "warnings": self.warnings,
            "regions": [
                {
                    "name": r.name,
                    "position": list(r.position),
                    "size": list(r.size),
                    "absolute_size": list(r.absolute_size),
                    "volume": r.volume,
                    "palette_size": len(r.palette),
                    "entities": r.entity_count,
                    "block_entities": r.block_entity_count,
                }
                for r in self.regions.values()
            ],
        }


def _vec3(tag, label: str) -> tuple[int, int, int]:
    if not isinstance(tag, dict) or any(axis not in tag for axis in ("x", "y", "z")):
        raise SchematicError(f"{label} 缺少 x/y/z")
    return int(tag["x"]), int(tag["y"]), int(tag["z"])
