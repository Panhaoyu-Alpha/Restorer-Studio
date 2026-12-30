from __future__ import annotations

import unittest

from restorer.nbt import NBTError, loads_nbt
from restorer.schematic import BlockState, LitematicSchematic, SchematicError
from tests.nbt_helper import make_litematic


class NBTAndSchematicTests(unittest.TestCase):
    def test_gzip_nbt_and_cross_long_palette_indices(self):
        # Five palette entries require 3 bits. Index 21 crosses a 64-bit boundary.
        indices = [value % 5 for value in range(22)]
        data = make_litematic([{
            "name": "跨边界", "size": (22, 1, 1),
            "palette": ["minecraft:air", "minecraft:stone", "minecraft:dirt", "minecraft:glass", "minecraft:oak_planks"],
            "indices": indices,
        }])
        schematic = LitematicSchematic.loads(data)
        blocks = list(schematic.regions["跨边界"].iter_blocks())
        self.assertEqual([block.state.name for block in blocks], [
            schematic.regions["跨边界"].palette[value].name for value in indices
        ])
        self.assertEqual(schematic.name, "测试建筑")
        self.assertEqual(schematic.summary()["size"], [22, 1, 1])

    def test_negative_size_uses_min_corner_storage(self):
        data = make_litematic([{
            "name": "负尺寸", "position": (5, 70, -2), "size": (-2, 1, 3),
            "palette": ["minecraft:air", "minecraft:stone"], "indices": [1] * 6,
        }])
        region = LitematicSchematic.loads(data).regions["负尺寸"]
        self.assertEqual(region.bounds, ((4, 70, -2), (5, 70, 0)))
        self.assertEqual([(b.x, b.y, b.z) for b in region.iter_blocks()][:3], [(4, 70, -2), (5, 70, -2), (4, 70, -1)])

    def test_invalid_gzip_is_rejected(self):
        with self.assertRaises(NBTError):
            loads_nbt(b"not a schematic")

    def test_old_numeric_format_is_rejected(self):
        data = make_litematic([{"name": "旧版", "size": (1, 1, 1), "palette": ["minecraft:stone"], "indices": [0]}], version=4, data_version=1139)
        with self.assertRaisesRegex(SchematicError, "1.12"):
            LitematicSchematic.loads(data)

    def test_out_of_range_palette_index_is_rejected(self):
        data = make_litematic([{
            "name": "坏索引", "size": (2, 1, 1), "palette": ["minecraft:air", "minecraft:stone"], "indices": [1, 3],
        }])
        region = LitematicSchematic.loads(data).regions["坏索引"]
        with self.assertRaisesRegex(SchematicError, "超出调色板"):
            list(region.iter_blocks())

    def test_direction_property_transforms(self):
        state = BlockState("minecraft:oak_stairs", (("facing", "north"), ("half", "bottom"), ("shape", "inner_left")))
        rotated = state.transform(90)
        self.assertEqual(dict(rotated.properties)["facing"], "east")
        mirrored = state.transform(mirror="x")
        self.assertEqual(dict(mirrored.properties)["shape"], "inner_right")
        sign = BlockState("minecraft:oak_sign", (("rotation", "0"),))
        self.assertEqual(dict(sign.transform(90).properties)["rotation"], "4")
        wall = BlockState("minecraft:stone", (("north", "true"), ("east", "false")))
        self.assertEqual(dict(wall.transform(90).properties), {"east": "true", "south": "false"})


if __name__ == "__main__":
    unittest.main()
