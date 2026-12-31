"""Exercise the shipped archive outside the source tree and without site-packages."""

import http.client
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from zipfile import ZipFile

from scripts import build_portable as portable
from tests.test_deploy import fixture, schematic


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.base / "独立 工作台.pyz"

    def test_reproducible_allowlist_and_safety_checks(self):
        first = portable.build(self.file).read_bytes()
        self.assertEqual(first, portable.build(self.file).read_bytes())
        with ZipFile(self.file) as z:
            self.assertEqual(set(z.namelist()), {*portable.FILES, "__main__.py", "NOTICE.txt"})
            self.assertEqual(z.read(portable.AGENT), (portable.ROOT / portable.AGENT).read_bytes())
            self.assertNotIn("lr-mobile.properties", ZipFile(io.BytesIO(z.read(portable.AGENT))).namelist())
        private = io.BytesIO((portable.ROOT / portable.AGENT).read_bytes())
        with ZipFile(private, "a") as jar:
            jar.writestr("lr-mobile.properties", "key=example")
        with self.assertRaisesRegex(ValueError, "配对"):
            portable.check_agent(private.getvalue())
        with self.assertRaises(ValueError):
            portable.build(self.base / "app.py")

    def test_reject_extra_content_and_invalid_port(self):
        portable.build(self.file)
        cmd = [sys.executable, "-I", "-S", str(self.file)]
        invalid = subprocess.run(cmd + ["--port", "65536"], capture_output=True, timeout=10)
        self.assertEqual(invalid.returncode, 2)
        with ZipFile(self.file, "a") as z:
            z.writestr("../outside.txt", "unexpected")
        bad = subprocess.run(cmd + ["--help"], capture_output=True, timeout=10)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"Unexpected portable package contents", bad.stderr)

    def test_workbench_with_only_stdlib(self):
        self.check_workbench(False)

    def test_mobile_workbench_with_only_stdlib(self):
        self.check_workbench(True)

    def check_workbench(self, mobile):
        portable.build(self.file)
        cwd = self.base / "empty"
        cwd.mkdir()
        # Block the optional catalogue refresh without any network dependency.
        proxy = "http://127.0.0.1:1"
        env = dict(os.environ, HOME=str(self.base), USERPROFILE=str(self.base),
                   TMPDIR=str(self.base), TEMP=str(self.base), TMP=str(self.base),
                   HTTPS_PROXY=proxy, https_proxy=proxy, NO_PROXY="", no_proxy="")
        output = self.base / "startup.txt"
        cmd = [sys.executable, "-I", "-S", "-u", "-X", "utf8", str(self.file),
               "--no-browser", "--port", "0"]
        if mobile:
            cmd.append("--mobile")
        with output.open("wb") as log, subprocess.Popen(
            cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT
        ) as proc:
            try:
                for _ in range(200):
                    url = re.search(rb"http://127[.]0[.]0[.]1:([0-9]+)/", output.read_bytes())
                    if url or proc.poll() is not None:
                        break
                    time.sleep(0.05)
                self.assertTrue(url, output.read_text(encoding="utf8"))
                port = int(url[1])
                token = ""

                def call(path, payload=None, expected=200):
                    headers = {"X-Restorer-Token": token}
                    if isinstance(payload, dict):
                        payload = json.dumps(payload).encode()
                        headers["Content-Type"] = "application/json"
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
                    try:
                        connection.request("GET" if payload is None else "POST", path, payload, headers)
                        response = connection.getresponse()
                        data = response.read()
                        self.assertEqual(response.status, expected, (path, data[:200]))
                        return json.loads(data) if "json" in response.getheader("Content-Type") else data
                    finally:
                        connection.close()

                call("/api/health", expected=403)
                page = call("/")
                token = re.search(rb'name="restorer-token" content="([^"]+)"', page)[1].decode()
                self.assertEqual(b'id="mobile-login"' in page, mobile)
                self.assertNotIn(b'id="phone"', page)
                script = call("/static/capture.js")
                self.assertEqual(b'"md-nav"' in script, mobile)
                self.assertNotIn(b"phone.finishFile(", script)
                self.assertEqual(b".android .md-nav" in call("/static/style.css"), mobile)
                self.assertTrue(call("/api/health")["ok"])
                for name in portable.ASSETS:
                    if name.endswith((".css", ".js", ".json")):
                        self.assertTrue(call("/static/" + name))
                self.assertIn("psutil", call("/api/processes", expected=400)["error"])
                arg = call("/api/capture", {"op": "launch"})["argument"]
                jar = Path(arg.removeprefix('"-javaagent:').removesuffix('=studio"'))
                self.assertTrue(jar.is_relative_to(self.base))
                self.assertTrue(jar.is_file())
                call("/api/demo", {})
                plan = call("/api/plan", {})
                self.assertEqual(plan["block_count"], 1648)
                edited = call("/api/studio", dict(op="replace", id=plan["plan_id"], mask="red_concrete",
                                                    block="cyan_concrete", a=[-10, 64, -9], b=[10, 85, 9]))
                self.assertEqual(edited["undo"], 1)
                self.assertIn(b"minecraft:cyan_concrete", call("/api/export"))
                call("/api/schematic/upload?name=sample.litematic", schematic())
                plan = call("/api/plan", {})
                backup = self.base / "sample"
                world = call("/api/site/upload", fixture(backup))
                preview = call("/api/site", dict(op="preview", mode="world", world=world["id"],
                               plan=plan["plan_id"], version="26.4.1", dim="overworld",
                               turn=90, center=[-3, 64, 5]))
                self.assertEqual(preview["impact"]["written"], 1)
                self.assertEqual(call("/api/site", dict(op="status"))["state"], "idle")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        raise
        if os.name == "posix":
            self.assertEqual(proc.returncode, 0)
            self.assertFalse(jar.exists())
        self.assertEqual(list(cwd.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
