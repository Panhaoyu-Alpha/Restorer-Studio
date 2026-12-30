"""Read-only capture against a local status/RCON fixture with synthetic data."""

import contextlib, io, json, socketserver, struct, threading, time, unittest, zipfile
from unittest.mock import patch
from restorer.java_remote import exact, number, varint
from restorer.capture import Capture
from restorer.nbt import loads_nbt, payload_bytes
from restorer.snbt_reader import parse
from restorer.schematic import LitematicSchematic
from restorer.service import AppState
from tests.test_deploy import schematic


@contextlib.contextmanager
def server(log, mode="ok"):
    class Ping(socketserver.BaseRequestHandler):
        def handle(self):
            read = self.request.recv
            exact(read, number(read))
            exact(read, 2)
            msg = json.dumps(dict(version=dict(name="26.4.1", protocol=779))).encode()
            data = b"\0" + varint(len(msg)) + msg
            self.request.sendall(varint(len(data)) + data)

    class Admin(socketserver.BaseRequestHandler):
        def handle(self):
            read = self.request.recv
            while True:
                try:
                    size = struct.unpack("<i", exact(read, 4))[0]
                    body = exact(read, size)
                except ConnectionError:
                    return
                seq, kind = struct.unpack("<ii", body[:8])
                cmd = body[8:-2].decode()
                reply = ""
                if kind == 3:
                    if cmd != "test-only":
                        seq = -1
                else:
                    log.append(cmd)
                    if "if loaded " in cmd:
                        reply = "Test failed" if mode == "unloaded" else "Test passed"
                    elif "if block " in cmd:
                        reply = "Test failed" if mode == "mismatch" else "Test passed"
                    elif cmd.endswith("data get block 0 64 0"):
                        reply = (
                            '0, 64, 0 has the following block data: {id:"minecraft:chest",x:0,y:64,z:0,Items:[{Slot:5b,id:"minecraft:emerald",count:17,components:{"minecraft:custom_name":"测试"}}],note:"'
                            + ("m" * 4100)
                            + '"}'
                        )
                        if mode == "missing":
                            reply = reply.split(",Items:")[0] + "}"
                        if mode == "truncated":
                            reply = reply[:-1]
                        if mode == "exact":
                            reply = reply[:4094] + '"}'
                    elif "data get block " in cmd:
                        reply = "The target block is not a block entity"
                    elif "if entity" in cmd:
                        reply = "Test passed. Count: 2"
                    elif "run data get entity @s" in cmd:
                        reply = "Pig has the following entity data: {Pos:[0.2d,65.0d,0.1d],UUID:[I;1,2,3,4],Health:18.0f}Pig has the following entity data: {Pos:[0.5d,65.0d,0.8d],UUID:[I;5,6,7,8],Health:11.0f}"
                    elif cmd == "time query gametime":
                        reply = "The time is 512"
                    else:
                        reply = "ERROR"
                for i in range(0, max(1, len(reply)), 4096):
                    raw = reply[i : i + 4096].encode()
                    packet = (
                        struct.pack("<iii", len(raw) + 10, seq, 2 if kind == 3 else 0)
                        + raw
                        + b"\0\0"
                    )
                    self.request.sendall(packet)

    with socketserver.TCPServer(("127.0.0.1", 0), Ping) as p, socketserver.TCPServer(
        ("127.0.0.1", 0), Admin
    ) as a:
        for s in (p, a):
            threading.Thread(target=s.serve_forever, args=(0.03,), daemon=True).start()
        try:
            yield dict(
                host="127.0.0.1",
                game=p.server_address[1],
                port=a.server_address[1],
                password="test-only",
                version="26.4.1",
                dim="overworld",
                source="rcon",
                output="records",
                a=[0, 64, 0],
                b=[0, 65, 0],
                authorized=True,
            )
        finally:
            p.shutdown()
            a.shutdown()


