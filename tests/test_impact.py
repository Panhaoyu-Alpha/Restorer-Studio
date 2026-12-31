"""Compare a plan with real Anvil bytes before allowing an offline build."""
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from restorer.deploy import Site
from restorer.impact import compare_save, outcome
from restorer.capture import read_region
from restorer.schematic import BlockState
from restorer.service import AppState
from restorer.writer import encode
from tests.test_deploy import fixture


def footprint():
    blocks = {(x, 0, z): BlockState("minecraft:stone") for x in range(9) for z in range(9)
              if x in (0, 8) or z in (0, 8) or x == z or x + z == 8}
    return encode(blocks, (0, 0, 0), (8, 0, 8), 5141, "落点试验")


class LandingTests(unittest.TestCase):
    def setUp(self):
        self.app = AppState()
        self.app.load_bytes(footprint(), "test.litematic")
        self.app.make_plan({})
        self.site = Site(self.app)
        self.addCleanup(self.site.tmp.cleanup)
        with tempfile.TemporaryDirectory() as scratch:
            self.raw = fixture(Path(scratch))
        meta = self.site.upload(io.BytesIO(self.raw), len(self.raw))
        self.request = dict(op="preview", mode="world", version="26.4.1", world=meta["id"],
                            dim="overworld", center=[-5, 64, 4], turn=90, plan=self.app.plan_id)

    def preview(self, **options):
        return self.site.request(dict(self.request, **options))

    def test_map_and_read_only_inspection(self):
        result = self.preview()
        report = result["impact"]
        self.assertEqual(report["counts"], dict(added=44, changed=1, same=0, kept=0,
                                                removed=0, tile=1, slots=1))
        self.assertEqual(report["map"]["cells"][8], 6)
        self.assertEqual(report["map"]["width"], 9)
        self.assertEqual(report["examples"][0]["point"], (-1, 64, 0))
        self.assertNotIn("emerald", json.dumps(report))
        self.assertFalse(self.site.output.exists())
        self.assertEqual(self.site.archive.read_bytes(), self.raw)
        self.assertEqual(list(self.site.path.iterdir()), [self.site.archive])

    def test_keep_is_bound_to_new_preview_and_preserves_inventory(self):
        first = self.preview()
        second = self.preview(protect=True)
        self.assertEqual(self.app.plan.config.replace_mode, "replace")
        counts = second["impact"]["counts"]
        self.assertEqual((counts["kept"], counts["tile"], counts["slots"]), (1, 0, 0))
        self.assertEqual(second["impact"]["written"], 44)
        with self.assertRaises(ValueError):
            self.site.request(dict(op="start", confirm=True, key=first["key"]))
        self.site.request(dict(op="start", confirm=True, key=second["key"]))
        self.site.worker.join(5)
        self.assertEqual(self.site.status["state"], "done")
        self.assertIn("写入 44 格，跳过 1 格", self.site.status["message"])
        with ZipFile(self.site.output) as world:
            name = "World/dimensions/minecraft/overworld/region/r.-1.0.mca"
            (self.site.path / "r.-1.0.mca").write_bytes(world.read(name))
            chunk = read_region(self.site.path, -1, 0)
            self.assertEqual(chunk["block_entities"][0]["Items"][0]["count"], 17)

    def test_changed_plan_during_read_cannot_be_confirmed(self):
        def change(*args):
            self.app.make_plan({"rotation": 90})
            return compare_save(*args)

        with patch("restorer.deploy.compare_save", change), self.assertRaisesRegex(ValueError, "计划已变化"):
            self.preview()
        self.assertIsNone(self.site.pending)

    def test_missing_height_blocks_old_review(self):
        first = self.preview()
        with self.assertRaisesRegex(ValueError, "区段"):
            self.preview(center=[-5, 85, 4])
        with self.assertRaises(ValueError):
            self.site.request(dict(op="start", confirm=True, key=first["key"]))

    def test_same_state_is_still_an_inventory_risk(self):
        self.app.load_bytes(encode({(0, 0, 0): BlockState("minecraft:chest")},
                                   (0, 0, 0), (0, 0, 0), 5141), "c.litematic")
        self.app.make_plan({})
        r = self.preview(center=[-1, 64, 0], plan=self.app.plan_id)
        self.assertEqual(r["impact"]["counts"]["same"], 1)
        self.assertEqual(r["impact"]["counts"]["tile"], 1)

    def test_removed_and_kept(self):
        air, rock = BlockState("minecraft:cave_air"), BlockState("minecraft:stone")
        self.assertEqual(outcome(rock, air, False), "removed")
        self.assertEqual(outcome(rock, air, True), "kept")
        self.assertEqual(outcome(air, rock, True), "added")
        self.assertEqual(outcome(rock, rock, False), "same")

    def test_map_size_bounded_for_sparse_bounds(self):
        plan = replace(self.app.plan, world_min=(-1234, 64, -134), world_max=(-1, 65, 125),
                       blocks={(-1, 64, 0): BlockState("minecraft:air"),
                               (-1, 65, 0): BlockState("minecraft:glass")})
        r = compare_save(self.site.archive, self.site.meta, "overworld", plan, 5141)
        self.assertLessEqual(len(r["map"]["cells"]), 48*48)
        self.assertEqual(max(r["map"]["cells"]), 6)
        self.assertEqual((r["counts"]["added"], r["counts"]["removed"]), (1, 1))
