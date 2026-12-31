"""Loopback Java Edition fixtures. No public server, token, or live account needed."""

import contextlib, io, json, socketserver, threading, struct, time, unittest, uuid, zlib
from unittest.mock import Mock, patch
from restorer.account import Account, exchange
from restorer.deploy import Site
from restorer.java_remote import exact, number
from restorer.nbt import Compound, payload_bytes
from restorer.packet_ids import TABLE
from restorer.player_wire import vi, array, string, Buffer, Client
from restorer.player import packpos, destination
from restorer.service import AppState
from restorer.schematic import BlockState
from restorer.build_versions import BUNDLED
VERSIONS={k:v[2:] for k,v in BUNDLED.items()}
from restorer.writer import encode


def single():
    return encode(
        {(0, 0, 0): BlockState("minecraft:stone")}, (0, 0, 0), (0, 0, 0), 5141
    )


@contextlib.contextmanager
def player_server(version="26.4.1", hand=False, fail=None, rules=False):
    events = []
    errors = []
    packets = TABLE[version]

    class TestServer(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(5)
            compressed = False

            def send(stage, k, data=b""):
                raw = vi(packets[stage + "C"][k]) + data
                if compressed:
                    raw = vi(len(raw)) + zlib.compress(raw)
                self.request.sendall(array(raw))

            def read():
                p = Buffer(exact(self.request.recv, number(self.request.recv)))
                if compressed:
                    if p.n():
                        p = Buffer(zlib.decompress(p.read()))
                return p.n(), p

            def expect(stage, k):
                while True:
                    i, b = read()
                    if stage == "P" and i == packets["PS"]["client_tick_end"]:
                        continue
                    assert packets[stage + "S"][k] == i, (k, i)
                    return b

            def feedback(key):
                send(
                    "P",
                    "system_chat",
                    b"\x0a"
                    + payload_bytes(10, Compound(dict(translate=key), translate=8))
                    + b"\0",
                )

            try:
                i, b = read()
                assert (
                    i == 0 and b.n() == VERSIONS[version][1] and b.text() == "127.0.0.1"
                )
                assert b.unpack("HB") == (self.server.server_address[1], 2)
                start = expect("L", "hello")
                name = start.text()
                events.append(name)
                profile = start.take(16) + string(name) + b"\0"
                if fail == "auth":
                    if "key" in packets["LC"]:
                        send("L", "key", bytes(8) + string("") + array(b"key") + b"\1")
                    else:
                        send(
                            "L",
                            "hello",
                            string("") + array(b"key") + array(b"check") + b"\1",
                        )
                    return
                if version in {"26.2","26.3","26.4","26.4.1"} or VERSIONS[version][1] >= 1073742139:
                    profile += uuid.uuid4().bytes
                if "setup_compression" in packets["LC"]:
                    send("L", "setup_compression", vi(0))
                    send("L", "apply_options", b"\x02")
                    expect("L", "options_applied")
                    profile += bytes(1)
                else:
                    send("L", "login_compression", vi(0))
                compressed = True
                send("L", "login_finished", profile)
                expect("L", "login_acknowledged")
                expect("C", "client_information")
                expect("C", "custom_payload")
                if rules:
                    send("C", "code_of_conduct", string("请遵守服务器规则\n尊重他人。"))
                    if fail == "decline":
                        assert self.request.recv(1) == b""
                        return
                    assert expect("C", "accept_code_of_conduct").read() == b""
                send("C", "select_known_packs", b"\0")
                assert expect("C", "select_known_packs").n() == 0
                send("C", "finish_configuration")
                expect("C", "finish_configuration")
                dim = string(
                    "minecraft:" + ("the_end" if fail == "dimension" else "overworld")
                )
                send(
                    "P",
                    "login",
                    struct.pack(">iBB", 11, 0, 1)
                    + dim
                    + bytes([20, 3, 3, 0, 1, 0, 0])
                    + dim
                    + bytes(20),
                )
                # Controlled world, character at (0,64,3), stone floor at Y=63.
                send(
                    "P",
                    "player_position",
                    vi(11) + struct.pack(">6dffI", 0.5, 64, 3, 0, 0, 0, 0, 0, 0),
                )
                assert expect("P", "accept_teleportation").n() == 11
                expect("P", "move_player_pos_rot")
                expect("P", "player_loaded")
                if fail == "dimension":
                    return
                if hand:
                    inventory = bytes.fromhex(
                        "00012e" + "00" * 36 + "14010000" + "00" * 10
                    )
                    send("P", "container_set_content", inventory)
                    body = b"".join(
                        struct.pack(">HH", 4096 if i == 7 else 0, 0)
                        + bytes([0, int(i == 7), 0, 0])
                        for i in range(24)
                    )
                    send("P", "level_chunk_with_light", bytes(9) + array(body))
                    assert expect("P", "set_carried_item").unpack("h") == (0,)
                    hit = expect("P", "use_item_on")
                    assert (
                        hit.n() == 0
                        and hit.take(8) == packpos((0, 63, 0))
                        and hit.n() == 1
                    )
                    assert hit.unpack("3fBB") == (0.5, 1, 0.5, 0, 0) and hit.n() == 1
                    events.append("placed")
                    send("P", "block_update", packpos((0, 64, 0)) + vi(1))
                else:
                    events.append(expect("P", "chat_command").text())
                    if fail == "permission":
                        feedback("command.unknown.command")
                        return
                    feedback("commands.execute.conditional.pass")
                    events.append(expect("P", "chat_command").text())
                    feedback("commands.setblock.success")
            except BaseException as e:
                errors.append(e)

    with socketserver.TCPServer(("127.0.0.1", 0), TestServer) as srv:
        threading.Thread(target=srv.serve_forever, args=(0.03,), daemon=True).start()
        try:
            yield srv.server_address[1], events
        finally:
            srv.shutdown()
            if errors:
                raise errors[0]


class RulePacketTests(unittest.TestCase):
    def client(self, version="26.4.1"):
        client = Client(Mock(), version, None, Mock())
        client.stage = "C"
        return client

    def test_per_version_single_empty_response(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                client = self.client(version)
                packet = vi(TABLE[version]["CC"]["code_of_conduct"])
                rule = string("规则\n/never_execute")
                client.sock.recv = io.BytesIO(array(packet + rule)).read
                client.handle(*client.receive())
                self.assertTrue(client.rules_accepted)
                self.assertIn("已自动确认服务器规则", client.message)
                self.assertNotIn("/never_execute", client.message)
                with self.assertRaisesRegex(ValueError, "重复"):
                    client.handle("code_of_conduct", Buffer(rule))
                client.sock.sendall.assert_called_once_with(b"\x01\x09")

    def test_valid_unicode_limit(self):
        for text in ("汉" * 32767, "🧱" * 16383 + "格"):
            client = self.client()
            client.handle("code_of_conduct", Buffer(string(text)))
            client.sock.sendall.assert_called_once_with(b"\x01\x09")

    def test_malformed_rules(self):
        for data in (
            b"", b"\x04abc", b"\x81\x00x", b"\x80" * 5, array(b"\xff"),
            string("禁止") + b"\0", string(""), string(" \r\n"), string("a\0b"),
            string("汉" * 32768), string("🧱" * 16384), string("a" * 32768),
        ):
            with self.subTest(length=len(data), prefix=data[:6]):
                client = self.client()
                with self.assertRaisesRegex(ValueError, "格式无效"):
                    client.handle("code_of_conduct", Buffer(data))
                self.assertFalse(client.rules_accepted)
                client.sock.sendall.assert_not_called()

    def test_no_dialog_transfer_or_late_acceptance(self):
        for stage, kind in (
            ("L", "code_of_conduct"), ("P", "code_of_conduct"),
            ("C", "show_dialog"), ("C", "transfer"), ("P", "transfer"),
            ("P", "respawn"), ("P", "start_configuration"),
        ):
            with self.subTest(stage=stage, kind=kind):
                client = self.client()
                client.stage = stage
                with self.assertRaises(ValueError):
                    client.handle(kind, Buffer(string("规则")))
                client.sock.sendall.assert_not_called()

    def test_cancel_before_acceptance(self):
        client = self.client()
        client.progress.side_effect = RuntimeError("已取消")
        with self.assertRaisesRegex(RuntimeError, "已取消"):
            client.handle("code_of_conduct", Buffer(string("规则")))
        self.assertFalse(client.rules_accepted)
        client.sock.sendall.assert_not_called()

    def test_via_preview_flag(self):
        req = dict(host="localhost", game=25565, identity="via", name="Builder", method="commands")
        self.assertIs(destination(req, None)["accept_rules"], True)
        self.assertIs(destination(dict(req, accept_rules=False), None)["accept_rules"], False)
        for invalid in ("false", None, 1):
            with self.assertRaisesRegex(ValueError, "自动确认"):
                destination(dict(req, accept_rules=invalid), None)


class PlayerTests(unittest.TestCase):
    def run_game(self, v, hand=False, fail=None, rules=False):
        app = AppState()
        app.load_bytes(single(), "test.litematic")
        app.make_plan({})
        site = Site(app)
        self.addCleanup(site.tmp.cleanup)
        with player_server(v, hand, fail, rules) as (port, events):
            req = dict(
                op="preview",
                plan=app.plan_id,
                version=v,
                mode="player",
                host="127.0.0.1",
                game=port,
                center=[0, 64, 0],
                turn=0,
                dim="overworld",
                identity="local",
                name="Builder",
                authorized=True,
                method="hand" if hand else "commands",
            )
            if fail == "decline":
                req["accept_rules"] = False
            r = site.request(req)
            self.assertFalse(events)
            site.request(dict(op="start", key=r["key"], confirm=True))
            for _ in range(550):
                res = site.request(dict(op="status"))
                if res["state"] != "running":
                    break
                time.sleep(0.01)
            self.assertEqual(res["state"], "error" if fail else "done", res)
            self.assertEqual(events[0], "Builder")
            if not fail:
                self.assertEqual("已自动确认服务器规则" in res["message"], rules)
            if fail == "decline":
                self.assertIn("自动确认已关闭", res["message"])
            if fail:
                self.assertFalse(any(msg.startswith("setblock") for msg in events))
            elif hand:
                self.assertEqual(events[1:], ["placed"])
            else:
                self.assertEqual(
                    events[1:],
                    [
                        "execute if loaded 0 64 0",
                        "setblock 0 64 0 minecraft:stone replace",
                    ],
                )

    def test_commands(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                self.run_game(version)

    def test_hotbar(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                self.run_game(version, True)

    def test_guards(self):
        for v in ("26.1", "26.4.1"):
            for fail in ("auth", "permission", "dimension"):
                with self.subTest(version=v, fail=fail):
                    self.run_game(v, fail=fail)

    def test_rules_login(self):
        for v in ("26.1", "26.4.1"):
            with self.subTest(version=v):
                self.run_game(v, rules=True)
                self.run_game(v, hand=True, rules=True)
        for fail in ("decline", "dimension", "permission"):
            with self.subTest(fail=fail):
                self.run_game("26.4.1", rules=True, fail=fail)

    def test_account(self):
        a = Account()
        with self.assertRaises(ValueError):
            a.action({"op": "login", "app": ""})
        fake = [
            dict(Token="xbl"),
            dict(Token="xsts", DisplayClaims={"xui": [{"uhs": "hash"}]}),
            dict(access_token="not-a-token"),
            dict(name="Builder", id=uuid.uuid4().hex),
        ]
        with patch("restorer.account.request", side_effect=fake):
            a.profile = exchange("example")
            self.assertEqual(a.require().name, "Builder")
            self.assertNotIn("not-a-token", repr(a.profile))
            self.assertNotIn("not-a-token", json.dumps(a.snapshot()))
            a.action({"op": "logout"})
            with self.assertRaises(ValueError):
                a.require()

    def test_device_login(self):
        a = Account()
        stop = threading.Event()
        fake = [
            dict(user_code="SAMPLE", device_code="hidden", expires_in=900),
            dict(error="authorization_pending"),
            dict(error="slow_down"),
            dict(access_token="microsoft"),
            dict(Token="xbl"),
            dict(Token="xsts", DisplayClaims={"xui": [{"uhs": "hash"}]}),
            dict(access_token="temporary"),
            dict(name="Builder", id=uuid.uuid4().hex),
        ]
        with patch("restorer.account.request", side_effect=fake), patch.object(
            stop, "wait", return_value=False
        ) as waits:
            a.flow(str(uuid.uuid4()), stop)
            self.assertEqual(a.snapshot()["stage"], "online")
            self.assertEqual(a.require().name, "Builder")
            self.assertNotIn("temporary", repr(a.snapshot()))
            self.assertEqual(waits.call_args.args, (10,))
