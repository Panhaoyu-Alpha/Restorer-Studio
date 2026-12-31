"""Offline ViaProxy regressions: synthetic CLI, real pipe and localhost only."""

import contextlib
import hashlib
import io
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from restorer import via_helper as via
from restorer.deploy import Site
from restorer.service import AppState
from tests.test_player import single


INFO = "[Console-Handler/INFO] "
PROMPT = (
    INFO + "Please open your browser and visit https://www.microsoft.com/link?otc=EXAMPLE1 "
    "and login with your Microsoft account.\n"
    + INFO + "If the code is not inserted automatically, please enter the code: EXAMPLE1.\n"
)


def observe(transcript):
    proc = SimpleNamespace(stdout=io.BytesIO((PROMPT + transcript).encode()), stdin=io.BytesIO())
    events = {}
    via.watch(proc, events)
    return events


class Clock:
    def __init__(self):
        self.now = 0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class DriverTests(unittest.TestCase):
    def test_safe_error_categories(self):
        cases = {
            "expired_token": "expired",
            "authorization_declined": "declined",
            "bad_verification_code": "invalid",
            "The authentication process timed out.": "timeout",
            "net.raphimc.minecraftauth.XblRequestException XSTS": "xbox",
            "Failed to get Minecraft profile": "profile",
            "javax.net.ssl.SSLHandshakeException": "network",
        }
        for line, kind in cases.items():
            with self.subTest(kind=kind):
                events = observe(
                    INFO + "An error occurred while trying to authenticate.\n"
                    + "[Console-Handler/ERROR] " + line + " access_token=SECRET\n"
                    + INFO + "No accounts to select.\n"
                )
                self.assertTrue(events["failed"])
                self.assertEqual(events["kind"], kind)
                self.assertNotIn("SECRET", repr(events))
                self.assertNotIn("SECRET", str(via.LoginError(kind)))

    def test_pending_and_empty_are_not_expiry(self):
        events = observe(
            INFO + "authorization_pending\n" + INFO + "slow_down\n"
            + INFO + "No accounts to select.\n"
            + "[worker/INFO] Selected account 0: Wrong (Microsoft).\n"
            + INFO + "Selected account 0: Wrong (Offline).\n"
        )
        self.assertNotIn("name", events)
        self.assertNotIn("failed", events)
        self.assertEqual(events["empty"], 1)

    def test_insecure_verification_page_is_rejected(self):
        proc = SimpleNamespace(stdout=io.BytesIO(PROMPT.replace("https://", "http://").encode()))
        events = {}
        via.watch(proc, events)
        self.assertEqual(events["kind"], "route")
        self.assertNotIn("code", events)

    def test_service_progress_and_player_names_are_not_errors(self):
        events = observe(
            INFO + "Obtained Xbox Live XSTS credentials.\n"
            + INFO + "Fetching Minecraft profile.\n"
            + INFO + "Added account expired_token (Microsoft).\n"
            + INFO + "Selected account 0: expired_token (Microsoft).\n"
        )
        self.assertNotIn("failed", events)
        self.assertEqual(events["name"], "expired_token")

    def drive(self, events, tick):
        clock = Clock()
        proc = SimpleNamespace(stdin=io.BytesIO(), poll=lambda: None)
        updates = []

        def report(msg, code="", route="link", phase=None):
            updates.append((clock.now, code, phase))
            tick(clock.now, proc.stdin.getvalue(), events)

        with patch.object(via, "time", clock):
            name = via.wait_for_account(proc, events, report)
        return name, proc.stdin.getvalue().splitlines(), updates

    def test_delayed_confirmation_after_prompt_window(self):
        events = dict(started=True, code="EXAMPLE1")

        def tick(now, commands, state):
            if now > via.PROMPT_SECONDS + 7:
                state.update(available=True)
            if b"account select" in commands:
                self.assertTrue(state.get("available"))
                state.update(name="Builder")

        name, commands, updates = self.drive(events, tick)
        self.assertEqual(name, "Builder")
        self.assertEqual(commands, [b"account list", b"account select 0"])
        self.assertEqual(updates[0][1], "EXAMPLE1")
        self.assertTrue(all(not code and phase == "via_profile"
                            for t, code, phase in updates if t >= via.PROMPT_SECONDS))

    def test_empty_list_can_recover_without_second_login(self):
        def tick(now, commands, state):
            if commands == b"account list\n":
                state["empty"] = 1
            if commands == b"account list\naccount list\n":
                state.update(available=True)
            if commands.endswith(b"account select 0\n"):
                if state["empty"] == 1:
                    state["empty"] = 2
                elif commands.count(b"account select 0\n") == 2:
                    state["name"] = "Builder"

        name, commands, _ = self.drive(dict(started=True, code="EXAMPLE1"), tick)
        self.assertEqual(name, "Builder")
        self.assertEqual(commands, [b"account list"] * 2 + [b"account select 0"] * 2)

    def test_no_silent_grant_or_fake_expiry(self):
        for events, kind in [
            ({}, "start"),
            (dict(started=True), "request"),
            (dict(started=True, code="EXAMPLE1"), "handoff"),
            (dict(started=True, code="EXAMPLE1", available=True), "handoff"),
        ]:
            with self.subTest(kind=kind), self.assertRaises(via.LoginError) as error:
                self.drive(events, lambda *_: None)
            self.assertEqual(error.exception.kind, kind)
            self.assertNotIn("已过期", str(error.exception))

    def test_real_pipe_one_approved_role(self):
        # A process with the same stdin/stdout boundary as a blocking CLI.
        # It actually binds to the chosen loopback port; no external traffic.
        child = """
import socket, sys
with socket.socket() as listener:
    port = int(sys.argv[1])
    listener.bind(("127.0.0.1", port))
    listener.listen(2)
    print("Binding proxy server to 127.0.0.1:" + str(port))
    assert input() == "account add microsoft"
    print(sys.argv[2], end="")
    print("[Console-Handler/INFO] Added account 0: Builder (Microsoft).")
    command = input()
    if command == "account list":
        print("[Console-Handler/INFO] 0: Builder (Microsoft)")
        command = input()
    assert command == "account select 0"
    print("[Console-Handler/INFO] Selected account 0: Builder (Microsoft).")
    listener.accept()[0].close()
    input()
"""
        spawn = subprocess.Popen
        procs = []

        def launch(args, **kwargs):
            port = args[args.index("--bind-address") + 1].split(":")[-1]
            proc = spawn([sys.executable, "-u", "-c", child, port, PROMPT], **kwargs)
            procs.append((proc, Path(kwargs["cwd"])))
            return proc

        with patch.object(via, "jar", return_value=Path("fixture.jar")), \
             patch.object(via.shutil, "which", return_value=sys.executable), \
             patch.object(via.subprocess, "Popen", launch), \
             patch.object(via, "START_SECONDS", 4), patch.object(via, "REQUEST_SECONDS", 4), \
             patch.object(via, "PROMPT_SECONDS", 3), patch.object(via, "HANDOFF_SECONDS", 2):
            with via.session("localhost", 25565, "26.4.1", "builder", lambda *a, **k: None) as (_, name):
                self.assertEqual(name, "Builder")
            with self.assertRaises(via.LoginError) as mismatch:
                with via.session("localhost", 25565, "26.4.1", "Other", lambda *a, **k: None):
                    self.fail("Wrong role should never be allowed to connect")
            self.assertEqual(mismatch.exception.kind, "identity")
        for proc, directory in procs:
            self.assertIsNotNone(proc.poll())
            self.assertFalse(directory.exists())

    def test_repair_cache_only_after_matching_digest(self):
        def download(data):
            reply = io.BytesIO(data)
            reply.url = via.URL
            return reply

        good = b"synthetic jar"
        with tempfile.TemporaryDirectory() as tmp, patch.object(via, "mobile_root", Path(tmp)), \
             patch.object(via, "SHA", hashlib.sha256(good).hexdigest()), \
             patch.object(via.urllib.request, "urlopen", side_effect=[download(b"bad"), download(good)]) as get:
            path = Path(tmp) / ".restorer" / "via" / "ViaProxy-3.5.1.jar"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"old")
            with self.assertRaises(via.LoginError):
                via.jar(lambda msg: None)
            self.assertEqual(path.read_bytes(), b"old")
            self.assertEqual(via.jar(lambda msg: None).read_bytes(), good)
            self.assertEqual(via.jar(lambda msg: None), path)
            self.assertEqual(get.call_count, 2)