class Remote(unittest.TestCase):
    def setUp(self):
        self.app = AppState()
        self.app.load_bytes(schematic(), "ref.litematic")
        self.app.make_plan({})
        self.c = Capture()
        self.log = []

    def run_it(self, mode="ok", **opts):
        with server(self.log, mode) as req:
            self.c.start(dict(req, **opts), self.app)
            for _ in range(250):
                st = self.c.status()
                if st["state"] != "running":
                    break
                time.sleep(0.02)
            self.assertNotEqual(st["state"], "running")
            self.assertNotIn("test-only", json.dumps(st))
            self.assertTrue(
                all(
                    any(
                        x in cmd
                        for x in (
                            "if block ",
                            "if loaded ",
                            "data get ",
                            "if entity ",
                            "time query gametime",
                        )
                    )
                    for cmd in self.log
                )
            )
            return st

    def test_records(self):
        st = self.run_it(entity_types="pig")
        self.assertEqual(st["state"], "ready", st)
        self.assertEqual((st["tiles"], st["slots"], st["entities"]), (1, 1, 2))
        self.assertIn("time query gametime", self.log)
        with zipfile.ZipFile(io.BytesIO(self.c.download(st["id"]))) as z:
            t = loads_nbt(z.read("records.nbt"))[1]
            self.assertEqual(t["Entities"][0]["id"], "minecraft:pig")
            self.assertEqual(t["Entities"][1].types["Health"], 5)
            item = t["BlockEntities"][0]["Items"][0]
            self.assertEqual(item.types["Slot"], 1)
            self.assertEqual(item["components"]["minecraft:custom_name"], "测试")
            self.assertNotIn(b"test-only", z.read("records.json"))

    def test_plan(self):
        st = self.run_it(output="plan", plan_id=self.app.plan_id)
        self.assertEqual(st["state"], "ready", st)
        reg = LitematicSchematic.loads(self.c.download(st["id"])).regions["Studio"]
        self.assertEqual(reg.tiles[0]["Items"][0]["id"], "minecraft:emerald")
        self.assertEqual(reg.entities[0]["Pos"], [0.2, 1.0, 0.1])
        self.assertEqual(
            self.app.plan.tiles[0, 64, 0]["Items"][0]["id"], "minecraft:diamond"
        )
        self.assertTrue(any("minecraft:chest[facing=north]" in c for c in self.log))

    def test_refusal(self):
        for mode in ("mismatch", "unloaded", "truncated"):
            st = self.run_it(mode, output="plan", plan_id=self.app.plan_id)
            self.assertEqual(st["state"], "error", st)
            with self.assertRaises(ValueError):
                self.c.download(st["id"])

    def test_unknown(self):
        st = self.run_it("missing")
        self.assertEqual(st.get("missing"), [[0, 64, 0]], st)

    def test_wrong_password(self):
        st = self.run_it(password="incorrect")
        self.assertEqual(st["state"], "error")
        self.assertFalse(self.log)
        self.assertNotIn("incorrect", str(st))

    def test_guards(self):
        with server([]) as req, patch("restorer.java_remote.ping") as ping:
            for opt in [
                dict(authorized=False),
                dict(b=[16, 80, 16]),
                dict(entity_types="player"),
                dict(entity_types="pig] run say hello"),
                dict(dim="unknown"),
                dict(output="plan", plan_id="stale"),
                dict(load=True),
            ]:
                with self.assertRaises(ValueError):
                    self.c.start(dict(req, **opt), self.app)
            ping.assert_not_called()

    def test_cancel(self):
        with server(self.log) as req:
            st = self.c.start(dict(req, b=[0, 120, 0]), self.app)
            self.c.cancel()
            for _ in range(100):
                if self.c.status()["state"] != "running":
                    break
                time.sleep(0.02)
            self.assertEqual(self.c.status()["state"], "cancelled")
            with self.assertRaises(ValueError):
                self.c.download(st["id"])

    def test_types(self):
        t = parse(
            """{num:1.5e-3d,ints:[I;1,-2],longs:[L;3L],nested:{val:6s},b:[B;-1b],name:'Café',items:[{k:true}]}"""
        )
        self.assertEqual(
            t.types, dict(num=6, ints=11, longs=12, nested=10, b=7, name=8, items=9)
        )
        self.assertEqual(t["nested"].types["val"], 2)
        self.assertTrue(payload_bytes(10, t))
        for bad in (
            "{a:1,a:2}",
            "{a:1}extra",
            "{foo:[1,2b]}",
            "{i:128b}",
            "{i:1e99f}",
            "{a:",
        ):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_exact_boundary(self):
        st = self.run_it("exact")
        self.assertEqual(st["state"],"ready",st)
        self.assertIn("time query gametime",self.log)

    def test_local_permission_not_overridden(self):
        game=dict(mode="multiplayer",session="current",pid="237",busy=False,canQuery=False)
        with patch("restorer.capture.clients",return_value=[game]), self.assertRaisesRegex(ValueError,"权限"):
            self.c.start(dict(source="237",session="current",protocol="vanilla",a=[1,64,1],b=[1,65,1],authorized=True))
        self.assertEqual(self.c.status()["state"],"idle")
