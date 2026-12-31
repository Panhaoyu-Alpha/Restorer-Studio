"""Local-first Java version list. Only data is downloaded, never game code."""
from datetime import datetime
import json
from pathlib import Path
import re
import platform
import tempfile
import threading
from urllib.request import Request, urlopen
from .build_versions import BUNDLED
from . import __version__

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
METADATA = "https://raw.githubusercontent.com/misode/mcmeta/summary/versions/data.json"
START = BUNDLED["26.1-snapshot-1"][0]
LIMIT = 4 * 1024 * 1024
ID = re.compile(r"[0-9][A-Za-z0-9._+-]{1,63}")
RELEASES = {k: row[2:] for k, row in BUNDLED.items() if row[1] == "release"}


def fetch(url):
    req = Request(url, headers={"User-Agent": f"RestorerStudio/{__version__}", "Cache-Control": "no-cache"})
    with urlopen(req, timeout=8) as resp:
        data = resp.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Version list too large")
    return json.loads(data)


def valid(key, stamp, kind):
    return (isinstance(key, str) and ID.fullmatch(key) and kind in ("snapshot", "release")
            and isinstance(stamp, str) and len(stamp) <= 35 and stamp >= START
            and datetime.fromisoformat(stamp).tzinfo is not None)


def numbers(dv, proto):
    return (type(dv) is int and 4764 <= dv < 2**31
            and type(proto) is int and 775 <= proto < 2**31)


def aliases(key):
    return {key, key.replace("-snapshot-", " Snapshot ").replace("-rc-", " Release Candidate ")
            .replace("-pre-", " Pre-Release ")}


class Catalog:
    def __init__(self):
        self.rows = BUNDLED.copy()
        self.state = "local"
        self.materials = {}
        self.material_lock = threading.Lock()
        self.path = None
        self.lock = threading.Lock()

    def load(self, path):
        self.path = path
        try:
            if path.stat().st_size > LIMIT:
                return
            cached = json.loads(path.read_bytes())
            rows = BUNDLED.copy()
            used = {row[2] for row in rows.values()}
            for key, (stamp, kind, dv, proto) in cached.items():
                if key in rows or not valid(key, stamp, kind):
                    continue
                if numbers(dv, proto) and dv not in used:
                    used.add(dv)
                elif dv is not None or proto is not None:
                    continue
                rows[key] = (stamp, kind, dv, proto)
            self.rows = rows
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            pass

    def save(self):
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(json.dumps({k: v for k, v in self.rows.items() if k not in BUNDLED}).encode())
        try:
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)

    def start(self):
        with self.lock:
            if self.state == "checking":
                return
            self.state = "checking"
            threading.Thread(target=self.refresh, daemon=True, name="version-check").start()

    def refresh(self):
        try:
            rows = self.rows.copy()
            missing = {}
            manifest = fetch(MANIFEST)["versions"]
            if not any(item["id"] == "26.1" for item in manifest):
                raise ValueError("Incomplete manifest")
            for entry in manifest:
                key = entry["id"]
                if key in rows and rows[key][2] is not None:
                    continue
                stamp, kind = entry["releaseTime"], entry["type"]
                if valid(key, stamp, kind):
                    rows[key] = (stamp, kind, None, None)
                    missing[key] = entry["sha1"]
            # Make new names visible even if metadata is published later.
            self.rows = rows
            if missing:
                updated = rows.copy()
                used = {row[2] for row in rows.values()}
                try:
                    for record in fetch(METADATA):
                        key = record["id"]
                        if key not in missing or record["sha1"] != missing[key]:
                            continue
                        dv, proto = record["data_version"], record["protocol_version"]
                        if numbers(dv, proto) and dv not in used and record["type"] == rows[key][1]:
                            updated[key] = (*rows[key][:2], dv, proto)
                            used.add(dv)
                except Exception:
                    pass  # Keep pending entries until the next successful check.
                self.rows = updated
                try:
                    self.save()
                except OSError:
                    self.state = "unsaved"
                    return
            self.state = "ready"
        except Exception:
            self.state = "offline"

    def sync_materials(self, key):
        # Never import registry numbers from another version or accept arbitrary
        # block states from the network. Only common decorative families qualify.
        if key in BUNDLED or key in self.materials:
            return
        self.resolve(key)
        if not ID.fullmatch(key):return
        with self.material_lock:
            if key in self.materials:return
            try:
                ids=fetch(f"https://raw.githubusercontent.com/misode/mcmeta/{key}-registries/block/data.json")
                if not isinstance(ids,list) or not {"stone","glass","oak_planks"} <= set(ids):return
                names={v for v in ids if isinstance(v,str) and re.fullmatch(
                    r"[a-z0-9_]{1,55}_(?:planks|bricks|tiles|wool|concrete|terracotta|stained_glass)",v)
                    and not v.startswith(("infested_","potted_"))}
                self.materials[key]=tuple(sorted(names)[:512])
            except (OSError,ValueError,TypeError,RecursionError):
                pass  # The built-in palette remains usable offline.

    def view(self):
        state, rows = self.state, self.rows
        from .packet_ids import TABLE
        x64 = platform.machine().lower() in ("x86_64", "amd64")
        return dict(state=state, mccAuto=x64, versions=[
            dict(id=k, type=r[1], ready=r[2] is not None, player=k in TABLE, proxy=k in RELEASES,
                 mccAuto=k in RELEASES and x64 and r[3] <= 777,
                 mccManual=k in RELEASES and r[3] in (775, 776), dataVersion=r[2])
            for k, r in sorted(rows.items(), key=lambda item: item[1][0], reverse=True)
        ])

    def resolve(self, key):
        row = self.rows.get(key)
        if not row or row[2] is None:
            raise ValueError("该版本的存档数据版本和网络协议尚未同步，请稍后刷新版本列表")
        return row[2:]
