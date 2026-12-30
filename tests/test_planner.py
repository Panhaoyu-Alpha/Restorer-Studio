from __future__ import annotations

import unittest

from restorer.planner import PlacementConfig, create_plan
from restorer.schematic import LitematicSchematic
from tests.nbt_helper import make_litematic


def load(regions):
    return LitematicSchematic.loads(make_litematic(regions))


def _simulate_commands(commands):
    """Apply generated fill/setblock strings to a virtual world for exact-cover checks."""
    from restorer.schematic import BlockState
    world = {}
    for cmd in commands:
        parts = cmd.removeprefix("/").split()
        if parts[0] == "setblock":
            x, y, z = map(int, parts[1:4])
            state_text = parts[4]
            replace = parts[5]
            name, props = _parse_state_text(state_text)
            if replace == "keep" and (x, y, z) in world:
                continue
            world[(x, y, z)] = BlockState(name, props)
        elif parts[0] == "fill":
            x0, y0, z0, x1, y1, z1 = map(int, parts[1:7])
            name, props = _parse_state_text(parts[7])
            replace = parts[8]
            for x in range(min(x0, x1), max(x0, x1) + 1):
                for y in range(min(y0, y1), max(y0, y1) + 1):
                    for z in range(min(z0, z1), max(z0, z1) + 1):
                        if replace == "keep" and (x, y, z) in world:
                            continue
                        world[(x, y, z)] = BlockState(name, props)
        else:
            raise AssertionError(f"unexpected command: {cmd}")
    return world


def _parse_state_text(text):
    name = text
    props = ()
    if "[" in text:
        base, rest = text.split("[", 1)
        name = base
        inner = rest.rstrip("]")
        props = tuple(sorted(p.split("=", 1) for p in inner.split(",") if p)) if inner else ()
    return name, props


