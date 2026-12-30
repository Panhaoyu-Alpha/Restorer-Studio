"""Build the included lighthouse example and its landing-page preview."""

import json
from pathlib import Path
from restorer.writer import encode
from restorer.schematic import BlockState

out = Path(__file__).resolve().parents[1] / "static"
blocks = {}


def put(x, y, z, name):
    blocks[x, y, z] = BlockState("minecraft:" + name)


for x in range(-10, 11):
    for z in range(-9, 10):
        r = x * x + z * z * 1.35 + ((x * 7 + z * 9) % 13)
        if r < 105:
            for y in range(-3, 1):
                if r < 105 + y * 11:
                    put(
                        x,
                        y,
                        z,
                        (
                            ("stone", "andesite", "cobblestone")[(x * z + y) % 3]
                            if y < 0 or r > 88
                            else "moss_block"
                        ),
                    )
            if r < 88 and abs(x - 1) < 2 and z > 2:
                put(x, 0, z, "oak_planks")
            if 48 < r < 83 and (x + 3 * z) % 7 == 1:
                put(x, 1, z, "flowering_azalea")
for x, z, h in [(-6, -1, 7), (-5, 4, 5), (5, -4, 6), (-3, -5, 4), (7, 1, 4)]:
    for y in range(1, h + 1):
        put(x, y, z, "spruce_log")
        radius = 0 if y < 2 else min(2, (h - y + 2) // 2)
        if y >= 2:
            for i in range(-radius, radius + 1):
                for j in range(-radius, radius + 1):
                    if abs(i) + abs(j) <= radius + 1:
                        put(
                            x + i,
                            y,
                            z + j,
                            "green_concrete" if y % 2 else "green_terracotta",
                        )
    put(x, h + 1, z, "lime_terracotta")
for y in range(1, 18):
    r = 3 if y in (1, 12, 16) else 1 if y == 17 else 2
    for i in range(-r, r + 1):
        for j in range(-r, r + 1):
            if abs(i) + abs(j) > r * 2 - 1:
                continue
            name = "white_concrete"
            if y in (1, 12, 15):
                name = "deepslate_tiles"
            elif y in (4, 5, 9, 10, 16, 17):
                name = "red_concrete"
            elif y in (13, 14):
                name = "ochre_froglight" if not (abs(i * j) == 2) else "blackstone"
            elif (i, j) == (0, 2) and y in (2, 3, 7):
                name = "dark_oak_planks"
            elif (i, j) == (2, 0) and y in (7, 3):
                name = "gray_stained_glass"
            put(i + 1, y, j, name)
put(1, 18, 0, "lightning_rod")
from restorer.nbt import Compound, NBTList

pos = (4, 1, 6)
blocks[pos] = BlockState(
    "minecraft:chest",
    (("facing", "south"), ("type", "single"), ("waterlogged", "false")),
)


def item(slot, name, count):
    return Compound(
        {"Slot": slot, "id": "minecraft:" + name, "Count": count}, Slot=1, id=8, Count=1
    )


chest = Compound(
    {
        "id": "minecraft:chest",
        "Items": NBTList(
            [item(0, "compass", 1), item(12, "bread", 8), item(26, "torch", 32)], 10
        ),
    },
    id=8,
    Items=9,
)
stand = Compound(
    {
        "id": "minecraft:armor_stand",
        "Pos": NBTList([1.5, 1.0, 5.5], 6),
        "Rotation": NBTList([0.0, 0.0], 5),
        "ShowArms": 1,
        "NoGravity": 1,
    },
    id=8,
    Pos=9,
    Rotation=9,
    ShowArms=1,
    NoGravity=1,
)
(out / "island.litematic").write_bytes(
    encode(
        blocks,
        (-10, -3, -9),
        (10, 18, 9),
        3465,
        "Cape Light",
        tiles={pos: chest},
        entities=[stand],
    )
)
(out / "island.json").write_text(json.dumps([[*p, v.name] for p, v in blocks.items()]))
