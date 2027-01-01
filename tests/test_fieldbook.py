"""Full-resolution planning, clipping, shapes, pagination and identity."""
from pathlib import Path
import unittest
from xml.etree import ElementTree

from restorer.fieldbook import pattern
from restorer.schematic import LitematicSchematic
from restorer.service import AppState
from restorer.studio import studio, state_of
from restorer.writer import encode


ROOT = Path(__file__).resolve().parents[1]


class ConstructionTests(unittest.TestCase):
    def setUp(self):
        self.app = AppState()
        self.app.load_bytes((ROOT/"static/island.litematic").read_bytes(), "test.litematic")
        self.app.make_plan({})

    def call(self, op="report", **fields):
        plan = self.app.plan
        return studio(self.app, dict({"a": list(plan.world_min), "b": list(plan.world_max),
                                     "id": self.app.plan_id, "op": op}, **fields))

    def test_identity(self):
        app = ElementTree.parse(ROOT/"android/AndroidManifest.xml").getroot()
        self.assertEqual(app.get("package"), "io.litematica.restorer.studio.mobile")
        label = "{http://schemas.android.com/apk/res/android}label"
        self.assertEqual(app.find("application").get(label), "Restorer Studio")

    def test_read_only_and_paging(self):
        key = self.app.plan_id
        lines = self.call(mode="layers")
        self.assertEqual(lines["total"], 22)
        self.assertEqual(sum(n for y, n in lines["rows"]), 1648)
        self.assertEqual(self.call(mode="palette")["solid"], 1648)
        first = self.call(mode="find", material="minecraft:stone")
        second = self.call(mode="find", material="minecraft:stone", page=1)
        self.assertEqual(first["total"], 222)
        self.assertEqual(len(first["rows"]), 40)
        self.assertNotEqual(first["rows"][0], second["rows"][0])
        self.assertEqual(self.app.plan_id, key)
        self.assertFalse(self.app.history)
        for fields in (dict(mode="change"),dict(mode="bad"),dict(mode="find",page=-1),
                       dict(mode="chunks",page=True),dict(mode="layers",id="stale")):
            with self.assertRaises(ValueError):
                self.call(**fields)

    def test_clipped_export(self):
        self.assertEqual(self.call(mode="check",kind="tile")["total"], 1)
        p = next(iter(self.app.plan.tiles))
        for bare in (True, False):
            data = self.call("selection", a=list(p), b=list(p), bare=bare)
            sub = LitematicSchematic.loads(data)
            self.assertEqual(sub.total_volume, 1)
            self.assertEqual(sub.block_entity_count, int(not bare))
        self.assertEqual(len(self.app.plan.tiles),1)
        self.assertEqual(LitematicSchematic.loads(self.call("selection")).entity_count,1)
        self.assertEqual(LitematicSchematic.loads(self.call("selection",bare=True)).entity_count,0)
        for b in ([100000,10000,10000], [120,120,120]):
            with self.assertRaises(ValueError):
                self.call("selection",a=[120,120,120],b=b)

    def test_layer_counts_are_not_sampled(self):
        stone=state_of("stone")
        blocks={(x,0,z):stone for x in range(200) for z in range(130)}
        self.app.load_bytes(encode(blocks,(0,0,0),(199,0,129),3465), "large.litematic")
        self.app.make_plan({})
        self.assertGreater(self.call("model")["step"],1)
        self.assertEqual(self.call(mode="layers")["solid"],26000)
        self.assertEqual(self.call(mode="find",material=stone.name)["total"],26000)

    def test_inspection(self):
        self.app.plan.blocks = {
            (0,0,0):state_of("water"),(-1,2,0):state_of("red_sand"),
            (0,1,0):state_of("command_block"),(0,2,0):state_of("mod:item"),
            (-17,2,0):state_of("redstone_wire"),(0,3,0):state_of("air"),
            (0,4,0):state_of("oak_stairs[waterlogged=true]"),
            (0,5,0):state_of("gravel")}
        opts = dict(a=[1,5,0], b=[-17,0,0])
        out = self.call(mode="check",**opts)
        self.assertEqual(out["totals"],dict(fluid=2,fall=1,special=1,custom=1,circuit=1,clear=1))
        self.assertEqual(self.call(mode="check",kind="fall",**opts)["rows"][0][0],[-1,2,0])
        self.assertEqual(self.call(mode="chunks",**opts)["rows"],[((-2,0),1),((-1,0),1),((0,0),5)])

    def test_change_and_undo(self):
        self.call("replace", mask="red_concrete",block="cyan_concrete")
        self.assertEqual(self.call(mode="change")["totals"], {"changed":134})
        self.call("crop",a=[4,68,6],b=[4,68,6])
        self.assertEqual(self.call(mode="change")["totals"], {"removed":1647})
        self.call("undo")
        self.assertEqual(self.call(mode="change")["total"],134)

    def test_tool_geometry(self):
        box = ((0,0,0),(4,4,4),2)
        self.assertEqual(pattern("checker",(2,0,1),*box),2)
        self.assertEqual(pattern("bands",(2,4,1),*box),1)
        self.assertTrue(pattern("stairs",(3,3,0),*box))
        self.assertTrue(pattern("gable",(2,4,2),*box))
        self.assertFalse(pattern("dome",(2,0,2),*box))
        self.assertTrue(pattern("dome",(2,4,2),*box))
        for op in ("globe","tube","frame"):
            self.assertFalse(pattern(op,(2,2,2),*box))
        self.assertTrue(pattern("tube",(2,2,4),*box))

    def test_all_shapes_with_history(self):
        opts = dict(a=[24,68,24],b=[20,64,20],block="stone",accent="glass",spacing=2)
        for op,count in (("frame",44),("pillars",45),("checker",125),("bands",125),
                         ("stairs",25),("gable",25),("tube",60),("globe",None),("dome",None)):
            with self.subTest(op=op):
                new = self.call(op,**opts)["block_count"]-1648
                self.assertGreater(new,0)
                if count:self.assertEqual(new,count)
                self.assertEqual(self.call("undo")["block_count"],1648)
        for change in (dict(spacing=0),dict(spacing=False),dict(a=[1000,1000,1000])):
            with self.assertRaises(ValueError):
                self.call("checker",**(opts|change))