class JobTests(unittest.TestCase):
    def setUp(self):
        app = AppState()
        app.load_bytes(single(), "unit.litematic")
        app.make_plan({})
        self.site = Site(app)
        self.addCleanup(self.site.tmp.cleanup)
        preview = self.site.request(dict(
            op="preview", mode="player", identity="via", name="Builder", host="localhost",
            game=25565, plan=app.plan_id, version="26.4.1", dim="overworld", method="commands",
            center=[0, 64, 0], turn=0
        ))
        self.key = preview["key"]
        self.start = dict(op="start", key=self.key, confirm=True)

    def status(self):
        return self.site.request({"op": "status"})

    def finish(self):
        self.site.worker.join(3)
        self.assertFalse(self.site.worker.is_alive())
        return self.status()

    def test_post_browser_failure_never_replays_confirmed_plan(self):
        @contextlib.contextmanager
        def fixture(*args):
            report = args[4]
            report("waiting", "EXAMPLE1")
            report("verifying", phase="via_profile")
            raise via.LoginError("xbox")
            yield

        with patch.object(via, "session", fixture), patch("restorer.via.player.run") as play:
            self.site.request(self.start)
            end = self.finish()
        self.assertEqual((end["state"], end["phase"], end["error_code"]), ("error", "via_error", "via_xbox"))
        self.assertTrue(end["retryable"])
        self.assertIn("未发送建造操作", end["message"])
        self.assertNotIn("已过期", end["message"])
        self.assertNotIn("EXAMPLE1", str(end))
        play.assert_not_called()
        with self.assertRaises(ValueError):
            self.site.request(self.start)

    def test_prompt_clock_cannot_renew_during_handoff(self):
        visible = threading.Event()
        release = threading.Event()

        @contextlib.contextmanager
        def fixture(*args):
            report = args[4]
            report("waiting", "EXAMPLE1")
            visible.set()
            release.wait(3)
            report("verifying", phase="via_profile")
            yield 12345, "Builder"

        with patch.object(via, "session", fixture), patch("restorer.via.player.run") as play:
            self.site.request(self.start)
            try:
                self.assertTrue(visible.wait(2))
                first = self.status()
                self.assertEqual(first["phase"], "via_code")
                self.assertTrue(0 < first["remaining"] <= 300)
                with self.site.lock:
                    self.site.issued -= via.PROMPT_SECONDS + 1
                handoff = self.status()
                self.assertEqual(handoff["phase"], "via_profile")
                self.assertNotIn("device", handoff)
                self.assertNotIn("renewable", handoff)
                with self.assertRaises(ValueError):
                    self.site.request(dict(op="renew", job=self.key, device="EXAMPLE1"))
                self.site.request(dict(op="cancel", job=self.key))
            finally:
                release.set()
            end = self.finish()
        play.assert_not_called()
        self.assertEqual(end["state"], "cancelled")
        self.assertNotIn("device", end)

    def test_renew_takes_precedence_over_old_process_failure(self):
        waiting = threading.Event()
        release = threading.Event()
        calls = []

        @contextlib.contextmanager
        def fixture(*args):
            calls.append(args[3])
            if len(calls) == 1:
                args[4]("waiting", "EXAMPLE1")
                waiting.set()
                release.wait(3)
                raise via.LoginError("expired")
            yield 12345, "Builder"

        with patch.object(via, "session", fixture), patch("restorer.via.player.run", return_value="ok") as run:
            self.site.request(self.start)
            try:
                self.assertTrue(waiting.wait(2))
                status = self.site.request(dict(op="renew", job=self.key, device="EXAMPLE1"))
                self.assertNotIn("device", status)
            finally:
                release.set()
            end = self.finish()
        self.assertEqual(end["state"], "done")
        self.assertEqual(calls, ["Builder", "Builder"])
        run.assert_called_once()

    def test_unexpected_error_does_not_expose_runtime_data(self):
        with patch.object(via, "session", side_effect=ValueError("access_token SECRET")):
            self.site.request(self.start)
            end = self.finish()
        self.assertEqual(end["error_code"], "via_component")
        self.assertNotIn("SECRET", str(end))

    def test_no_auth_retry_after_player_starts(self):
        @contextlib.contextmanager
        def ready(*args):
            yield 12345, "Builder"

        with patch.object(via, "session", ready), patch("restorer.via.player.run", side_effect=ValueError("已断开")):
            self.site.request(self.start)
            end = self.finish()
        self.assertFalse(end.get("retryable"))
        self.assertEqual(end["state"], "error")
        self.assertIn("已发送的操作不会自动撤回", end["message"])


