import unittest
from unittest.mock import patch
from restorer.nbt import Compound as C, NBTList as L, loads_nbt, payload_bytes
from restorer.writer import encode
from restorer.schematic import BlockState
from restorer.service import AppState, BuildStateError
from restorer.studio import studio
from tests.test_service import FakeAgentExecutor


def chest(n=1, extra=None):
    items = L(
        [
            C(dict(Slot=i, id="minecraft:diamond", count=20), Slot=1, id=8, count=3)
            for i in range(n)
        ],
        10,
    )
    if extra:
        items[0]["components"] = extra
        items[0].types["components"] = 10
    return C(dict(id="minecraft:chest", Items=items), id=8, Items=9)


def mob():
    rider = C(dict(id="minecraft:chicken", UUID=[1, 2, 3, 4]), id=8, UUID=11)
    return C(
        dict(
            id="minecraft:pig",
            Pos=L([0.25, 1.0, 0.5], 6),
            Motion=L([1.0, 0.0, 0.0], 6),
            Rotation=L([0.0, 0.0], 5),
            Passengers=L([rider], 10),
            UUID=[0, 3, 4, 5],
        ),
        id=8,
        Pos=9,
        Motion=9,
        Rotation=9,
        Passengers=9,
        UUID=11,
    )


class DataTests(unittest.TestCase):
    def prepare(self, tile=None, entity=None, **options):
        data = encode(
            {(0, 0, 0): BlockState("minecraft:chest")},
            (0, 0, 0),
            (2, 2, 0),
            3953,
            tiles={(0, 0, 0): tile or chest()},
            entities=[entity] if entity else [],
        )
        self.s = AppState()
        self.s.load_bytes(data, "test.litematic")
        return self.s.make_plan(options)

    def act(self, op, **kw):
        return studio(self.s, dict(op=op, id=self.s.plan_id, **kw))

    def test_tag_roundtrip(self):
        tag = C(
            {
                str(k): v
                for k, v in enumerate(
                    [
                        None,
                        -7,
                        222,
                        17777,
                        2**56,
                        1.25,
                        -3.125,
                        [-128, 12, 127],
                        "名字🐈\x00",
                        L([L([3.0], 6)], 9),
                        C({"ok": 1}, ok=1),
                        [1, -3],
                        [1, -(2**62)],
                    ]
                )
                if k
            },
            **{str(k): k for k in range(1, 13)},
        )
        extra = C({"minecraft:custom_data": tag}, **{"minecraft:custom_data": 10})
        self.prepare(chest(extra=extra))
        for op in ("save", "structure"):
            data = self.act(op)
            self.s.load_bytes(data, "test")
            self.s.make_plan({})
            out = next(iter(self.s.plan.tiles.values()))["Items"][0]["components"]
            self.assertEqual(payload_bytes(10, out), payload_bytes(10, extra))

    def test_transform(self):
        self.prepare(entity=mob(), rotation=90, mirror="x")
        plan = self.s.plan
        self.assertIn((0, 64, 1), plan.tiles)
        e = plan.entities[0]
        self.assertEqual(e["Pos"], [0.5, 65.0, 1.75])
        self.assertEqual(e["Motion"], [0, 0, -1])
        self.assertEqual(e["Rotation"], [90, 0])
        func = plan.to_mcfunction()
        self.assertIn("summon minecraft:pig 0.5 65.0 1.75", func)
        self.assertIn("Passengers", func)
        self.assertNotIn("UUID", func)
        self.assertIn(
            "UUID", loads_nbt(self.act("save"))[1]["Regions"]["Studio"]["Entities"][0]
        )

    def test_keep(self):
        summary = self.prepare(chest(27), replace_mode="keep")
        self.assertTrue(summary["contents"]["long"])
        self.assertEqual(len(self.s.plan.commands), 1)
        self.assertTrue(self.s.plan.commands[0].endswith(" keep"))

    def test_full_chest(self):
        comp = C(
            {
                "minecraft:custom_data": C(
                    {f"key{i}": i for i in range(80)},
                    **{f"key{i}": 3 for i in range(80)},
                )
            },
            **{"minecraft:custom_data": 10},
        )
        summary = self.prepare(chest(27, comp))
        self.assertEqual(summary["contents"]["slots"], 27)
        self.assertEqual(summary["contents"]["long"], 0)
        cmds = self.s.plan.commands
        self.assertTrue(all(len(c) <= 250 for c in cmds))
        self.assertTrue(any("key79" in c for c in cmds))
        self.assertIn("Items", cmds[-2])
        self.assertTrue(cmds[-1].startswith("/data remove storage"))
        self.assertTrue(any("Slot:26b" in c for c in cmds))

    def test_preflight(self):
        t = chest()
        t["CustomName"] = "超" * 400
        t.types["CustomName"] = 8
        self.prepare(tile=t)
        with patch("restorer.service.AgentExecutor") as agent:
            with self.assertRaises(BuildStateError):
                self.s.start_build(
                    dict(
                        pid=8,
                        plan_id=self.s.plan_id,
                        confirm=True,
                        confirm_contents=True,
                    )
                )
            agent.assert_not_called()
        self.assertIn("超" * 400, self.s.export_function()[1])

    def test_same_block(self):
        for mode, n in [("keep", 1), ("replace", 2)]:
            self.prepare(entity=mob(), replace_mode=mode)
            e = FakeAgentExecutor(123)
            e.world_responses = {(-1, 64, 0): "Block{minecraft:chest}"}
            with self.assertRaises(BuildStateError):
                self.s.start_build(dict(pid=123, plan_id=self.s.plan_id, confirm=True))
            with patch("restorer.service.AgentExecutor", return_value=e):
                self.s.start_build(
                    dict(
                        pid=123,
                        plan_id=self.s.plan_id,
                        confirm=True,
                        confirm_contents=True,
                    )
                )
                self.s._worker.join(2)
            self.assertEqual(len(e.commands), n)
            self.assertTrue(e.commands[-1].startswith("/summon"))
            if mode == "replace":
                self.assertIn("minecraft:diamond", e.commands[0])

    def test_edit(self):
        self.prepare(entity=mob())
        box = dict(a=[-1, 64, 0], b=[0, 65, 0])
        self.act("stack", times=2, delta=[0, 0, 8], **box)
        self.assertEqual(len(self.s.plan.entities), 3)
        self.assertEqual(self.s.plan.tiles[-1, 64, 16]["z"], 16)
        self.act("replace", mask="chest", block="stone", **box)
        self.assertEqual(len(self.s.plan.tiles), 2)
        self.act("undo")
        self.assertEqual(len(self.s.plan.tiles), 3)
        self.act("move", delta=[0, 4, 0], **box)
        self.assertIn((-1, 68, 0), self.s.plan.tiles)
        self.assertIn(69, [e["Pos"][1] for e in self.s.plan.entities])
        self.act("crop", a=[-1, 68, 0], b=[0, 70, 0])
        self.assertEqual(len(self.s.plan.entities), 1)
        self.assertEqual(len(self.s.plan.tiles), 1)

    def test_policy(self):
        self.prepare(entity=mob())
        self.act("copy", a=[-1, 64, 0], b=[0, 65, 0], delta=[5, 0, 0])
        self.act("policy", write_tiles=False, write_entities=False)
        self.assertEqual(len(self.s.plan.tiles), 2)
        self.act("undo")
        self.assertEqual(len(self.s.plan.commands), 1)
        self.assertEqual(len(self.s.plan.entities), 1)

    def test_disable(self):
        self.prepare(entity=mob(), write_tiles=False, write_entities=False)
        self.assertEqual(
            self.s.plan.commands, ["/setblock -1 64 0 minecraft:chest replace"]
        )
        self.assertEqual(len(self.act("inspect")["rows"]), 2)
        self.assertEqual(
            len(loads_nbt(self.act("save"))[1]["Regions"]["Studio"]["Entities"]), 1
        )

    def test_linebreak(self):
        t = chest()
        t["CustomName"] = "hello\nsay hello"
        t.types["CustomName"] = 8
        self.prepare(tile=t)
        with self.assertRaises(ValueError):
            self.s.export_function()
        self.assertTrue(self.act("structure"))
