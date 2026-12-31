"""Local Android capture API against one-use, synthetic region snapshots."""

import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from restorer import capture, web
from restorer.catalog import Catalog
from restorer.deploy import Site
from restorer.schematic import LitematicSchematic
from tests.test_capture import world


class MobileSnapshotTests(unittest.TestCase):
    KEY = "c0ffee12" * 4

    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.base / "snapshots"
        self.root.mkdir()
        (self.base / "static").mkdir()
        self.pending = self.root / self.KEY
        self.reading = self.root / ("reading-" + self.KEY)
        self.backup = self.base / "world"
        self.backup.mkdir()
        self.keep = self.backup / "sentinel"
        self.keep.write_bytes(b"retained")

        def create_site(*args, **kwargs):
            site = Site(*args, **kwargs)
            self.addCleanup(site.tmp.cleanup)
            return site

        with patch.object(web, "Site", create_site), patch.object(Catalog, "start"):
            server = web.make_server("127.0.0.1", 0, "synthetic", self.base / "static", mobile=True)
        self.port = server.server_port
        loop = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        loop.start()
        self.addCleanup(loop.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def request(self, op, expected=200, *, authorized=True, **data):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["X-Restorer-Token"] = "synthetic"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", "/api/capture", json.dumps(dict(op=op, **data)).encode(), headers)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, expected, body[:200])
            return json.loads(body) if "json" in response.getheader("Content-Type", "") else body
        finally:
            conn.close()

    def start(self, expected=200, **changes):
        args = dict(source="disk", a=[-1, 65, 0], b=[-1, 64, 0],
                    snapshot=self.KEY, world=str(self.base / "unused"))
        args.update(changes)
        return self.request("start", expected, **args)

    def completed(self, state):
        end = time.monotonic() + 5
        while True:
            result = self.request("status")
            # Worker publishes the result just before removing its directory.
            if result["state"] != "running" and not self.reading.exists():
                break
            if time.monotonic() > end:
                self.fail(f"worker did not finish cleanup: {result}")
            time.sleep(.01)
        self.assertEqual(result["state"], state, result)
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.keep.read_bytes(), b"retained")
        return result

    def test_snapshot_captured_once_and_download_survives_cleanup(self):
        world(self.pending)
        self.start(403, authorized=False)
        self.assertTrue(self.pending.is_dir())
        started = self.start()
        ready = self.completed("ready")
        self.assertEqual(ready["id"], started["id"])
        self.assertNotEqual(ready["id"], self.KEY)
        self.assertEqual((ready["blocks"], ready["slots"], ready["entities"]), (1, 1, 1))
        self.assertNotIn(self.KEY, str(ready))
        self.start(400)
        raw = self.request("download", id=ready["id"])
        region = LitematicSchematic.loads(raw).regions["Studio"]
        self.assertEqual(region.tiles[0]["Items"][0]["count"], 17)
        self.assertEqual(region.tiles[0]["Items"][0]["Slot"], 18)
        self.assertEqual(region.entities[0]["Pos"], [.5, 1, .5])

    def test_invalid_keys_and_paths_cannot_capture_another_world(self):
        world(self.backup)
        world(self.pending)
        for key in (None, 0, {}, [], "", self.KEY.upper(), self.KEY + "0",
                    self.KEY[:-1], "../world", self.KEY + "/../world",
                    str(self.backup), "reading-" + self.KEY, "a" * 32):
            with self.subTest(key=key):
                self.start(400, snapshot=key, world=str(self.backup))
        self.assertTrue(self.pending.is_dir())
        self.assertTrue(self.keep.exists())
        self.assertEqual(self.request("status")["state"], "idle")

    def test_symlink_is_not_claimed_or_followed(self):
        world(self.backup)
        try:
            self.pending.symlink_to(self.backup, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Creating directory symlinks is unavailable")
        self.start(400)
        self.assertTrue(self.pending.is_symlink())
        self.assertTrue(self.keep.exists())
        self.assertFalse(self.reading.exists())

    def test_bad_layout_and_bounds_remove_only_the_claimed_copy(self):
        (self.pending / "region").mkdir(parents=True)
        self.start(400)
        self.assertFalse(self.reading.exists())
        self.assertFalse(self.pending.exists())
        world(self.pending)
        self.start(400, b=[1, 2])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertTrue(self.keep.exists())

    def test_unreadable_region_fails_and_releases_snapshot(self):
        world(self.pending)
        (self.pending / "region" / "r.-1.0.mca").write_bytes(b"truncated")
        started = self.start()
        failed = self.completed("error")
        self.assertNotIn(self.KEY, str(failed))
        self.request("download", 400, id=started["id"])
        self.start(400)

    def test_replay_and_busy_request_then_cancel(self):
        world(self.pending)
        another = "b" * 32
        world(self.root / another)
        entered, release = threading.Event(), threading.Event()
        read = capture.offline

        def paused(path, *args):
            entered.set()
            if not release.wait(5):
                raise AssertionError("capture was not released")
            return read(path, *args)

        with patch.object(capture, "offline", paused):
            try:
                task = self.start()
                self.assertTrue(entered.wait(2))
                self.assertTrue(self.reading.is_dir())
                self.assertFalse(self.pending.exists())
                self.start(400)
                self.start(400, snapshot=another)
                self.assertEqual(list(self.root.iterdir()), [self.reading])
                self.assertEqual(self.request("cancel")["id"], task["id"])
            finally:
                release.set()
            self.completed("cancelled")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_ordinary_mobile_import_still_uses_the_persistent_copy(self):
        world(self.backup)
        self.request("start", source="disk", a=[-1, 65, 0], b=[-1, 64, 0],
                     world=str(self.base / "ignored"), transient=True)
        self.completed("ready")
        self.assertTrue((self.backup / "region" / "r.-1.0.mca").is_file())


if __name__ == "__main__":
    unittest.main()
