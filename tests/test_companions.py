"""Pairing and role checks. No applications downloaded and no real accounts."""

import ast, contextlib, io, re, socket, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from restorer import via_helper
from restorer.deploy import Site
from restorer.service import AppState
from tests.test_player import single, player_server


class CompanionTest(unittest.TestCase):
    def setUp(self):
        app = AppState()
        app.load_bytes(single(), "one.litematic")
        app.make_plan({})
        self.site = Site(app, mobile=True)
        self.site.helper = Path(via_helper.__file__)
        self.addCleanup(self.site.tmp.cleanup)
        self.params = dict(
            op="preview",
            plan=app.plan_id,
            mode="player",
            version="26.4.1",
            dim="overworld",
            host="localhost",
            game=25565,
            name="Builder",
            identity="via",
            center=[0, 64, 0],
            method="commands",
            turn=0,
            link="manual",
        )

    def wait(self, fn):
        for _ in range(200):
            data = self.site.request(dict(op="status"))
            if fn(data):
                return data
            time.sleep(0.02)
        self.fail(data["message"])

    def begin(self):
        reviewed = self.site.request(self.params)
        self.assertEqual(self.site.status["state"], "idle")
        start = dict(op="start", key=reviewed["key"])
        with self.assertRaises(ValueError):
            self.site.request(start)
        self.site.request(dict(start, confirm=True))
        return self.wait(lambda d: d.get("script"))["script"]

    def test_mobile(self):
        script = self.begin()
        compile(script, "RestorerVia.py", "exec")
        args = ast.literal_eval(script.rsplit("phone(*", 1)[1].strip()[:-1])
        self.assertEqual(args[3:], ("localhost", 25565, "26.4.1", "Builder"))
        with player_server("26.4.1") as (port, events):

            @contextlib.contextmanager
            def fixture(host, game, version, name, report):
                report("waiting", "EXAMPLE1")
                self.wait(lambda d: d.get("device") == "EXAMPLE1")
                yield port, name

            with patch.object(via_helper, "session", fixture):
                via_helper.phone(*args)
                status = self.wait(lambda d: d["state"] != "running")
            self.assertEqual(status["state"], "done", status)
            self.assertNotIn("device", status)
            self.assertNotIn("script", status)
            self.assertEqual(events[-1], "setblock 0 64 0 minecraft:stone replace")

    def test_mobile_handoff_error_keeps_category(self):
        args = ast.literal_eval(self.begin().rsplit("phone(*", 1)[1].strip()[:-1])

        @contextlib.contextmanager
        def fixture(host, game, version, name, report):
            report("waiting", "EXAMPLE1")
            report("handoff", phase="via_profile")
            handoff = self.wait(lambda status: status.get("phase") == "via_profile")
            self.assertNotIn("device", handoff)
            raise via_helper.LoginError("profile")
            yield

        with patch.object(via_helper, "session", fixture), self.assertRaises(SystemExit):
            via_helper.phone(*args)
        end = self.wait(lambda status: status["state"] != "running")
        self.assertEqual(end["error_code"], "via_profile")
        self.assertNotIn("script", end)
        self.assertNotIn("EXAMPLE1", str(end))

    def test_mcc_target_guard(self):
        self.params.update(identity="mcc")
        with self.assertRaisesRegex(ValueError, "26.2"):
            self.site.request(self.params)
        self.params.update(version="26.2", method="hand")
        with self.assertRaises(ValueError):
            self.site.request(self.params)
        self.params.update(method="commands")
        script = self.begin()
        port = int(re.search('client.Connect\\("127.0.0.1", (\\d+)', script)[1])
        key = re.search('output.WriteLine\\("([0-9a-f]{64})', script)[1]
        with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
            conn.sendall(f"{key}\tlocalhost\t25565\tWrongUser\t776\n".encode())
            self.assertFalse(conn.recv(128))
        status = self.wait(lambda d: d["state"] != "running")
        self.assertEqual(status["state"], "error")
        self.assertIn("不符", status["message"])
        self.assertNotIn("script", status)

    def test_cancel(self):
        self.begin()
        self.site.request(dict(op="cancel", job=self.site.status["job"]))
        status = self.wait(lambda d: d["state"] == "cancelled")
        self.assertNotIn("script", status)

    def test_cli(self):
        proc = SimpleNamespace(
            stdin=io.BytesIO(),
            stdout=io.BytesIO(
                b"Binding proxy server to 127.0.0.1:12345\n[Console-Handler/INFO] please enter the code: EXAMPLE1.\n"
                b"[Console-Handler/INFO] Selected account 0: Builder (Microsoft).\n"
            ),
        )
        events = {}
        via_helper.watch(proc, events)
        self.assertEqual(events, dict(name="Builder", code="EXAMPLE1", started=True))
        self.assertEqual(
            proc.stdin.getvalue(), b"account add microsoft\n"
        )
