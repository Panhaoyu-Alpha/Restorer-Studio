"""Offline login reuse through Site, the CLI pipes and a loopback player server."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from restorer import via, via_helper
from restorer.deploy import Site
from restorer.service import AppState
from tests.test_player import player_server, single
from tests.test_via import PROMPT


# The child keeps no state across invocations. Only a real saves.json restored
# by the driver can make a fresh CLI accept "account select" without "add".
CLI = r"""
import json, select, socket, sys
from pathlib import Path

port, backend, mode, log, prompt = sys.argv[1:]
save = Path("saves.json")
info = "[Console-Handler/INFO] "

def command():
    line = input()
    with open(log, "a", encoding="ascii") as out:
        print(line, file=out)
    return line

with socket.socket() as listener:
    listener.bind(("127.0.0.1", int(port)))
    listener.listen(2)
    print("Binding proxy server to 127.0.0.1:" + port)
    if not save.exists():
        assert command() == "account add microsoft"
        print(prompt, end="")
        if mode == "pause":
            while True:
                command()
        role = "Other" if mode == "switch" else "Builder"
        record = dict(accountType="net.raphimc.viaproxy.saves.impl.accounts.MicrosoftAccount",
                      minecraftProfile=dict(name=role), accessToken="PRIVATE_FIXTURE_0")
        content = [record, record] if mode == "duplicate" else [record]
        save.write_text(json.dumps(dict(accountsV4=content)), encoding="utf8")
        print(info + "Added account 0: " + role + " (Microsoft).")
    else:
        record = json.loads(save.read_bytes())["accountsV4"][0]
        assert record["accessToken"].startswith("PRIVATE_FIXTURE_")
        record["accessToken"] = "PRIVATE_FIXTURE_1"
        save.write_text(json.dumps(dict(accountsV4=[record])), encoding="utf8")
    assert command() == "account select 0"
    if mode == "rejected":
        print(info + "No accounts to select.")
        input()
    if mode == "malformed":
        print("Failed to load an account: PRIVATE_FIXTURE_ERROR")
        input()
    if mode == "lost":
        save.unlink()
    name = "Other" if mode == "wrong" else record["minecraftProfile"]["name"]
    print(info + "Selected account 0: " + name + " (Microsoft).")
    listener.accept()[0].close()  # readiness check, also used for probes
    frontend = listener.accept()[0]
    if mode == "refresh":
        record["accessToken"] = "PRIVATE_FIXTURE_2"
        save.write_text(json.dumps(dict(accountsV4=[record])), encoding="utf8")
    host, game = backend.split(":")
    assert host == "127.0.0.1"
    with frontend, socket.create_connection((host, int(game)), timeout=5) as server:
        # The local handshake is short enough for a one-byte length. Rewrite
        # just its destination port, as a proxy connecting to this backend does.
        size = frontend.recv(1)[0]
        assert 3 < size < 128
        handshake = bytearray()
        while len(handshake) < size:
            chunk = frontend.recv(size - len(handshake))
            assert chunk
            handshake.extend(chunk)
        assert handshake[-3:-1] == int(port).to_bytes(2, "big")
        handshake[-3:-1] = int(game).to_bytes(2, "big")
        server.sendall(bytes([size]) + handshake)
        while True:
            for src in select.select([frontend, server], [], [])[0]:
                data = src.recv(65536)
                if not data:
                    sys.exit()
                (server if src is frontend else frontend).sendall(data)
