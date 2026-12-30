"""Compile the pure-JDK Java agent and package restorer/data/restorer-agent.jar."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_JAR = ROOT / "restorer" / "data" / "restorer-agent.jar"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MANIFEST = (
    "Manifest-Version: 1.0\r\n"
    "Main-Class: io.litematica.agent.AttachLauncher\r\n"
    "Agent-Class: io.litematica.agent.RestorerAgent\r\n"
    "Premain-Class: io.litematica.agent.RestorerAgent\r\n"
    "Can-Retransform-Classes: false\r\n"
    "\r\n"
)


def _clean_java_home(value: str) -> Path | None:
    text = (value or "").strip().strip('"').strip("'")
    if not text:
        return None
    p = Path(text)
    if p.name.lower() in {"java.exe", "java"} and p.parent.name.lower() == "bin":
        return p.parent.parent
    if p.is_file():
        return p.parent.parent if p.parent.name.lower() == "bin" else p.parent
    return p


def find_build_javac() -> Path:
    candidates: list[Path] = []
    env_javac = os.environ.get("LITEMATICA_JAVAC", "")
    if env_javac:
        candidates.append(Path(env_javac))
    home = _clean_java_home(os.environ.get("JAVA_HOME", ""))
    if home:
        candidates.append(home / "bin" / "javac.exe")
    which = shutil.which("javac")
    if which:
        candidates.append(Path(which))
    candidates.extend([
        Path(r"E:\java21\jdk\jdk21\bin\javac.exe"),
        Path(r"D:\zulu17.64.17-ca-jdk17.0.18-win_x64\bin\javac.exe"),
        Path(r"E:\lunarmc\runtime\java-runtime-epsilon\bin\javac.exe"),
    ])
    for base in (Path(r"C:\Program Files\Java"), Path(r"C:\Program Files\Eclipse Adoptium")):
        if base.is_dir():
            candidates.extend(base.glob("*/bin/javac.exe"))
    seen = set()
    for javac in candidates:
        try:
            key = str(javac.resolve())
        except OSError:
            key = str(javac)
        if key in seen or not javac.is_file():
            continue
        seen.add(key)
        proc = subprocess.run(
            [str(javac), "-version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=10, creationflags=NO_WINDOW,
        )
        text = (proc.stderr + proc.stdout).strip()
        match = re.search(r"javac\s+(\d+)", text)
        if proc.returncode == 0 and match and int(match.group(1)) >= 17:
            return javac
    raise RuntimeError("找不到支持 --release 17 的 javac，请安装 JDK 17 或更高版本")


def build_agent() -> Path:
    javac = find_build_javac()
    sources = sorted((ROOT / "java-agent" / "src").rglob("*.java"))
    if not sources:
        raise RuntimeError("未找到 Java Agent 源文件")
    with tempfile.TemporaryDirectory(prefix="lr-agent-build-") as tmp:
        classes_dir = Path(tmp) / "classes"
        classes_dir.mkdir()
        cmd = [str(javac), "-J-Duser.language=en", "--release", "17", "-encoding", "UTF-8", "-d", str(classes_dir)]
        cmd.extend(str(p) for p in sources)
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=NO_WINDOW,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Java Agent 编译失败:\n{proc.stderr or proc.stdout}")
        cp = os.environ.get("STUDIO_MC_CP")
        if cp:
            capture = sorted((ROOT / "java-agent" / "capture").rglob("*.java"))
            subprocess.run([str(javac), "--release", "25", "-proc:none", "-encoding", "UTF-8",
                            "-cp", cp, "-d", str(classes_dir), *map(str, capture)], check=True)
            early = os.environ.get("STUDIO_EARLY_CP")
            if not early:
                raise RuntimeError("请同时指定 STUDIO_EARLY_CP（26.1）与 STUDIO_MC_CP（26.4.1）")
            src = Path(tmp) / "early"
            src.mkdir()
            for path in capture:
                (src/path.name).write_text(path.read_text("utf8").replace(
                    "package studio;", "package studio.early;", 1), encoding="utf8")
            subprocess.run([str(javac), "--release", "25", "-proc:none", "-encoding", "UTF-8",
                            "-cp", early, "-d", str(classes_dir), *map(str, sorted(src.glob("*.java")))], check=True)
        elif OUT_JAR.is_file():
            # Building the Java 17 compatibility core alone preserves the packaged extension.
            with zipfile.ZipFile(OUT_JAR) as old:
                for name in old.namelist():
                    if re.fullmatch(r"studio/(?:early/)?[A-Za-z0-9_$]+[.]class", name):
                        old.extract(name, classes_dir)
        if not (classes_dir / "studio" / "Capture.class").exists():
            print("缺少 STUDIO_MC_CP，仅编译基础 Agent，不含在线采集。", file=sys.stderr)
        OUT_JAR.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(OUT_JAR, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("META-INF/MANIFEST.MF", MANIFEST)
            for cls_file in sorted(classes_dir.rglob("*.class")):
                arc = cls_file.relative_to(classes_dir).as_posix()
                zf.write(cls_file, arc)
    return OUT_JAR


if __name__ == "__main__":
    jar = build_agent()
    print(f"已生成 {jar} ({jar.stat().st_size} bytes)，javac={find_build_javac()}")
