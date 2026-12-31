"""Offline tests for Android login lifetime, activity re-entry and JVM pipe semantics."""

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from android.python import mobile
from restorer import web
from restorer.catalog import Catalog
from restorer.deploy import Site
from restorer.mobile_process import AndroidProcess

ANDROID = Path(__file__).resolve().parents[1] / "android"


class AndroidHostTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        def create_site(*args, **kwargs):
            self.site = Site(*args, **kwargs)
            self.addCleanup(self.site.tmp.cleanup)
            return self.site

        with patch.object(web, "Site", create_site), patch.object(Catalog, "start"):
            server = web.make_server("127.0.0.1", 0, "unused", Path(folder.name) / "static", mobile=True)
        self.addCleanup(server.server_close)
        self.enterContext(patch.object(mobile, "server", server))

    def test_login_service_only_tracks_pending_profiles(self):
        self.assertIs(mobile.authorization_pending(), False)
        self.site.status = dict(state="running", device="EXAMPLE1")
        for phase in ("via_start", "via_code", "via_profile"):
            self.site.status["phase"] = phase
            self.assertIs(mobile.authorization_pending(), True)
        self.site.status["phase"] = "via_connect"
        self.assertIs(mobile.authorization_pending(), False)
        self.site.status.update(state="error", phase="via_code")
        self.assertIs(mobile.authorization_pending(), False)
        self.site.status["state"] = "running"
        self.site.stop.set()
        self.assertIs(mobile.authorization_pending(), False)

    def test_direct_auth_and_missing_server(self):
        self.site.account.code_deadline = time.monotonic() + 60
        for stage in ("code", "waiting", "online", "error", "idle"):
            self.site.account.state = dict(stage=stage, code="EXAMPLE1")
            self.assertIs(mobile.authorization_pending(), stage in ("code", "waiting"))
        with patch.object(mobile, "server", None):
            self.assertIs(mobile.authorization_pending(), False)

    def test_reentering_existing_server_preserves_job(self):
        self.site.status.update(state="running", phase="via_profile")
        with patch.object(mobile, "boot", "previous-session"), patch.object(Catalog, "start"):
            self.assertEqual(mobile.start("unused"), "previous-session")
        self.assertIs(mobile.authorization_pending(), True)

    def test_service_is_private_and_dies_with_task(self):
        namespace = "{http://schemas.android.com/apk/res/android}"
        manifest = ElementTree.parse(ANDROID / "AndroidManifest.xml")
        services = {e.get(namespace + "name"): e for e in manifest.findall("application/service")}
        service = services["io.litematica.restorer.LoginSyncService"]
        self.assertEqual(service.get(namespace + "exported"), "false")
        self.assertEqual(service.get(namespace + "stopWithTask"), "true")
        self.assertEqual(service.get(namespace + "foregroundServiceType"), "dataSync")
        permissions = {e.get(namespace + "name") for e in manifest.findall("uses-permission")}
        self.assertIn("android.permission.FOREGROUND_SERVICE", permissions)
        self.assertIn("android.permission.FOREGROUND_SERVICE_DATA_SYNC", permissions)


class AndroidProcessTests(unittest.TestCase):
    def setUp(self):
        self.jvm = Mock()
        java = SimpleNamespace(jclass=Mock(return_value=Mock(spawn=Mock(return_value=self.jvm))))
        with patch.dict(sys.modules, java=java):
            self.proc = AndroidProcess(["java"], cwd=Path("work"))

    def test_exit_code_timeout_and_shutdown(self):
        self.jvm.alive.return_value = True
        self.jvm.waitForMillis.return_value = False
        self.assertIsNone(self.proc.poll())
        with self.assertRaises(subprocess.TimeoutExpired):
            self.proc.wait(timeout=0.25)
        self.jvm.waitForMillis.assert_called_once_with(250)
        self.proc.terminate()
        self.jvm.stop.assert_called_once()
        self.proc.kill()
        self.jvm.kill.assert_called_once()
        self.jvm.alive.return_value = False
        self.jvm.waitForMillis.return_value = True
        self.jvm.exitValue.return_value = 37
        self.assertEqual(self.proc.wait(), 37)
        self.assertEqual(self.proc.poll(), 37)
        self.jvm.exitValue.assert_called_once()
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.jvm.close.assert_called_once()

    def test_utf8_command_and_output(self):
        cmd = b"account list\n"
        self.assertEqual(self.proc.stdin.write(cmd), len(cmd))
        self.jvm.write.assert_called_once_with(cmd.decode())
        self.jvm.read.side_effect = ["登录确认", "", None]
        self.assertEqual(self.proc.stdout.readline(), "登录确认\n".encode())
        self.assertEqual(self.proc.stdout.readline(), b"\n")
        self.assertEqual(self.proc.stdout.readline(), b"")


if __name__ == "__main__":
    unittest.main()
