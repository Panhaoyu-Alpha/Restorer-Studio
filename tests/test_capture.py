import gzip
import json
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from restorer.capture import Capture, chunks, normalize, unpack
from restorer.nbt import Compound as C, NBTList as L, payload_bytes, loads_nbt
from restorer.schematic import LitematicSchematic


def nbt(t):
    return b"\x0a\0\0" + payload_bytes(10, t)


def chest(x=-1):
    it = C(dict(id="minecraft:emerald", count=17, Slot=18), id=8, count=3, Slot=1)
    return C(
        dict(id="minecraft:chest", x=x, y=64, z=0, Items=L([it], 10)),
        id=8,
        x=3,
        y=3,
        z=3,
        Items=9,
    )


def mob(x=-0.5, y=65):
    return C(
        dict(id="minecraft:armor_stand", UUID=[1, 2, 3, 4], Pos=L([x, y, 0.5], 6)),
        id=8,
        UUID=11,
        Pos=9,
    )


def part(remote=True):
    reply = C(
        dict(
            Task="BulkEntityReply" if remote else "LocalReply",
            chunkX=-1,
            chunkZ=0,
            TileEntities=L([chest()], 10),
            Entities=L([mob(15.5, 1.0) if remote else mob()], 10),
        ),
        Task=8,
        chunkX=3,
        chunkZ=3,
        TileEntities=9,
        Entities=9,
    )
    return C(
        dict(
            Reply=reply,
            Palette=L(
                [
                    C(dict(Name="minecraft:chest"), Name=8),
                    C(dict(Name="minecraft:air"), Name=8),
                ],
                10,
            ),
            Indices=[0, 1],
            Expected=[0],
        ),
        Reply=10,
        Palette=9,
        Indices=11,
        Expected=11,
    )


def write_region(path, tag):
    path.mkdir(exist_ok=True, parents=True)
    loc = bytearray(8192)
    loc[124:128] = bytes([0, 0, 2, 1])
    data = zlib.compress(nbt(tag))
    (path / "r.-1.0.mca").write_bytes(
        loc + (struct.pack(">IB", len(data) + 1, 2) + data).ljust(4096, b"\0")
    )


def world(path):
    states = C(
        dict(
            palette=L(
                [
                    C(dict(Name="minecraft:air"), Name=8),
                    C(dict(Name="minecraft:chest"), Name=8),
                ],
                10,
            ),
            data=[1 << 60] + [0] * 255,
        ),
        palette=9,
        data=12,
    )
    section = C(dict(Y=4, block_states=states), Y=1, block_states=10)
    blocks = C(
        dict(
            DataVersion=3953,
            xPos=-1,
            zPos=0,
            Status="minecraft:full",
            block_entities=L([chest()], 10),
            sections=L([section], 10),
        ),
        DataVersion=3,
        xPos=3,
        zPos=3,
        Status=8,
        block_entities=9,
        sections=9,
    )
    write_region(path / "region", blocks)
    write_region(
        path / "entities",
        C(
            dict(Position=[-1, 0], Entities=L([mob(), mob(-10)], 10)),
            Position=11,
            Entities=9,
        ),
    )


def wait(cap):
    for _ in range(150):
        if cap.status()["state"] != "running":
            break
        time.sleep(0.02)
    return cap.status()


