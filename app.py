from __future__ import annotations

import argparse
import errno
import secrets
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

from restorer.via_store import desktop_path
from restorer.web import STATIC_FILES, make_server


def open_workbench(port, token, static):
    """Respect an explicit --port. Only retry an occupied default port."""
    try:
        return make_server("127.0.0.1", 8765 if port is None else port, token, static, login_path=desktop_path())
    except OSError as exc:
        if port is not None or exc.errno not in (errno.EADDRINUSE, 10048):
            raise
        print("默认端口 8765 已被占用，改用系统分配的本机端口。")
        return make_server("127.0.0.1", 0, token, static, login_path=desktop_path())


def mobile_browser_assets(root: Path, output: Path) -> Path:
    """Share Android navigation without loading any of the native bridge code."""
    static = root / "static"
    extras = root / "android" / "assets"
    output.mkdir(parents=True, exist_ok=True)
    for name in {*STATIC_FILES.values(), "island.litematic"}:
        (output / name).write_bytes((static / name).read_bytes())
    page = (static / "index.html").read_text(encoding="utf-8")
    page = page.replace("<body data-resume=", '<body class="android portable" data-resume=')
    page = page.replace("JAVA EDITION   /   DESKTOP", "JAVA EDITION   /   MOBILE WEB")
    page = page.replace('<a href="#execute-section">游戏连接</a>',
                        '<a href="#site-player" id="mobile-login">测试登录</a>')
    (output / "index.html").write_text(page, encoding="utf-8")
    for file, extra in (("style.css", "mobile.css"), ("capture.js", "navigation.js")):
        with (output / file).open("ab") as stream:
            stream.write(b"\n" + (extras / extra).read_bytes())
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description="Restorer Studio - 本地投影建筑还原工具")
    parser.add_argument("--port", type=int, default=None, help="本地端口，默认 8765；0 表示自动选择")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--mobile", action="store_true", help="在本机浏览器使用手机布局，无需 Android 原生宿主")
    args = parser.parse_args()
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error("端口必须在 0～65535 之间")

    root = Path(__file__).resolve().parent
    if args.mobile:
        with tempfile.TemporaryDirectory(prefix="restorer-ui-") as tmp:
            return serve(args, mobile_browser_assets(root, Path(tmp)))
    return serve(args, root / "static")


def serve(args: argparse.Namespace, assets: Path) -> int:
    token = secrets.token_urlsafe(32)
    try:
        server = open_workbench(args.port, token, assets)
    except OSError as exc:
        print(f"无法启动本地服务：{exc}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{server.server_port}/"
    print("=" * 64)
    print("Restorer Studio 已启动（仅监听本机）")
    print(f"打开地址：{url}", flush=True)
    print("存档副本和 RCON 建造可免启动游戏。任务结束并保存结果后，按 Ctrl+C 退出。")
    print("=" * 64)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
