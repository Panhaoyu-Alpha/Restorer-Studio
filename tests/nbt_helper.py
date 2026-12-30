"""Tiny NBT writer used only to create independent test fixtures."""
from __future__ import annotations

import gzip
import struct


def s(value: str) -> bytes:
    raw = value.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def named(tag: int, name: str, payload: bytes) -> bytes:
    return bytes([tag]) + s(name) + payload


def i(value: int) -> bytes:
    return struct.pack(">i", value)


def q(value: int) -> bytes:
    return struct.pack(">q", value)


def compound(entries: dict[str, tuple[int, bytes]]) -> bytes:
    return b"".join(named(tag, name, payload) for name, (tag, payload) in entries.items()) + b"\x00"


def compounds(values: list[bytes]) -> bytes:
    return bytes([10]) + i(len(values)) + b"".join(values)


def long_array(values: list[int]) -> bytes:
    return i(len(values)) + b"".join(q(value) for value in values)


def block_state(name: str, properties: dict[str, str] | None = None) -> bytes:
    entries = {"Name": (8, s(name))}
    if properties:
        entries["Properties"] = (10, compound({key: (8, s(value)) for key, value in properties.items()}))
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


def make_litematic(regions: list[dict], *, version: int = 6, data_version: int = 3465) -> bytes:
    region_entries = {}
    for region in regions:
        palette = region["palette"]
        indices = region["indices"]
        region_entries[region["name"]] = (10, compound({
            "Position": (10, vec3(*region.get("position", (0, 0, 0)))),
            "Size": (10, vec3(*region["size"])),
            "BlockStatePalette": (9, compounds([block_state(*entry) if isinstance(entry, tuple) else block_state(entry) for entry in palette])),
            "BlockStates": (12, long_array(pack_indices(indices, len(palette)))),
            "Entities": (9, compounds([])),
            "TileEntities": (9, compounds([])),
        }))
    metadata = compound({
        "Name": (8, s("测试建筑")), "Author": (8, s("单元测试")),
        "Description": (8, s("独立生成")), "RegionCount": (3, i(len(regions))),
        "TotalBlocks": (3, i(sum(1 for region in regions for value in region["indices"] if value))),
        "TotalVolume": (3, i(sum(abs(region["size"][0] * region["size"][1] * region["size"][2]) for region in regions))),
        "TimeCreated": (4, q(0)), "TimeModified": (4, q(0)),
        "EnclosingSize": (10, vec3(1, 1, 1)),
    })
    root = compound({
        "Version": (3, i(version)), "MinecraftDataVersion": (3, i(data_version)),
        "Metadata": (10, metadata), "Regions": (10, compound(region_entries)),
    })
    return gzip.compress(b"\x0a" + s("") + root)
