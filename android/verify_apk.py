"""Verify resources from a final APK independently of the Android build tree."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import hashlib
import json
import re
import sys

AGENT = "assets/studio/restorer-agent.jar"
APP = "assets/chaquopy/app.imy"
ABIS = ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")


def require(z, *names):
    for name in names:
        if name not in z.NameToInfo or not z.getinfo(name).file_size:
            raise ValueError(f"Missing or empty: {name}")
    if len(z.infolist()) != len(z.NameToInfo):
        raise ValueError("Duplicate entry in package")


def verify(path, staging=None):
    with ZipFile(path) as z:
        require(z, AGENT, APP, "classes.dex", "AndroidManifest.xml", "assets/Shizuku-LICENSE.txt",
                "assets/chaquopy/build.json", "assets/chaquopy/bootstrap.imy",
                *("assets/studio/static/" + n for n in
                  ("index.html", "android-recovery.html", "appearance.css", "appearance.js", "app.js", "studio.js", "fieldbook.js", "fieldbook.css", "deploy.js", "impact.js", "design.js",
                   "capture.js", "style.css", "via_helper.py", "island.json", "island.litematic")))
        for name, marker in (("capture.js", b'md-nav'), ("capture.js", b'launcherReply'), ("capture.js", b'pairSaved'), ("style.css", b'--md-window'),
                             ("deploy.js", b'test_via'), ("deploy.js", b'logout_via'),
                             ("index.html", b'id="site-accept-rules"'), ("index.html", b'id="site-impact"')):
            if marker not in z.read("assets/studio/static/" + name):
                raise ValueError("Missing mobile UI in " + name)
        dex = z.read("classes.dex")
        for cls in ("LoginVault", "WorldService", "WorldReader", "WorldSnapshot",
                    "LauncherAccess", "LauncherDocuments", "TermuxActivity"):
            if f"Lio/litematica/restorer/{cls};".encode() not in dex:
                raise ValueError("Missing Android component " + cls)
        if b"Lrikka/shizuku/ShizukuProvider;" not in dex or b"Lrikka/shizuku/Shizuku;" not in dex:
            raise ValueError("Missing Shizuku dependencies")
        if any(n.endswith(("/saves.json", "/via.login")) for n in z.namelist()):
            raise ValueError("Unexpected ViaProxy login")
        page = z.read("assets/studio/static/index.html").decode("utf-8")
        if ("<title>Restorer Studio</title>" not in page or "<h1>Restorer Studio</h1>" not in page
                or re.search(r"(?:STUDIO|DIRECT BUILD)\s*(?:/\s*)?v?\d+\.\d+", page, re.I)):
            raise ValueError("Unexpected Android title or visible application version")
        if z.getinfo(AGENT).file_size > 5_000_000:
            raise ValueError("Agent exceeds Android extraction limit")
        with ZipFile(BytesIO(z.read(AGENT))) as jar:
            require(jar, "META-INF/MANIFEST.MF", "studio/Capture.class",
                    "studio/early/Capture.class", "io/litematica/agent/RestorerAgent.class")
            if jar.testzip() or b"Premain-Class: io.litematica.agent.RestorerAgent" not in jar.read("META-INF/MANIFEST.MF").splitlines():
                raise ValueError("Invalid agent or Java entrypoint")
            if "lr-mobile.properties" in jar.namelist():
                raise ValueError("Packaged agent must not contain pairing credentials")
        if any(n.startswith("assets/studio/") and not n.startswith("assets/studio/static/")
               and n != AGENT for n in z.namelist()):
            raise ValueError("Unexpected private workbench data in APK")
        with ZipFile(BytesIO(z.read(APP))) as app:
            require(app, "mobile.py", "restorer/web.py", "restorer/fieldbook.py", "restorer/capture.py",
                    "restorer/deploy.py", "restorer/design.py", "restorer/impact.py",
                    "restorer/via_helper.py", "restorer/via.py", "restorer/via_store.py")
            if app.testzip():
                raise ValueError("Corrupt app.imy")
        for name, sha in json.loads(z.read("assets/chaquopy/build.json"))["assets"].items():
            if hashlib.sha1(z.read("assets/chaquopy/" + name)).hexdigest() != sha:
                raise ValueError(f"Python asset mismatch: {name}")
        for abi in ABIS:
            require(z, *(f"lib/{abi}/{n}.so" for n in
                         ("librestorerexec", "libtermux", "libchaquopy_java", "libpython3.11")),
                    f"assets/jre/{abi}.zip", f"assets/chaquopy/stdlib-{abi}.imy")
            with ZipFile(BytesIO(z.read(f"assets/jre/{abi}.zip"))) as jre:
                require(jre, "lib/modules", "lib/server/libjvm.so")
                if jre.testzip():
                    raise ValueError(f"Corrupt runtime for {abi}")
        if staging:
            for root in ("assets", "lib"):
                for f in (staging / root).rglob("*"):
                    if f.is_file():
                        with f.open("rb") as src, z.open(f.relative_to(staging).as_posix()) as dst:
                            if hashlib.file_digest(src, "sha256").digest() != hashlib.file_digest(dst, "sha256").digest():
                                raise ValueError(f"Packaged resource mismatch: {f}")
        if bad := z.testzip():
            raise ValueError(f"APK CRC error: {bad}")
    print(f"Verified APK assets, Agent, Python and four Java runtimes: {path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python android/verify_apk.py file.apk")
    for path in sys.argv[1:]:
        verify(Path(path))
