"""Document consistency, login expiry and task lifecycle regressions."""
import time
import unittest
from unittest.mock import patch

from restorer.account import Account
from restorer.catalog import Catalog
from restorer.deploy import Site
from restorer.service import AppState, BuildStateError
from restorer.studio import studio
from tests.test_player import single


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.app = AppState()
        self.assertEqual(self.app.workspace(), dict(source=None, plan=None))
        self.source = self.app.load_bytes(single(), "test.litematic", ".")
        self.app.make_plan({"revision": self.source["source_id"] + "."})
        self.old = self.source["source_id"] + "." + self.app.plan_id

    def edit(self):
        return studio(self.app, dict(id=self.app.plan_id, op="replace",
                                    a=[0, 64, 0], b=[0, 64, 0],
                                    mask="stone", block="gold_block"))

    def test_resume_history(self):
        result = self.edit()
        loaded = self.app.workspace()
        self.assertEqual(loaded["source"], self.source)
        self.assertEqual(loaded["plan"]["plan_id"], result["plan_id"])
        self.assertEqual(loaded["plan"]["undo"], 1)
        self.assertEqual(loaded["plan"]["materials"][0]["name"], "minecraft:gold_block")
        studio(self.app, dict(op="undo", id=self.app.plan_id))
        self.assertEqual(self.app.workspace()["plan"]["redo"], 1)

    def test_old_tab_cannot_replace_or_export_newer_document(self):
        self.edit()
        with self.assertRaises(BuildStateError):
            self.app.make_plan({"revision": self.old})
        with self.assertRaises(BuildStateError):
            self.app.load_bytes(single(), "other.litematic", self.old)
        with self.assertRaises(BuildStateError):
            self.app.export_function(self.old)
        with self.assertRaises(BuildStateError):
            self.app.preview(64, self.old)
        self.assertIn("gold_block", self.app.export_function()[1])

    def test_edit_while_calculating_new_plan(self):
        from restorer.service import create_plan

        def concurrent(*args):
            self.edit()
            return create_plan(*args)

        with patch("restorer.service.create_plan", concurrent):
            with self.assertRaises(BuildStateError):
                self.app.make_plan({"revision": self.old})
        self.assertIn("gold_block", self.app.export_function()[1])


class LifecycleTests(unittest.TestCase):
    def test_cancel_does_not_discard_completed_job(self):
        site = Site(AppState())
        self.addCleanup(site.tmp.cleanup)
        with self.assertRaises(ValueError):
            site.request(dict(op="cancel"))
        finished = dict(state="done", job="job", download=True, message="finished")
        site.status = finished.copy()
        self.assertEqual(site.request(dict(op="cancel", job="job")), finished)
        self.assertFalse(site.stop.is_set())
        self.assertIn("ticket",site.request(dict(op="ticket",job="job")))

    def test_device_expiry(self):
        login = Account()
        login.state = dict(stage="code", code="SAMPLE")
        login.code_deadline = time.monotonic()+300
        self.assertGreater(login.snapshot()["remaining"], 0)
        login.code_deadline = time.monotonic()-1
        self.assertNotIn("code", login.snapshot())

    def test_mcc_options_by_platform_and_version(self):
        for machine, auto in [("arm64", False), ("x86_64", True)]:
            with patch("restorer.catalog.platform.machine",return_value=machine):
                rows = {row["id"]: row for row in Catalog().view()["versions"]}
            self.assertEqual(rows["26.3"]["mccAuto"], auto)
            self.assertFalse(rows["26.3"]["mccManual"])
            self.assertTrue(rows["26.2"]["mccManual"])
            for key in ("26.4.1", "26.2-snapshot-4"):
                self.assertFalse(rows[key]["mccAuto"] or rows[key]["mccManual"])
