import contextlib, gzip, io, json, socketserver, struct, tempfile, threading, time, unittest, zipfile
from pathlib import Path
from restorer.capture import read_region, offline
from restorer.deploy import Site
from restorer.java_remote import varint, number, exact
from restorer.service import AppState
from restorer.world_copy import change_states, VERSIONS
from restorer.writer import encode
from restorer.schematic import BlockState
from tests.test_contents import chest, mob
from tests.test_capture import C, L, world, write_region, nbt


def fixture(path, ver=5141):
    dim = path / "World/dimensions/minecraft/overworld"
    world(dim)
    for t in ("region", "entities"):
        c = read_region(dim / t, -1, 0)
        c["DataVersion"] = ver
        c.types["DataVersion"] = 3
        write_region(dim / t, c)
    (path / "World/level.dat").write_bytes(
        gzip.compress(
            nbt(
                C(
                    dict(
                        Data=C(
                            dict(DataVersion=ver, LevelName="测试岛"),
                            DataVersion=3,
                            LevelName=8,
                        )
                    ),
                    Data=10,
                )
            )
        )
    )
    (path / "World/readme.txt").write_text("untouched")
    (path / "World/session.lock").write_text("lock")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", 8) as z:
        for f in path.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(path))
    return buf.getvalue()


def schematic():
    return encode(
        {(0, 0, 0): BlockState("minecraft:chest", (("facing", "north"),))},
        (0, 0, 0),
        (0, 1, 0),
        5141,
        tiles={(0, 0, 0): chest()},
        entities=[mob()],
    )


