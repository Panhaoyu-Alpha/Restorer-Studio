"""Optional 1 GiB integration test. Requires ~3.5 GiB of free space."""

import tempfile, zipfile, threading, os, http.client, json, time, hashlib
from pathlib import Path
from tests.test_deploy import fixture, schematic
from restorer.web import make_server


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        f = root / "one.zip"
        f.write_bytes(fixture(root))
        piece = bytes(range(256)) * 4096
        h = hashlib.sha256()
        name = "World/other.bin"
        left = 2**30 - f.stat().st_size - 76 - 2 * len(name)
        with zipfile.ZipFile(f, "a") as z, z.open(name, "w") as out:
            while left:
                buf = piece[:left]
                out.write(buf)
                left -= len(buf)
                h.update(buf)
        assert f.stat().st_size == 2**30, f.stat().st_size
        srv = make_server("127.0.0.1", 0, "test", Path("static"))
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def send(path, payload, size=None):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=240)
            headers = {"X-Restorer-Token": "test"}
            if size:
                headers["Content-Length"] = str(size)
            if isinstance(payload, dict):
                payload = json.dumps(payload)
            c.request("POST", "/api/" + path, payload, headers)
            r = c.getresponse()
            obj = json.loads(r.read())
            c.close()
            assert r.status == 200, obj
            return obj

        try:
            with f.open("rb") as src:
                meta = send("site/upload", src, f.stat().st_size)
            f.unlink()
            send("schematic/upload?name=one.litematic", schematic())
            pid = send("plan", {})["plan_id"]
            p = send(
                "site",
                dict(
                    op="preview",
                    plan=pid,
                    mode="world",
                    turn=0,
                    center=[-3, 64, 5],
                    version="26.4.1",
                    dim="overworld",
                    world=meta["id"],
                ),
            )
            state = send("site", dict(op="start", key=p["key"], confirm=True))
            while state["state"] == "running":
                time.sleep(0.2)
                state = send("site", dict(op="status"))
            assert state["state"] == "done", state
            job = state["job"]
            ticket = send("site", dict(op="ticket", job=job))["ticket"]
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=120)
            c.request("GET", "/api/site/save?ticket=" + ticket)
            r = c.getresponse()
            assert r.status == 200
            with f.open("wb") as out:
                while b := r.read(1024 * 1024):
                    out.write(b)
            with zipfile.ZipFile(f) as z, z.open(name) as a:
                actual = hashlib.sha256()
                while b := a.read(1024 * 1024):
                    actual.update(b)
                assert h.digest() == actual.digest()
            print("1GiB roundtrip PASS, ZIP bytes", f.stat().st_size)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
