"""Typed Litematica v6 export."""

from __future__ import annotations

from .nbt import utf, payload_bytes, Compound, NBTList
from .contents import tile_at, shifted, spawn_data
import gzip
import struct


def s(value: str) -> bytes:
    return utf(value)


def named(tag: int, name: str, payload: bytes) -> bytes:
    return bytes([tag]) + s(name) + payload


def i(value: int) -> bytes:
    return struct.pack(">i", value)


def q(value: int) -> bytes:
    return struct.pack(">q", value)


def compound(entries: dict[str, tuple[int, bytes]]) -> bytes:
    return (
        b"".join(named(tag, name, payload) for name, (tag, payload) in entries.items())
        + b"\x00"
    )


def compounds(values: list[bytes]) -> bytes:
    return bytes([10]) + i(len(values)) + b"".join(values)


def long_array(values: list[int]) -> bytes:
    return i(len(values)) + b"".join(q(value) for value in values)


def block_state(name: str, properties: dict[str, str] | None = None) -> bytes:
    entries = {"Name": (8, s(name))}
    if properties:
        entries["Properties"] = (
            10,
            compound({key: (8, s(value)) for key, value in properties.items()}),
        )
    return compound(entries)


def vec3(x: int, y: int, z: int) -> bytes:
    return compound({"x": (3, i(x)), "y": (3, i(y)), "z": (3, i(z))})


