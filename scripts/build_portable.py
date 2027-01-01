"""Build a Python 3.11+ zipapp without shipping a Python or Java runtime."""

import argparse
import hashlib
import io
from pathlib import Path
import re
import sys
import tempfile
import zipapp
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
# Explicit allowlist. Never copy a user directory, local config or arbitrary Python files.
MODULES = """
__init__ account agent_bridge agent_executor appearance build_versions capture catalog
contents deploy design fieldbook impact java_remote mcc mcc_ea mobile_process nbt packet_ids
planner player player_wire processes remote_capture runtime schematic service snapshot_ids
snbt_reader studio transport via via_helper via_store web world_copy world_filter writer
""".split()
ASSETS = """
index.html appearance.css style.css app.js appearance.js capture.js deploy.js
design.js fieldbook.js fieldbook.css impact.js studio.js island.json island.litematic
""".split()
AGENT = "restorer/data/restorer-agent.jar"
FILES = (
    "android/assets/mobile.css", "android/assets/navigation.js",
    "app.py", AGENT, "COMPONENTS.md", "requirements.txt",
    *(f"restorer/{name}.py" for name in MODULES),
    *(f"static/{name}" for name in ASSETS),
)
NOTICE = """Restorer Studio · Python 单文件版

使用 Python 3.11 或更新版本运行本文件，可追加 --no-browser --port 0。
启动后访问终端显示的本机地址，完成编辑后先导出，按 Ctrl+C 退出。
示例、离线编辑、存档影响分析和写入副本仅需 Python 标准库。
启动时会尝试同步 Java 版本目录，断网回退到内置目录。
加 --mobile 使用手机浏览器布局。此版不含 Android 原生配对和后台服务。
本包包含桌面源码、工作台资源、示例和原项目的未配对 Agent JAR。
JAR 在运行期间临时解出。请勿将该临时路径保留为启动器永久参数。
可选的进程检测需要 psutil，部分在线功能需要 cryptography 或 Java。
本包未附带 Python、Java、Android 运行时、ViaProxy、MCC 或游戏客户端。
可选依赖版本见 requirements.txt，项目各发行形式的组件来源见 COMPONENTS.md。
Restorer Studio 与 Mojang、Microsoft 无官方隶属关系。
"""

# The app expects real paths for its static assets and Java agent. Only unpack the
# manifest's own relative names. Never follow names or permissions from ZIP records.
LAUNCHER = '''import sys
if sys.version_info < (3, 11):
    raise SystemExit("Restorer Studio requires Python 3.11+")

import hashlib
from pathlib import Path
import signal
import tempfile
from zipfile import ZipFile

FILES = __FILE_TABLE__
sys.dont_write_bytecode = True
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(errors="replace")

with tempfile.TemporaryDirectory(prefix="restorer-studio-") as folder:
    base = Path(folder)
    with ZipFile(sys.argv[0]) as archive:
        if sorted(archive.namelist()) != sorted([*FILES, "__main__.py"]):
            raise SystemExit("Unexpected portable package contents")
        for name, (length, checksum) in FILES.items():
            info = archive.getinfo(name)
            if info.file_size != length:
                raise SystemExit("Unexpected file size: " + name)
            data = archive.read(info)
            if hashlib.sha256(data).hexdigest() != checksum:
                raise SystemExit("Damaged file: " + name)
            target = base / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(data)
    sys.path.insert(0, str(base))
    import app
    if sys.platform != "win32":
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    raise SystemExit(app.main())
'''


def check_agent(data):
    """Reject launcher-specific exports and unexpected resources inside the JAR."""
    with ZipFile(io.BytesIO(data)) as jar:
        names = jar.namelist()
        required = {
            "META-INF/MANIFEST.MF", "io/litematica/agent/RestorerAgent.class",
            "io/litematica/agent/AttachLauncher.class", "studio/Capture.class",
            "studio/early/Capture.class",
        }
        if not required.issubset(names) or len(set(names)) != len(names) or jar.testzip():
            raise ValueError("Agent JAR 不完整")
        for name in names:
            if name != "META-INF/MANIFEST.MF" and not re.fullmatch(
                r"(?:io/litematica/agent|studio(?:/early)?)/[A-Za-z0-9_$]+[.]class", name
            ):
                raise ValueError("Agent JAR 含配对信息或额外文件，停止打包")


def build(destination, root=ROOT):
    root = Path(root).resolve()
    destination = Path(destination)
    if destination.suffix.lower() != ".pyz" or destination.is_symlink():
        raise ValueError("请指定 .pyz 输出文件")
    files = {"NOTICE.txt": NOTICE.encode()}
    for name in FILES:
        path = root / name
        if path.resolve() != path or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"缺少文件或含符号链接：{name}")
        files[name] = path.read_bytes()
    check_agent(files[AGENT])
    table = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in files.items()}
    files["__main__.py"] = LAUNCHER.replace("__FILE_TABLE__", repr(table)).encode()
    # Fixed metadata makes repeated builds from the same tree byte-identical.
    source = io.BytesIO()
    with ZipFile(source, "w") as z:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o600 << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    source.seek(0)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        candidate = Path(work) / "app.pyz"
        zipapp.create_archive(source, candidate, interpreter="/usr/bin/env python3")
        with ZipFile(candidate) as package:
            if package.testzip():
                raise ValueError("打包校验失败")
        candidate.chmod(0o700)
        candidate.replace(destination)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="目标 .pyz 文件")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error("需要 Python 3.11 或更新版本")
    print(build(args.output))
