"""Run after unpacking a portable build. Does not execute its binaries."""
from pathlib import Path
from zipfile import ZipFile
import argparse
import os
import struct


def verify(root):
    windows = (root / "Restorer.exe").is_file()
    runtime = root / ("runtime" if windows else "_internal")
    java = root / "java25"
    launcher = root / ("Restorer.exe" if windows else "Restorer")
    jvm = java / ("bin/java.exe" if windows else "bin/java")
    files = [launcher, jvm, java/"lib/modules", java/"release"]
    files += [runtime / "static" / n for n in ("index.html", "appearance.css", "appearance.js", "app.js", "deploy.js", "impact.js",
              "studio.js", "design.js", "capture.js", "style.css", "island.json", "island.litematic")]
    if windows:
        files += [runtime/p for p in ("python.exe", "python312.dll", "python312.zip", "app.pyc",
                  "restorer/web.pyc", "restorer/agent_bridge.pyc", "psutil/_psutil_windows.pyd")]
        files += [java/"bin/attach.dll", java/"bin/server/jvm.dll"]
    else:
        files += [java/"lib/libattach.so",java/"lib/server/libjvm.so",runtime/"base_library.zip"]
    for p in files:
        if not p.is_file() or not p.stat().st_size:
            raise ValueError(f"Missing or empty file: {p}")
        if windows and p.suffix in (".exe",".dll",".pyd"):
            with p.open("rb") as f:
                f.seek(60)
                f.seek(struct.unpack("<I",f.read(4))[0])
                if f.read(6)!=b"PE\0\0\x64\x86":
                    raise ValueError(f"Expected x64 PE: {p}")
    if not windows and os.name!="nt" and not all(os.access(f,os.X_OK) for f in (launcher,jvm)):
        raise ValueError("Executable permission missing")
    release=(java/"release").read_text()
    if 'JAVA_VERSION="25.' not in release or "jdk.attach" not in release:
        raise ValueError("Expected Java 25 with jdk.attach")
    with ZipFile(runtime/"restorer/data/restorer-agent.jar") as z:
        if z.testzip() or b'Premain-Class: io.litematica.agent.RestorerAgent' not in z.read("META-INF/MANIFEST.MF"):
            raise ValueError("Agent verification failed")
        for entry in ("studio/early/Capture.class","studio/Capture.class",
                      "io/litematica/agent/RestorerAgent.class","io/litematica/agent/AttachLauncher.class"):
            if z.read(entry)[:4]!=bytes.fromhex("cafebabe"):
                raise ValueError(f"Invalid Java class: {entry}")
    print("Desktop resources and Java 25 verified:",root)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    verify(p.parse_args().root)