class LoginProbeTests(unittest.TestCase):
    """Login-only diagnostics must be completely independent of building."""

    def setUp(self):
        self.site = Site(AppState())
        self.addCleanup(self.site.tmp.cleanup)
        self.request = dict(op="test_via", name="Builder", version="26.4.1")
        run = patch("restorer.via.player.run", side_effect=AssertionError("player must not start"))
        self.run_player = run.start()
        self.addCleanup(run.stop)
        self.addCleanup(self.run_player.assert_not_called)

    def finish(self):
        self.site.worker.join(3)
        self.assertFalse(self.site.worker.is_alive())
        result = self.site.request(dict(op="status"))
        self.assertTrue(result.get("probe"))
        for field in ("device", "route", "renewable", "remaining", "script"):
            self.assertNotIn(field, result)
        return result

    def test_role_only_reserves_local_sink_and_closes_before_success(self):
        observed = []

        @contextlib.contextmanager
        def login(host, game, version, name, report, profile):
            import socket
            observed.append((host, version, name))
            with socket.socket() as other:
                with self.assertRaises(OSError):
                    other.bind((host, game))
            report("waiting", "EXAMPLE1")
            report("handoff", phase="via_profile")
            try:
                yield 12345, "builder"
            finally:
                observed.append(self.site.request({"op": "status"})["state"])

        with patch.object(via, "session", login):
            start = self.site.request(self.request)
            self.assertEqual((start["state"], start["phase"]), ("running", "via_start"))
            self.assertTrue(start.get("probe"))
            self.assertRegex(start["job"], r"^[a-f0-9]{32}$")
            end = self.finish()
        self.assertEqual(observed, [("127.0.0.1", "26.4.1", "Builder"), "running"])
        self.assertEqual((end["state"], end["phase"]), ("done", "via_verified"))
        self.assertIn("未保留登录凭据", end["message"])
        self.assertNotIn("EXAMPLE1", str(end))
        self.assertIsNone(self.site.account.profile)
        self.assertFalse(self.site.output.exists())
        self.assertFalse(end["download"])

    def test_strict_request_rejects_build_fields_and_unsupported_versions(self):
        with patch.object(via, "session") as login:
            for fields in (dict(name=123), dict(name="a!b"), dict(name="ab"),
                           dict(name="A" * 17), dict(version="26.4.1-rc-4"), dict(version=[]),
                           dict(version="future"), dict(host="localhost"), dict(password="unused"),
                           dict(plan="pending"), dict(job="reuse"), dict(confirm=True)):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    self.site.request(dict(self.request, **fields))
            self.assertEqual(self.site.status["state"], "idle")
            login.assert_not_called()

    def test_probe_cannot_replay_build_preview_or_become_one(self):
        app = self.site.app
        app.load_bytes(single(), "fixture.litematic")
        app.make_plan({})
        preview = self.site.request(dict(
            op="preview", mode="player", identity="via", name="Builder", host="localhost",
            game=25565, plan=app.plan_id, version="26.4.1", dim="overworld", method="commands",
            center=[0, 64, 0], turn=0
        ))
        with patch.object(via, "session", return_value=contextlib.nullcontext((12345, "Other"))):
            job = self.site.request(self.request)["job"]
            end = self.finish()
        self.assertEqual(end["error_code"], "via_identity")
        self.assertNotEqual(job, preview["key"])
        for key in (job, preview["key"]):
            with self.assertRaises(ValueError):
                self.site.request(dict(op="start", key=key, confirm=True))

    def test_preserves_original_world_ticket_on_success_error_and_cancel(self):
        self.site.output.write_bytes(b"world-copy")
        self.site.status = dict(state="done", job="world", download=True)
        first = self.site.request(dict(op="ticket", job="world"))["ticket"]

        @contextlib.contextmanager
        def cancel_on_cleanup(*args):
            yield 12345, "Builder"
            self.site.request(dict(op="cancel", job=self.site.status["job"]))

        for expected, session in (
            ("done", lambda *_: contextlib.nullcontext((12345, "Builder"))),
            ("error", lambda *_: contextlib.nullcontext((12345, "Other"))),
            ("cancelled", cancel_on_cleanup),
        ):
            with self.subTest(expected=expected), patch.object(via, "session", session):
                start = self.site.request(self.request)
                self.assertFalse(start["download"])
                result = self.finish()
                self.assertEqual(result["state"], expected)
                self.assertTrue(result["download"])
                self.assertEqual(result["download_job"], "world")
                with self.assertRaises(ValueError):
                    self.site.request(dict(op="ticket", job=result["job"]))
                with self.assertRaises(ValueError):
                    self.site.download(result["job"])
        for ticket in (first, None):
            if not ticket:
                ticket = self.site.request(dict(op="ticket", job="world"))["ticket"]
            f, length = self.site.redeem(ticket)
            with f:
                self.assertEqual(f.read(), b"world-copy")
                self.assertEqual(length, len(b"world-copy"))

    def test_probe_can_be_renewed_and_cancelled(self):
        calls = []

        @contextlib.contextmanager
        def login(host, game, version, name, report, profile):
            code = "EXAMPLE" + str(len(calls) + 1)
            calls.append(code)
            report("waiting", code)
            status = self.site.request({"op": "status"})
            with self.assertRaises(ValueError):
                self.site.request(self.request)
            if len(calls) == 1:
                self.site.request(dict(op="renew", device=code, job=status["job"]))
            else:
                self.site.request(dict(op="cancel", job=status["job"]))
            report("waiting", code)
            yield 12345, "Builder"

        with patch.object(via, "session", login):
            self.site.request(self.request)
            result = self.finish()
        self.assertEqual(calls, ["EXAMPLE1", "EXAMPLE2"])
        self.assertEqual((result["state"], result["phase"]), ("cancelled", "via_cancelled"))