"""


class ReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=tmp, USERPROFILE=tmp))
        self.login_path = Path(tmp) / "via.login"
        self.log = Path(tmp) / "commands.log"
        self.restart()
        self.runs = []
        self.mode = "normal"
        self.spawn = subprocess.Popen
        self.enterContext(patch("restorer.runtime.bundled", return_value=sys.executable))
        self.enterContext(patch.object(via_helper, "jar", return_value=Path("fixture.jar")))
        self.enterContext(patch.object(via_helper.subprocess, "Popen", self.launch))
        self.enterContext(patch.object(via_helper, "mobile_root", None))
        self.enterContext(patch.multiple(via_helper, START_SECONDS=4, REQUEST_SECONDS=4,
                                         PROMPT_SECONDS=4, HANDOFF_SECONDS=2))
        self.addCleanup(self.shutdown)

    def restart(self):
        if hasattr(self, "site"):
            self.site.tmp.cleanup()
        app = AppState()
        app.load_bytes(single(), "test.litematic")
        app.make_plan({})
        self.site = Site(app, login_path=self.login_path)

    def launch(self, args, **kwargs):
        work = Path(kwargs["cwd"])
        save = work / "saves.json"
        backend = args[args.index("--backend-address") + 1]
        port = args[args.index("--bind-address") + 1].split(":")[-1]
        self.assertEqual(kwargs["env"]["VP_RUN_DIR"], str(work))
        self.assertEqual(backend.split(":")[0], "127.0.0.1")
        if save.exists() and os.name == "posix":
            self.assertEqual(save.stat().st_mode & 0o077, 0)
        restored = save.read_bytes() if save.exists() else None
        proc = self.spawn([sys.executable, "-u", "-c", CLI, port, backend,
                           self.mode, str(self.log), PROMPT], **kwargs)
        self.runs.append((proc, work, restored))
        return proc

    def shutdown(self):
        self.site.stop.set()
        if self.site.worker:
            self.site.worker.join(6)
        self.site.tmp.cleanup()
        for proc, work, _ in self.runs:
            self.assertIsNotNone(proc.poll())
            self.assertFalse(work.exists())
        self.assertEqual(len(self.runs), len({work for _, work, _ in self.runs}))

    def status(self):
        result = self.site.request(dict(op="status"))
        text = json.dumps(result)
        for private in ("accountsV4", "accessToken", "PRIVATE_FIXTURE", "saves.json",
                        "restorer-via-"):
            self.assertNotIn(private, text)
        if result["via_session"]:
            self.assertEqual(set(result["via_session"]), {"name", "persistent"})
        if result["state"] != "running" or result.get("reused"):
            self.assertNotIn("EXAMPLE1", text)
            self.assertNotIn("device", result)
        return result

    def finish(self, expected="done"):
        end = time.monotonic() + 10
        while self.site.worker.is_alive() and time.monotonic() < end:
            self.status()
            self.site.worker.join(0.05)
        self.assertFalse(self.site.worker.is_alive())
        result = self.status()
        self.assertEqual(result["state"], expected, result)
        self.assertFalse(self.runs[-1][1].exists())
        return result

    def verify(self, persistent=True):
        self.mode = "normal"
        self.site.request(dict(op="test_via", name="Builder", version="26.4.1"))
        end = self.finish()
        self.assertEqual(end["phase"], "via_verified")
        self.assertEqual(end["via_session"], dict(name="Builder", persistent=persistent))
        self.assertEqual(self.login_path.is_file(), persistent)
        if persistent and os.name == "posix":
            self.assertEqual(self.login_path.stat().st_mode & 0o077, 0)
        self.assertIsNone(self.site.account.profile)
        self.assertIsNone(self.runs[-1][2])

    def preview(self, port=25565, name="Builder", rules=True):
        review = self.site.request(dict(
            op="preview", mode="player", identity="via", name=name, host="127.0.0.1",
            game=port, plan=self.site.app.plan_id, version="26.4.1", dim="overworld",
            method="commands", center=[0, 64, 0], turn=0, accept_rules=rules,
        ))
        return dict(op="start", key=review["key"], confirm=True)

    def commands(self):
        return self.log.read_text(encoding="ascii").splitlines()

    def test_first_build_persists_without_probe_and_refreshes(self):
        self.mode = "refresh"
        with player_server(rules=True) as (port, events):
            start = self.preview(port, name="bUiLdEr")
            self.assertFalse(self.login_path.exists())
            self.site.request(start)
            done = self.finish()
            self.assertFalse(done.get("reused"))
            self.assertFalse(done.get("probe"))
            self.assertEqual(done["via_session"], dict(name="Builder", persistent=True))
            self.assertEqual(events.count("setblock 0 64 0 minecraft:stone replace"), 1)
            with self.assertRaises(ValueError):
                self.site.request(start)
        self.restart()
        self.mode = "normal"
        with player_server() as (port, events):
            self.site.request(self.preview(port))
            self.assertTrue(self.finish()["reused"])
            self.assertEqual(events[0], "Builder")
        self.assertIn(b"PRIVATE_FIXTURE_2", self.runs[1][2])
        self.assertEqual(self.commands(), ["account add microsoft"] + ["account select 0"] * 2)

    def test_first_login_saved_before_connect_even_if_connect_fails(self):
        second = Site(AppState(), login_path=self.login_path)
        self.addCleanup(second.tmp.cleanup)
        checked = []

        def fail_connect(target, *args):
            checked.append((self.status()["phase"], second.request({"op": "status"})["via_session"]))
            self.assertNotIn("PRIVATE_FIXTURE", str(target))
            raise ValueError("测试连接中断")

        with patch.object(via.player, "run", side_effect=fail_connect) as play:
            self.site.request(self.preview())
            result = self.finish("error")
            play.assert_called_once()
        self.assertIn("测试连接中断", result["message"])
        self.assertEqual(checked, [("via_connect", dict(name="Builder", persistent=True))])
        self.restart()
        self.assertEqual(self.status()["via_session"], checked[0][1])

    def test_server_permission_denial_keeps_first_login(self):
        with player_server(fail="permission") as (port, events):
            start = self.preview(port)
            self.site.request(start)
            result = self.finish("error")
            self.assertTrue(result["via_session"]["persistent"])
            self.assertEqual(events, ["Builder", "execute if loaded 0 64 0"])
            with self.assertRaises(ValueError):
                self.site.request(start)
        self.restart()
        with player_server() as (port, events):
            self.site.request(self.preview(port))
            self.assertTrue(self.finish()["reused"])
            self.assertEqual(events.count("setblock 0 64 0 minecraft:stone replace"), 1)
        self.assertEqual(self.commands().count("account add microsoft"), 1)

    def test_direct_login_can_switch_roles_only_after_verification(self):
        self.verify()
        original = self.login_path.read_bytes()
        self.site.request(self.preview(name="Other"))
        self.assertEqual(self.finish("error")["error_code"], "via_identity")
        self.assertEqual(self.login_path.read_bytes(), original)
        self.mode = "switch"
        with player_server() as (port, events):
            self.site.request(self.preview(port, name="other"))
            done = self.finish()
            self.assertFalse(done.get("reused"))
            self.assertEqual(done["via_session"], dict(name="Other", persistent=True))
            self.assertEqual(events[0], "Other")
        self.restart()
        self.assertIsNone(self.site.via_login.copy_for("Builder"))
        self.assertIsNotNone(self.site.via_login.copy_for("Other"))

    def test_other_window_login_cannot_be_overwritten_during_first_grant(self):
        entered, proceed = threading.Event(), threading.Event()
        original = via_helper.capture_profile
        second = Site(AppState(), login_path=self.login_path)
        self.addCleanup(second.tmp.cleanup)

        def wait_for_other_window(path, name, profile):
            original(path, name, profile)
            entered.set()
            proceed.wait(4)

        with patch.object(via_helper, "capture_profile", wait_for_other_window), \
             patch.object(via.player, "run") as play:
            self.site.request(self.preview())
            try:
                self.assertTrue(entered.wait(4))
                newer = (self.runs[0][1] / "saves.json").read_bytes().replace(
                    b"PRIVATE_FIXTURE_0", b"PRIVATE_FIXTURE_NEW")
                second.via_login.remember("Builder", newer)
            finally:
                proceed.set()
            result = self.finish("error")
            self.assertEqual(result["error_code"], "via_changed")
            play.assert_not_called()
        self.restart()
        self.assertIn(b"PRIVATE_FIXTURE_NEW", self.site.via_login.copy_for("Builder"))

    def test_cancel_before_first_build_verification_preserves_prior_login(self):
        self.verify()
        original = self.login_path.read_bytes()
        self.mode = "pause"
        start = self.preview(name="Other")
        self.site.request(start)
        deadline = time.monotonic() + 4
        while not self.status().get("device") and time.monotonic() < deadline:
            time.sleep(.03)
        self.assertEqual(self.status()["device"], "EXAMPLE1")
        self.site.request(dict(op="cancel", job=start["key"]))
        self.assertEqual(self.finish("cancelled")["via_session"]["name"], "Builder")
        self.assertEqual(self.login_path.read_bytes(), original)

    def test_same_role_one_grant_multiple_builds_and_rules(self):
        self.verify()
        self.restart()
        self.assertEqual(self.status()["via_session"]["name"], "Builder")
        with player_server(rules=True) as (port, events):
            start = self.preview(port, name="bUiLdEr")
            self.assertFalse(events)
            self.site.request(start)
            completed = self.finish()
            self.assertTrue(completed["reused"])
            self.assertIn("已自动确认服务器规则", completed["message"])
            self.assertEqual(events, ["Builder", "execute if loaded 0 64 0",
                                      "setblock 0 64 0 minecraft:stone replace"])
        self.restart()
        with player_server(rules=True, fail="decline") as (port, events):
            self.site.request(self.preview(port, rules=False))
            declined = self.finish("error")
            self.assertTrue(declined["reused"])
            self.assertIn("自动确认已关闭", declined["message"])
            self.assertEqual(events, ["Builder"])
        self.assertIn(b"PRIVATE_FIXTURE_0", self.runs[1][2])
        self.assertIn(b"PRIVATE_FIXTURE_1", self.runs[2][2])
        self.assertEqual(self.commands(), ["account add microsoft"] + ["account select 0"] * 3)

    def test_other_role_does_not_receive_cache(self):
        self.verify()
        with patch.object(via.player, "run") as play:
            self.site.request(self.preview(name="Other"))
            result = self.finish("error")
            self.assertEqual(result["error_code"], "via_identity")
            self.assertIsNone(self.runs[-1][2])
            self.assertEqual(self.commands().count("account add microsoft"), 2)
            play.assert_not_called()

    def test_restore_refused_never_reauthenticates_or_replays(self):
        for mode, error in (("rejected", "via_restore"), ("malformed", "via_restore"),
                            ("wrong", "via_identity")):
            with self.subTest(mode=mode), patch.object(via.player, "run") as play:
                self.verify()
                self.mode = mode
                before = self.commands()
                start = self.preview()
                self.site.request(start)
                result = self.finish("error")
                self.assertEqual(result["error_code"], error)
                self.assertIsNone(result["via_session"])
                self.assertIn("未发送建造操作", result["message"])
                with self.assertRaises(ValueError):
                    self.site.request(start)
                self.assertEqual(self.commands(), before + ["account select 0"])
                play.assert_not_called()
                self.restart()
                self.assertIsNone(self.status()["via_session"])

    def test_storage_error_during_rejection_still_ends_job(self):
        self.verify()
        self.mode = "rejected"
        failed = ValueError("PRIVATE_FIXTURE_REMOVE")
        with patch.object(self.site.via_login, "clear", side_effect=failed) as clear:
            self.site.request(self.preview())
            result = self.finish("error")
            self.assertEqual(result["error_code"], "via_restore")
            clear.assert_called_once()
        self.assertEqual(self.commands(), ["account add microsoft"] + ["account select 0"] * 2)

    def test_newer_login_from_second_window_survives_old_build_refresh(self):
        self.verify()
        second = Site(AppState(), login_path=self.login_path)
        self.addCleanup(second.tmp.cleanup)

        def replace_login(*args):
            profile = second.via_login.copy_for("Builder")
            newer = profile.replace(b"PRIVATE_FIXTURE_0", b"PRIVATE_FIXTURE_NEW")
            second.via_login.remember("Builder", newer)
            return "ok"

        with patch.object(via.player, "run", side_effect=replace_login):
            self.site.request(self.preview())
            self.finish()
        self.restart()
        self.assertIn(b"PRIVATE_FIXTURE_NEW", self.site.via_login.copy_for("Builder"))

    def test_cancel_retest_does_not_restore_old_login(self):
        self.verify()
        self.mode = "pause"
        job = self.site.request(dict(op="test_via", name="Builder", version="26.4.1"))
        self.assertIsNone(self.status()["via_session"])
        deadline = time.monotonic() + 4
        while not self.status().get("device") and time.monotonic() < deadline:
            time.sleep(0.03)
        self.assertEqual(self.status().get("device"), "EXAMPLE1")
        self.site.request(dict(op="cancel", job=job["job"]))
        self.assertIsNone(self.finish("cancelled")["via_session"])
        self.restart()
        self.assertIsNone(self.status()["via_session"])

    def test_logout_discards_profile_and_preview(self):
        self.verify()
        start = self.preview()
        self.site.request(dict(op="logout_via"))
        self.assertIsNone(self.status()["via_session"])
        self.assertFalse(self.login_path.exists())
        with self.assertRaises(ValueError):
            self.site.request(start)
        self.assertEqual(len(self.runs), 1)
        self.restart()
        self.assertIsNone(self.status()["via_session"])

    def test_no_local_expiry_after_long_idle(self):
        self.verify()
        later = 365 * 86400
        with patch.object(time, "monotonic", return_value=time.monotonic() + later), \
             patch.object(time, "time", return_value=time.time() + later):
            self.assertEqual(self.status()["via_session"]["name"], "Builder")
            self.restart()
            self.assertEqual(self.status()["via_session"]["name"], "Builder")

    def test_damage_to_local_login_does_not_block_startup(self):
        self.verify()
        damaged = b"PRIVATE_FIXTURE_BROKEN"
        for action in ("retry", "logout"):
            with self.subTest(action=action):
                self.login_path.write_bytes(damaged)
                self.restart()
                result = self.status()
                self.assertIsNone(result["via_session"])
                self.assertTrue(result["via_unavailable"])
                self.assertEqual(result["state"], "idle")
                self.assertEqual(self.login_path.read_bytes(), damaged)
                if action == "retry":
                    self.verify()
                    self.assertNotEqual(self.login_path.read_bytes(), damaged)
                else:
                    self.site.request(dict(op="logout_via"))
                    self.assertFalse(self.login_path.exists())
                self.assertFalse(self.status()["via_unavailable"])

    def test_store_failure_limits_reuse_to_current_process(self):
        with patch("restorer.via_store._protect", side_effect=OSError("PRIVATE_FIXTURE_ERROR")):
            self.verify(persistent=False)
            with player_server() as (port, events):
                self.site.request(self.preview(port))
                self.assertTrue(self.finish()["reused"])
                self.assertEqual(events[0], "Builder")
        self.assertFalse(self.login_path.exists())
        self.assertEqual(self.commands().count("account add microsoft"), 1)
        self.restart()
        self.assertIsNone(self.status()["via_session"])

    def test_game_disconnect_cannot_delete_login_or_replay(self):
        self.verify()
        for detail in ("Failed to authenticate with Mojang servers", "Failed to fill player data"):
            start = self.preview()
            failure = ValueError(detail + " PRIVATE_FIXTURE_DETAIL")
            with self.subTest(detail=detail), patch.object(via.player, "run", side_effect=failure) as play:
                self.site.request(start)
                result = self.finish("error")
                self.assertEqual(result["via_session"]["name"], "Builder")
                self.assertIn(b"PRIVATE_FIXTURE_1", self.site.via_login.copy_for("Builder"))
                with self.assertRaises(ValueError):
                    self.site.request(start)
                play.assert_called_once()
                self.restart()
                self.assertEqual(self.status()["via_session"]["name"], "Builder")
        self.assertEqual(self.commands(), ["account add microsoft"] + ["account select 0"] * 3)

    def test_duplicate_accounts_never_cached(self):
        self.mode = "duplicate"
        self.site.request(dict(op="test_via", name="Builder", version="26.4.1"))
        result = self.finish("error")
        self.assertEqual(result["error_code"], "via_save")
        self.assertIsNone(result["via_session"])

    def test_lost_refresh_file_cannot_reverse_completed_build(self):
        self.verify()
        original = self.login_path.read_bytes()
        self.mode = "lost"
        with player_server() as (port, events):
            start = self.preview(port)
            self.site.request(start)
            result = self.finish()
            self.assertEqual(result["via_session"]["name"], "Builder")
            self.assertEqual(self.login_path.read_bytes(), original)
            self.assertEqual(events.count("setblock 0 64 0 minecraft:stone replace"), 1)
            with self.assertRaises(ValueError):
                self.site.request(start)
        self.assertEqual(self.commands().count("account add microsoft"), 1)
