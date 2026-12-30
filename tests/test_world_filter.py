from __future__ import annotations

import unittest

from restorer.schematic import BlockState
from restorer.world_filter import (
    WorldScanCancelled,
    parse_world_block_text,
    scan_and_filter_blocks,
    should_skip_existing,
)


class WorldFilterTests(unittest.TestCase):
    def test_parse_block_state_strings(self):
        self.assertEqual(parse_world_block_text("Block{minecraft:stone}"), ("minecraft:stone", {}))
        self.assertEqual(
            parse_world_block_text("Block{minecraft:oak_log}[axis=z]"),
            ("minecraft:oak_log", {"axis": "z"}),
        )
        self.assertEqual(
            parse_world_block_text("Block{minecraft:furnace}[facing=north,lit=false]"),
            ("minecraft:furnace", {"facing": "north", "lit": "false"}),
        )
        self.assertEqual(
            parse_world_block_text("Block{mymod:magic_block}[mode=2]"),
            ("mymod:magic_block", {"mode": "2"}),
        )
        self.assertIsNone(parse_world_block_text(None))
        self.assertIsNone(parse_world_block_text("?"))

    def test_replace_mode_skip_semantics(self):
        stone = BlockState("minecraft:stone", ())
        log = BlockState("minecraft:oak_log", (("axis", "y"),))
        self.assertTrue(should_skip_existing("Block{minecraft:stone}", stone, "replace"))
        self.assertFalse(should_skip_existing("Block{minecraft:dirt}", stone, "replace"))
        self.assertFalse(should_skip_existing(None, stone, "replace"))
        self.assertTrue(should_skip_existing("Block{minecraft:oak_log}[axis=y]", log, "replace"))
        # Different property value or extra unrequested property difference -> do not skip.
        self.assertFalse(should_skip_existing("Block{minecraft:oak_log}[axis=x]", log, "replace"))
        self.assertFalse(should_skip_existing("Block{minecraft:oak_log}", log, "replace"))

    def test_keep_mode_and_air_semantics(self):
        stone = BlockState("minecraft:stone", ())
        air = BlockState("minecraft:air", ())
        self.assertTrue(should_skip_existing("Block{minecraft:dirt}", stone, "keep"))
        self.assertFalse(should_skip_existing("Block{minecraft:air}", stone, "keep"))
        self.assertFalse(should_skip_existing("Block{minecraft:cave_air}", stone, "keep"))
        self.assertFalse(should_skip_existing(None, stone, "keep"))
        # Desired air clearing only skips when world is known to be air already.
        self.assertTrue(should_skip_existing("Block{minecraft:air}", air, "replace"))
        self.assertFalse(should_skip_existing("Block{minecraft:stone}", air, "replace"))
        self.assertFalse(should_skip_existing(None, air, "replace"))

    def test_scan_batches_and_stats(self):
        blocks = {(x, 64, 0): BlockState("minecraft:stone", ()) for x in range(5)}
        calls = []

        def fake_query(pts):
            calls.append(len(pts))
            table = {0: "Block{minecraft:stone}", 1: None, 2: "Block{minecraft:dirt}", 3: "Block{minecraft:stone}"}
            return [table.get(p[0], "Block{minecraft:air}") for p in pts]

        filtered, stats = scan_and_filter_blocks(fake_query, blocks, "replace", batch_size=2)
        self.assertEqual(calls, [2, 2, 1])
        self.assertEqual(stats["scanned_blocks"], 5)
        self.assertEqual(stats["skipped_blocks"], 2)  # positions 0 and 3
        self.assertEqual(stats["unknown_blocks"], 1)
        self.assertEqual(set(filtered), {(1, 64, 0), (2, 64, 0), (4, 64, 0)})

    def test_scan_can_be_cancelled(self):
        blocks = {(x, 64, 0): BlockState("minecraft:stone", ()) for x in range(10)}
        with self.assertRaises(WorldScanCancelled):
            scan_and_filter_blocks(lambda pts: ["Block{minecraft:air}"] * len(pts), blocks, "replace", is_stopped=lambda: True)


if __name__ == "__main__":
    unittest.main()