@contextlib.contextmanager
def servers(calls, protocol=779, label="26.4.1"):
    class Status(socketserver.BaseRequestHandler):
        def handle(self):
            read = self.request.recv
            exact(read, number(read))
            exact(read, 2)
            msg = json.dumps(
                dict(version=dict(name=label, protocol=protocol))
            ).encode()
            data = b"\0" + varint(len(msg)) + msg
            self.request.sendall(varint(len(data)) + data)

    class Remote(socketserver.BaseRequestHandler):
        def handle(self):
            loaded = False
            while True:
                try:
                    n = struct.unpack("<i", exact(self.request.recv, 4))[0]
                except ConnectionError:
                    return
                b = exact(self.request.recv, n)
                seq, kind = struct.unpack("<ii", b[:8])
                cmd = b[8:-2].decode()
                out = ""
                if kind == 3:
                    if cmd != "testpass":
                        seq = -1
                else:
                    calls.append(cmd)
                    if "if loaded" in cmd:
                        out = "Test passed" if loaded else "Test failed"
                    if "forceload add" in cmd:
                        loaded = True
                        out = "Marked chunk [x]"
                    if "forceload remove" in cmd:
                        out = "Unmarked chunk [x]"
                    if "run setblock" in cmd:
                        out = "Changed the block at 1, 2, 3"
                    if "run summon" in cmd:
                        out = "Summoned new Pig"
                pkt = (
                    struct.pack("<iii", len(out) + 10, seq, 2 if kind == 3 else 0)
                    + out.encode()
                    + b"\0\0"
                )
                self.request.sendall(pkt[:2])
                self.request.sendall(pkt[2:])

    with socketserver.TCPServer(
        ("127.0.0.1", 0), Status
    ) as game, socketserver.TCPServer(("127.0.0.1", 0), Remote) as admin:
        for s in (game, admin):
            threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
        try:
            yield dict(
                mode="server",
                host="127.0.0.1",
                game=game.server_address[1],
                port=admin.server_address[1],
                load=True,
            )
        finally:
            game.shutdown()
            admin.shutdown()


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.a = AppState()
        self.a.load_bytes(schematic(), "test.litematic")
        self.a.make_plan({})
        self.s = Site(self.a)
        self.addCleanup(self.s.tmp.cleanup)
        self.req = dict(
            op="preview",
            plan=self.a.plan_id,
            mode="world",
            turn=90,
            center=[-3, 64, 5],
            version="26.4.1",
            dim="overworld",
        )

    def upload(self, ver=5141):
        with tempfile.TemporaryDirectory() as tmp:
            data = fixture(Path(tmp), ver)
        info = self.s.upload(io.BytesIO(data), len(data))
        self.req["world"] = info["id"]
        return data

    def runjob(self, preview, pwd=""):
        start = dict(op="start", key=preview["key"], confirm=True, password=pwd)
        self.s.request(start)
        with self.assertRaises(ValueError):
            self.s.request(start)
        for _ in range(240):
            result = self.s.request(dict(op="status"))
            if result["state"] != "running":
                return result
            time.sleep(0.02)
        self.fail("timeout")

    def test_roundtrip(self):
        data = self.upload()
        r = self.s.request(self.req)
        self.assertEqual(r["lo"], (-3, 64, 5))
        self.assertFalse(self.s.output.exists())
        with self.assertRaises(ValueError):
            self.s.request(dict(op="start", key=r["key"], confirm=False))
        result = self.runjob(r)
        self.assertEqual(result["state"], "done", result)
        self.assertEqual(data, self.s.archive.read_bytes())
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(self.s.output) as z:
            self.assertNotIn("World/session.lock", z.namelist())
            self.assertEqual(z.read("World/readme.txt"), b"untouched")
            z.extractall(tmp)
            p = Path(tmp) / "World/dimensions/minecraft/overworld"
            states, tiles, entities, dv = offline(p, (-3, 64, 5), (-3, 64, 5), -1, 0)
            self.assertEqual(states[-3, 64, 5].properties, (("facing", "east"),))
            self.assertEqual([t["Items"][0]["count"] for t in tiles], [17, 20])
            self.assertEqual(len(entities), 3)
            self.assertEqual(entities[-1]["Pos"], [-2.5, 65, 5.25])
            self.assertNotEqual(entities[-1]["Passengers"][0]["UUID"], [1, 2, 3, 4])

    def test_guard(self):
        self.upload()
        r = self.s.request(self.req)
        self.a.make_plan({})
        with self.assertRaises(ValueError):
            self.s.request(dict(op="start", confirm=True, key=r["key"]))
        self.req["plan"] = self.a.plan_id
        self.req["version"] = "26.2"
        with self.assertRaises(ValueError):
            self.s.request(self.req)
        self.req.update(version="26.4.1", center=[0, 64, 0])
        with self.assertRaisesRegex(ValueError, "找不到|尚未生成"):
            self.s.request(self.req)
        self.assertIsNone(self.s.pending)
        self.assertFalse(self.s.output.exists())

    def test_releases(self):
        for version, (dv, _) in VERSIONS.items():
            self.upload(dv)
            self.req["version"] = version
            self.assertEqual(self.runjob(self.s.request(self.req))["state"], "done")

    def test_snapshots(self):
        for key, (_, kind, dv, _) in self.s.catalog.rows.items():
            if kind != "snapshot":
                continue
            with self.subTest(version=key):
                self.upload(dv)
                self.assertEqual(self.s.meta["version"],key)
                self.req["version"] = key
                self.assertEqual(self.runjob(self.s.request(self.req))["state"],"done")

    def test_snapshot_remote(self):
        for key,label in [("26.4.1-rc-4","26.4.1 Release Candidate 4"),
                          ("26.4-snapshot-10","26.4 Snapshot 10"),
                          ("26.1-pre-2","26.1-pre-2")]:
            calls = []
            with servers(calls, self.s.catalog.resolve(key)[1], label) as cfg:
                self.req["version"] = key
                result = self.runjob(self.s.request(dict(self.req, **cfg)), "testpass")
                self.assertEqual(result["state"], "done",result)
                self.assertTrue(calls)
            with self.assertRaisesRegex(ValueError,"玩家进服"):
                self.s.request(dict(self.req,mode="player"))

    def test_keep(self):
        self.upload()
        self.a.make_plan(dict(replace_mode="keep", write_entities=False))
        self.req.update(plan=self.a.plan_id, center=[-1, 64, 0])
        result = self.runjob(self.s.request(self.req))
        self.assertIn("跳过 1 格", result["message"])

    def test_palette(self):
        states = C(
            dict(palette=L([C(dict(Name="minecraft:air"), Name=8)], 10)), palette=9
        )
        changes = [
            ((i % 16, 0, i // 16), BlockState("minecraft:b" + str(i)))
            for i in range(40)
        ]
        change_states(states, changes, False)
        self.assertEqual(len(states["data"]), 410)
        self.assertFalse(change_states(states, changes, True))

    def test_remote(self):
        calls = []
        with servers(calls) as cfg:
            r = self.s.request(dict(self.req, **cfg))
            self.assertFalse(calls)
            self.assertEqual(self.runjob(r, "bad")["state"], "error")
            self.assertFalse(calls)
            result = self.runjob(self.s.request(dict(self.req, **cfg)), "testpass")
            self.assertEqual(result["state"], "done", result)
            self.assertTrue(
                any("run setblock -3 64 5" in c and "diamond" in c for c in calls)
            )
            self.assertIn("forceload remove", calls[-1])
            self.assertTrue(any("run summon" in c for c in calls))

    def test_remote_wrong_version(self):
        calls = []
        with servers(calls, 775) as cfg:
            result = self.runjob(self.s.request(dict(self.req, **cfg)), "testpass")
            self.assertEqual(result["state"], "error")
            self.assertFalse(calls)

    def test_cancel(self):
        self.s.stop.set()
        with self.assertRaises(RuntimeError):
            self.s.progress(1, 2, "stop")