def pack_indices(indices: list[int], palette_size: int) -> list[int]:
    bits = max(2, (palette_size - 1).bit_length())
    words = [0] * ((len(indices) * bits + 63) // 64)
    mask = (1 << bits) - 1
    for index, value in enumerate(indices):
        start = index * bits
        first = start // 64
        offset = start % 64
        words[first] |= (value & mask) << offset
        words[first] &= (1 << 64) - 1
        if offset + bits > 64:
            words[first + 1] |= (value & mask) >> (64 - offset)
    return [word - (1 << 64) if word >= 1 << 63 else word for word in words]


def encode(blocks, low, high, version, name="Studio", tiles=None, entities=None):
    import math
    import time
    from .schematic import BlockState

    size = tuple(b - a + 1 for a, b in zip(low, high))
    volume = math.prod(size)
    if volume > 4000000:
        raise ValueError("导出包围盒超过 400 万格，请先裁剪")
    palette = {BlockState("minecraft:air"): 0}
    indices = [0] * volume
    count = 0
    for (x, y, z), state in blocks.items():
        if state.is_air:
            continue
        count += 1
        index = ((y - low[1]) * size[2] + z - low[2]) * size[0] + x - low[0]
        indices[index] = palette.setdefault(state, len(palette))
    now = q(int(time.time() * 1000))
    metadata = compound(
        {
            "Name": (8, s(name)),
            "Author": (8, s("Restorer Studio")),
            "Description": (8, s("Restorer Studio")),
            "RegionCount": (3, i(1)),
            "TotalBlocks": (3, i(count)),
            "TotalVolume": (3, i(volume)),
            "TimeCreated": (4, now),
            "TimeModified": (4, now),
            "EnclosingSize": (10, vec3(*size)),
        }
    )
    region = compound(
        {
            "Position": (10, vec3(0, 0, 0)),
            "Size": (10, vec3(*size)),
            "BlockStatePalette": (
                9,
                compounds([block_state(b.name, dict(b.properties)) for b in palette]),
            ),
            "BlockStates": (12, long_array(pack_indices(indices, len(palette)))),
            "TileEntities": (
                9,
                compounds(
                    [
                        payload_bytes(
                            10, tile_at(t, tuple(n - a for n, a in zip(p, low)))
                        )
                        for p, t in (tiles or {}).items()
                    ]
                ),
            ),
            "Entities": (
                9,
                compounds(
                    [
                        payload_bytes(10, shifted(t, tuple(-a for a in low)))
                        for t in (entities or [])
                    ]
                ),
            ),
            **{
                k: (9, compounds([]))
                for k in (
                    "PendingBlockTicks",
                    "PendingFluidTicks",
                )
            },
        }
    )
    root = compound(
        {
            "Version": (3, i(6)),
            "MinecraftDataVersion": (3, i(version)),
            "Metadata": (10, metadata),
            "Regions": (10, compound({"Studio": (10, region)})),
        }
    )
    return gzip.compress(b"\x0a" + s("") + root)


def structure(plan, version):
    """Vanilla structure. Sparse block list leaves unselected world positions alone."""
    from math import floor

    def vec(v, kind=3):
        return (9, payload_bytes(9, NBTList(v, kind)))

    low = plan.world_min
    palette = {}
    blocks = []
    for p, state in plan.blocks.items():
        fields = {
            "pos": vec([n - a for n, a in zip(p, low)]),
            "state": (3, i(palette.setdefault(state, len(palette)))),
        }
        if p in plan.tiles:
            data = Compound(plan.tiles[p])
            for k in "xyz":
                data.pop(k, None)
            fields["nbt"] = (10, payload_bytes(10, data))
        blocks.append(compound(fields))
    entities = []
    for t in plan.entities:
        pos = [n - a for n, a in zip(t["Pos"], low)]
        data = spawn_data(shifted(t, tuple(-n for n in low)))
        data["Pos"] = NBTList(pos, 6)
        data.types["Pos"] = 9
        entities.append(
            compound(
                {
                    "pos": vec(pos, 6),
                    "blockPos": vec(list(map(floor, pos))),
                    "nbt": (10, payload_bytes(10, data)),
                }
            )
        )
    if not palette:
        from .schematic import BlockState

        palette[BlockState("minecraft:air")] = 0
    root = compound(
        {
            "DataVersion": (3, i(version)),
            "size": vec(plan.size),
            "palette": (
                9,
                compounds([block_state(b.name, dict(b.properties)) for b in palette]),
            ),
            "blocks": (9, compounds(blocks)),
            "entities": (9, compounds(entities)),
        }
    )
    return gzip.compress(b"\x0a\x00\x00" + root)


def from_structure(root):
    """Normalize a vanilla Java structure into one Litematica-style region."""
    from .nbt import NBTError
    import math

    size = root["size"]
    if (
        len(size) != 3
        or not all(type(n) == int and n > 0 for n in size)
        or math.prod(size) > 4000000
    ):
        raise NBTError("原版结构尺寸无效或超过 400 万格")
    palette = root.get("palette")
    if not palette:
        raise NBTError("仅支持包含单个 palette 的原版结构")
    indices = [0] * math.prod(size)
    tiles = []
    entities = []
    for b in root["blocks"]:
        pos = b["pos"]
        if len(pos) != 3 or not all(
            type(n) == int and 0 <= n < m for n, m in zip(pos, size)
        ):
            raise NBTError("结构方块超出边界")
        x, y, z = pos
        st = b["state"]
        if not 0 <= st < len(palette):
            raise NBTError("结构调色板索引无效")
        if palette[st]["Name"] == "minecraft:structure_void":
            continue
        indices[(y * size[2] + z) * size[0] + x] = st + 1
        if "nbt" in b:
            tiles.append(tile_at(b["nbt"], pos))
    for e in root.get("entities", []):
        tag = Compound(e["nbt"], Pos=9)
        tag["Pos"] = NBTList(e["pos"], 6)
        entities.append(tag)
    return {
        "Version": 6,
        "MinecraftDataVersion": root["DataVersion"],
        "Metadata": {
            "TotalBlocks": sum(
                1 for n in indices if n and palette[n - 1]["Name"] != "minecraft:air"
            )
        },
        "Regions": {
            "Structure": {
                "Position": dict.fromkeys("xyz", 0),
                "Size": dict(zip("xyz", size)),
                "BlockStatePalette": [{"Name": "minecraft:air"}] + palette,
                "BlockStates": pack_indices(indices, len(palette) + 1),
                "Entities": entities,
                "TileEntities": tiles,
            }
        },
    }
