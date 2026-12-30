from pathlib import Path
import unittest
from unittest.mock import patch

from restorer.schematic import BlockState, LitematicSchematic
from restorer.service import AppState
from restorer.studio import studio, state_of
from restorer.writer import encode


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.app = AppState()
        self.data = encode(
            {(0, 0, 0): state_of("oak_log[axis=y]"), (1, 0, 0): state_of("stone")},
            (0, 0, 0),
            (1, 0, 0),
            3465,
        )
        self.app.load_bytes(self.data, "demo.litematic")
        self.app.make_plan({})

    def call(self, op, **kw):
        return studio(
            self.app,
            dict(
                id=self.app.plan_id,
                op=op,
                **dict({"a": [0, 64, 0], "b": [1, 64, 0]}, **kw),
            ),
        )

    def test_history(self):
        old = self.app.plan_id
        self.call("replace", mask="stone", block="glass")
        self.assertIn("glass", self.app.export_function()[1])
        with self.assertRaises(ValueError):
            studio(self.app, {"id": old, "op": "save"})
        self.call("undo")
        self.assertNotIn("glass", self.app.export_function()[1])
        self.call("redo")
        self.call("orient", direction="x")
        self.assertIn("axis=x", self.app.export_function()[1])
        self.call("undo")
        self.assertEqual(self.call("copy", delta=[-5, 2, 0])["redo"], 0)

    def test_shapes(self):
        for op, count in [
            ("fill", 27),
            ("shell", 26),
            ("walls", 24),
            ("ball", 19),
            ("cylinder", 27),
            ("line", 3),
        ]:
            result = self.call(op, a=[4, 68, 4], b=[2, 66, 2], block="stone")
            self.assertEqual(result["block_count"], count + 2, op)
            self.call("undo")
        self.call("fill", b=[2, 66, 2], block="glass")
        self.call("hollow", b=[2, 66, 2])
        self.assertTrue(self.app.plan.blocks[1, 65, 1].is_air)
        self.call("clear")
        self.assertTrue(self.app.plan.blocks[0, 64, 0].is_air)

    def test_translations(self):
        self.assertEqual(self.call("stack", delta=[0, 1, 0], times=3)["block_count"], 8)
        self.assertEqual(self.call("omit")["block_count"], 6)
        self.assertEqual(
            self.call("move", a=[0, 65, 0], b=[1, 65, 0], delta=[0, -1, 0])[
                "world_min"
            ][1],
            64,
        )
        self.assertEqual(self.call("crop")["block_count"], 2)

    def test_merge(self):
        result = self.call(
            "merge", file=self.data, rotation=90, a=[0, 75, 0], b=[0, 75, 0]
        )
        self.assertEqual(result["block_count"], 4)
        self.assertEqual(result["size"], [2, 12, 2])
        self.assertEqual(self.call("undo")["block_count"], 2)

    def test_invalid(self):
        for txt in ("a\nkill", "stone destroy", "a[]", "stone,stone"):
            with self.assertRaises(ValueError):
                self.call("fill", block=txt)
        with self.assertRaises(ValueError):
            self.call("fill", block="stone", b=[1000, 1000, 1000])
        self.assertFalse(self.app.history)

    def test_roundtrip(self):
        for n in [2, 5, 17, 35]:
            blocks = {
                (j - 24, 1, 0): state_of(f"test:b{j%n}[axis=z]") for j in range(181)
            }
            data = encode(blocks, (-24, 1, 0), (156, 1, 0), 3465)
            region = LitematicSchematic.loads(data).regions["Studio"]
            self.assertEqual(
                [b.state for b in region.iter_blocks()], list(blocks.values())
            )

    def test_lighthouse(self):
        raw = (Path(__file__).parents[1] / "static" / "island.litematic").read_bytes()
        self.app.load_bytes(raw, "house.litematic")
        self.app.make_plan({})
        self.assertEqual(len(self.call("model")["cells"]), 1648)
        size = self.app.plan.size
        self.call(
            "replace",
            a=[-10, 64, -9],
            b=[10, 85, 9],
            mask="red_concrete",
            block="cyan_concrete",
        )
        self.assertEqual(self.app.plan.size, size)
        self.assertEqual(self.app.plan.materials["minecraft:cyan_concrete"], 134)
        self.assertEqual(
            LitematicSchematic.loads(self.call("save")).metadata["TotalBlocks"], 1648
        )

    @patch("restorer.studio.AgentExecutor")
    def test_capture_verify(self, agent):
        conn = agent.return_value
        conn.ping.return_value = {"in_world": True}
        conn.query_world_blocks.return_value = [
            "Block{minecraft:oak_log}[axis=x]",
            "Block{minecraft:air}",
        ]
        self.assertEqual(
            self.call("verify", pid=2)["counts"], {"状态错误": 1, "缺失": 1}
        )
        captured = LitematicSchematic.loads(self.call("capture", pid=2, version=3465))
        self.assertEqual(captured.metadata["TotalBlocks"], 1)
        conn.query_world_blocks.return_value = [None, "Block{minecraft:glass}"]
        self.assertEqual(
            self.call("verify", pid=2)["counts"], {"未知": 1, "方块错误": 1}
        )
        with self.assertRaises(ValueError):
            self.call("capture", pid=2, version=3465)
        conn.execute.assert_not_called()
        self.assertEqual(conn.close.call_count, 4)