class CaptureTests(unittest.TestCase):
    def check_result(self, cap):
        info = wait(cap)
        self.assertEqual(info["state"], "ready", info)
        self.assertEqual((info["slots"], info["blocks"], info["entities"]), (1, 1, 1))
        raw = cap.download(info["id"])
        reg = LitematicSchematic.loads(raw).regions["Studio"]
        self.assertEqual(reg.tiles[0]["Items"][0]["count"], 17)
        self.assertEqual(reg.tiles[0]["Items"][0]["Slot"], 18)
        self.assertEqual(reg.tiles[0]["x"], 0)
        self.assertEqual(reg.entities[0]["Pos"], [0.5, 1, 0.5])
        self.assertEqual(reg.tiles[0]["Items"][0].types["Slot"], 1)
        with self.assertRaises(ValueError):
            cap.download("stale")

    def test_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            world(Path(tmp))
            cap = Capture()
            cap.start(dict(source="disk", world=tmp, a=[-1, 65, 0], b=[-1, 64, 0]))
            self.check_result(cap)

    def test_remote_and_local(self):
        for mode in ("servux", "integrated", "vanilla", "visible"):
            with tempfile.TemporaryDirectory() as tmp, patch(
                "restorer.capture.ROOT", Path(tmp)
            ):
                base = Path(tmp) / "123"
                base.mkdir()
                env = dict(session="hello", mode="multiplayer" if mode!="integrated" else mode, version=3953, busy=False)
                (base / "status.json").write_text(json.dumps(env))
                cap = Capture()
                info = cap.start(
                    dict(source="123", session="hello", protocol=mode, a=[-1, 64, 0], b=[-1, 65, 0])
                )
                job = base / info["id"]
                for _ in range(50):
                    if (base / "request.json").exists():
                        break
                    time.sleep(0.02)
                self.assertEqual(
                    json.loads((base / "request.json").read_text())["id"], info["id"]
                )
                self.assertEqual(json.loads((base / "request.json").read_text())["mode"], mode)
                (job / "-1_0.nbt").write_bytes(
                    gzip.compress(nbt(part(mode == "servux")))
                )
                (job / "done.json").write_text(
                    json.dumps(dict(count=1, version=3953, session="hello"))
                )
                self.check_result(cap)

    def test_menu_requires_matching_game_session_and_window(self):
        from restorer.capture import menu_action
        import threading
        with tempfile.TemporaryDirectory() as tmp, patch("restorer.capture.ROOT", Path(tmp)):
            base = Path(tmp)/"31"
            base.mkdir()
            menu=dict(position=[2,70,-1], window=9, block="chest", slots=54)
            peer=dict(session="now",mode="multiplayer",busy=False,menu=menu)
            (base/"status.json").write_text(json.dumps(peer))
            request=dict(session="now",pid=31,action="record",menu=menu)
            with self.assertRaises(ValueError):
                menu_action(dict(request,session="old"))
            with self.assertRaises(ValueError):
                menu_action(dict(request,menu=dict(menu,window=8)))
            def respond():
                for _ in range(60):
                    if (base/"menu.json").exists():
                        action=json.loads((base/"menu.json").read_text())
                        (base/action["id"]/"menu-result.json").write_text(json.dumps(dict(recorded=2,slots=1)))
                        return
                    time.sleep(.01)
            t=threading.Thread(target=respond)
            t.start()
            self.assertEqual(menu_action(request),dict(recorded=2,slots=1))
            t.join()

    def test_partial_data_label(self):
        from restorer.writer import encode
        from restorer.schematic import BlockState
        from restorer.contents import inventory_unknown
        t=chest()
        t.pop("Items")
        loc=(-1,64,0)
        data=encode({loc:BlockState("minecraft:chest")},loc,loc,4786,
                    "Studio Visible (Partial)",tiles={loc:t})
        schematic=LitematicSchematic.loads(data)
        self.assertTrue(schematic.warnings)
        self.assertTrue(inventory_unknown(schematic.regions["Studio"].tiles[0]))

    def test_missing_container(self):
        p = part()
        p["Reply"]["TileEntities"].clear()
        with self.assertRaisesRegex(ValueError, "空箱"):
            unpack(p, (-1, 64, 0), (-1, 65, 0), -1, 0, True)

    def test_bad_reply(self):
        p = part()
        p["Reply"]["chunkX"] = 0
        with self.assertRaises(ValueError):
            unpack(p, (-1, 64, 0), (-1, 65, 0), -1, 0, True)

    def test_passengers(self):
        cart = mob()
        cart["UUID"] = [4, 3, 2, 1]
        cart["Passengers"] = [mob()]
        self.assertEqual(
            normalize([mob(), cart, mob()], [-1, 64, 0], [-1, 65, 0]), [cart]
        )

    def test_require_protocol_and_session(self):
        from restorer.capture import stop_client
        with tempfile.TemporaryDirectory() as tmp, patch("restorer.capture.ROOT", Path(tmp)):
            base = Path(tmp) / "123"
            base.mkdir()
            (base/"status.json").write_text(json.dumps(dict(session="s", mode="multiplayer", busy=False)))
            with self.assertRaisesRegex(ValueError, "协议"):
                Capture().start(dict(source="123", session="s", a=[0,0,0], b=[0,0,0]))
            with self.assertRaises(ValueError):
                stop_client(dict(pid=123, session="old"))
            self.assertFalse((base/"stop").exists())
            stop_client(dict(pid=123, session="s"))
            self.assertEqual((base/"stop").read_text(), "s")

    def test_selection(self):
        self.assertEqual(len(chunks((-1, 64, -1), (0, 64, 0))), 4)
        with self.assertRaises(ValueError):
            chunks((0, 0, 0), (1000, 1000, 1000))

    def test_cancel(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
            "restorer.capture.ROOT", Path(tmp)
        ):
            base = Path(tmp) / "7"
            base.mkdir()
            (base / "status.json").write_text(
                json.dumps(
                    dict(session="s", mode="integrated", version=3953, busy=False)
                )
            )
            cap = Capture()
            cap.start(dict(source="7", session="s", a=[0, 0, 0], b=[0, 0, 0]))
            cap.cancel()
            self.assertEqual(wait(cap)["state"], "cancelled")

    def test_compare_with_plan(self):
        from restorer.service import AppState
        from restorer.capture import compare

        with tempfile.TemporaryDirectory() as tmp:
            world(Path(tmp))
            cap = Capture()
            cap.start(dict(source="disk", world=tmp, a=[-1, 64, 0], b=[-1, 65, 0]))
            result = wait(cap)
            app = AppState()
            app.load_bytes(cap.download(result["id"]), "copy.litematic")
            app.make_plan(dict(center=[-1, 64, 0]))
            self.assertFalse(compare(cap, result["id"], app, app.plan_id)["counts"])
            app.plan.tiles[-1, 64, 0]["Items"][0]["count"] = 12
            self.assertEqual(
                compare(cap, result["id"], app, app.plan_id)["counts"]["库存差异"], 1
            )
            app.plan.entities.clear()
            self.assertEqual(
                compare(cap, result["id"], app, app.plan_id)["counts"]["实体数量"], 1
            )