class PlannerTests(unittest.TestCase):
    def test_center_base_alignment_and_fill_runs(self):
        schematic = load([{"name": "主体", "size": (4, 2, 6), "palette": ["minecraft:stone"], "indices": [0] * 48}])
        plan = create_plan(schematic, PlacementConfig(center=(100, 64, 200)))
        self.assertEqual(plan.world_min, (99, 64, 198))
        self.assertEqual(plan.world_max, (102, 65, 203))
        self.assertEqual(plan.block_count, 48)
        # Solid 4x2x6 box collapses into a single 3D /fill instead of 12 row strips.
        self.assertEqual(plan.fill_count, 1)
        self.assertEqual(plan.setblock_count, 0)
        self.assertEqual(len(plan.commands), 1)
        self.assertTrue(plan.commands[0].startswith("/fill "))

    def test_vertical_center_alignment(self):
        schematic = load([{"name": "主体", "size": (1, 5, 1), "palette": ["minecraft:stone"], "indices": [0] * 5}])
        plan = create_plan(schematic, PlacementConfig(center=(0, 100, 0), y_mode="center"))
        self.assertEqual(plan.world_min, (0, 98, 0))
        self.assertEqual(plan.world_max, (0, 102, 0))

    def test_rotation_moves_coordinates_and_block_states(self):
        schematic = load([{
            "name": "方向", "size": (2, 1, 1),
            "palette": ["minecraft:air", ("minecraft:observer", {"facing": "north"}), ("minecraft:oak_log", {"axis": "x"})],
            "indices": [1, 2],
        }])
        plan = create_plan(schematic, PlacementConfig(center=(0, 64, 0), rotation=90))
        self.assertEqual(plan.world_min, (0, 64, 0))
        self.assertEqual(plan.world_max, (0, 64, 1))
        states = [plan.blocks[(0, 64, 0)], plan.blocks[(0, 64, 1)]]
        self.assertEqual(dict(states[0].properties)["facing"], "east")
        self.assertEqual(dict(states[1].properties)["axis"], "z")

    def test_air_is_skipped_by_default_and_included_on_request(self):
        schematic = load([{"name": "空气", "size": (2, 1, 1), "palette": ["minecraft:air", "minecraft:stone"], "indices": [0, 1]}])
        skipped = create_plan(schematic, PlacementConfig())
        self.assertEqual(skipped.block_count, 1)
        included = create_plan(schematic, PlacementConfig(include_air=True))
        self.assertEqual(included.block_count, 2)
        self.assertIn("air", included.commands[0])

    def test_last_region_wins_on_overlap(self):
        schematic = load([
            {"name": "A", "size": (1, 1, 1), "palette": ["minecraft:stone"], "indices": [0]},
            {"name": "B", "size": (1, 1, 1), "palette": ["minecraft:dirt"], "indices": [0]},
        ])
        plan = create_plan(schematic, PlacementConfig())
        self.assertEqual(plan.duplicate_count, 1)
        self.assertEqual(next(iter(plan.blocks.values())).name, "minecraft:dirt")
        self.assertEqual(len(plan.commands), 1)

    def test_later_air_cancels_earlier_region_even_when_air_is_skipped(self):
        schematic = load([
            {"name": "A", "size": (1, 1, 1), "palette": ["minecraft:stone"], "indices": [0]},
            {"name": "B", "size": (1, 1, 1), "palette": ["minecraft:air"], "indices": [0]},
        ])
        plan = create_plan(schematic, PlacementConfig())
        self.assertEqual(plan.block_count, 0)
        self.assertEqual(plan.commands, [])

    def test_region_subset(self):
        schematic = load([
            {"name": "A", "position": (0, 0, 0), "size": (1, 1, 1), "palette": ["minecraft:stone"], "indices": [0]},
            {"name": "B", "position": (10, 0, 0), "size": (1, 1, 1), "palette": ["minecraft:dirt"], "indices": [0]},
        ])
        plan = create_plan(schematic, PlacementConfig(regions=("B",), center=(0, 64, 0)))
        self.assertEqual(plan.world_min, (0, 64, 0))
        self.assertEqual(plan.block_count, 1)
        self.assertEqual(plan.selected_regions, ("B",))

    def test_fill_volume_limit_is_split(self):
        length = 32769
        schematic = load([{"name": "长线", "size": (length, 1, 1), "palette": ["minecraft:stone"], "indices": [0] * length}])
        plan = create_plan(schematic, PlacementConfig())
        self.assertEqual(plan.fill_count, 1)
        self.assertEqual(plan.setblock_count, 1)
        self.assertEqual(plan.block_count, length)
        first_end = plan.world_min[0] + 32767
        second_start = first_end + 1
        self.assertIn(f"{first_end} 64 0", plan.commands[0])
        self.assertEqual(plan.commands[1], f"/setblock {second_start} 64 0 minecraft:stone replace")

    def test_solid_box_and_large_volume_splitting_stay_under_limit(self):
        # 100*40*40 = 160,000 blocks: should need only a handful of fills, all <=32768 volume.
        length_x, height, length_z = 100, 40, 40
        volume = length_x * height * length_z
        schematic = load([{"name": "实心体", "size": (length_x, height, length_z), "palette": ["minecraft:stone"], "indices": [0] * volume}])
        plan = create_plan(schematic, PlacementConfig())
        self.assertEqual(plan.block_count, volume)
        self.assertLessEqual(len(plan.commands), 8)
        simulated = _simulate_commands(plan.commands)
        self.assertEqual(simulated, plan.blocks)

    def test_mixed_material_3d_commands_cover_exact_target(self):
        # Layered walls with checkerboard pattern to exercise partial cuboid merging.
        size_x, size_y, size_z = 7, 5, 9
        palette = ["minecraft:air", "minecraft:stone", "minecraft:oak_log"]
        indices = [
            0 if (x + y + z) % 7 == 0 else (1 if (x + z) % 3 else 2)
            for y in range(size_y) for z in range(size_z) for x in range(size_x)
        ]
        schematic = load([{"name": "混合", "size": (size_x, size_y, size_z), "palette": palette, "indices": indices}])
        plan = create_plan(schematic, PlacementConfig(center=(12, 70, -5), rotation=90))
        simulated = _simulate_commands(plan.commands)
        self.assertEqual(simulated, plan.blocks)

    def test_mcfunction_has_no_leading_slash(self):
        schematic = load([{"name": "单体", "size": (1, 1, 1), "palette": ["minecraft:stone"], "indices": [0]}])
        plan = create_plan(schematic, PlacementConfig())
        function = plan.to_mcfunction("测试")
        command_lines = [line for line in function.splitlines() if line and not line.startswith("#")]
        self.assertEqual(command_lines, ["setblock 0 64 0 minecraft:stone replace"])


if __name__ == "__main__":
    unittest.main()
