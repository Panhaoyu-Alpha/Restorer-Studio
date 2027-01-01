"""Local workbench with optional user-initiated model requests."""

from __future__ import annotations

import hmac
import secrets
import re
import threading
import time
import shutil
from .deploy import Site
from . import appearance, __version__
import json
import mimetypes
import traceback
from .agent_executor import activate_capture
from .agent_bridge import get_agent_jar_path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from .processes import ProcessDiscoveryError, find_minecraft_processes, read_latest_log
from .service import AppState
from .studio import studio
from .capture import Capture, clients, compare, stop_client, menu_action

STATIC_FILES = {
    "/static/appearance.css": "appearance.css",
    "/static/appearance.js": "appearance.js",
    "/static/fieldbook.js": "fieldbook.js",
    "/static/fieldbook.css": "fieldbook.css",
    "/static/design.js": "design.js",
    "/static/impact.js": "impact.js",
    "/static/deploy.js": "deploy.js",
    "/static/capture.js": "capture.js",
    "/static/island.json": "island.json",
    "/static/studio.js": "studio.js",
    "/static/style.css": "style.css",
    "/static/app.js": "app.js",
}


def make_server(
    host: str, port: int, token: str, static_dir: Path, mobile: bool = False, *, login_path=None
) -> ThreadingHTTPServer:
    handoff_lock = threading.Lock()
    handoff_code = browser_key = None
    expires = 0.0
    state = AppState()
    capture = Capture()
    site = Site(state, mobile, login_path=login_path)
    state.catalog = site.catalog
    site.helper = static_dir / "via_helper.py"

    class Handler(BaseHTTPRequestHandler):
        server_version = f"RestorerStudio/{__version__}"

        def parse_request(self):
            if not super().parse_request():
                return False
            allowed = {"127.0.0.1", "localhost", "[::1]"}
            if self.headers.get("Host", "").lower() not in allowed | {
                f"{h}:{self.server.server_port}" for h in allowed
            }:
                self.send_error(403)
                return False
            return True

        def log_message(self, fmt, *args):
            # Do not log request bodies or uploaded schematic data.
            if self.path.startswith(("/api/site/", "/api/schematic/upload?", "/api/merge?")):
                return
            print(f"[HTTP] {self.address_string()} - {fmt % args}")

        def do_GET(self):
            try:
                parsed = urlparse(self.path)
                if parsed.path == "/open" and mobile:
                    # No credentials in the page, URL path, cookies or HTTP logs.
                    self._bytes((static_dir / "android-recovery.html").read_bytes(),
                                "text/html; charset=utf-8",
                                {"X-Frame-Options": "DENY", "Cross-Origin-Opener-Policy": "same-origin",
                                 "Content-Security-Policy": "frame-ancestors 'none'; base-uri 'none'"})
                    return
                if parsed.path == "/":
                    key = self._authorize(token) if mobile else token
                    self._static_index(static_dir / "index.html", key)
                    return
                if parsed.path in STATIC_FILES:
                    self._static_file(static_dir / STATIC_FILES[parsed.path])
                    return
                if parsed.path != "/api/site/save":
                    self._authorize(token)
                if parsed.path in ("/api/site/save", "/api/site/download"):
                    if parsed.path == "/api/site/save":
                        f, size = site.redeem(
                            parse_qs(parsed.query).get("ticket", [""])[0]
                        )
                    else:
                        f, size = site.download(
                            parse_qs(parsed.query).get("job", [""])[0]
                        )
                    with f:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Length", str(size))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header(
                            "Content-Disposition",
                            'attachment; filename="Restorer-world.zip"',
                        )
                        self.end_headers()
                        shutil.copyfileobj(f, self.wfile, 256 * 1024)
                elif parsed.path == "/api/site/versions":
                    self._json(site.catalog.view())
                elif parsed.path == "/api/health":
                    self._json(
                        {
                            "ok": True,
                            "schematic_loaded": state.schematic is not None,
                            "plan_ready": state.plan is not None,
                        }
                    )
                elif parsed.path == "/api/processes":
                    show_all = parse_qs(parsed.query).get("all", ["0"])[0] == "1"
                    processes = find_minecraft_processes(include_all_java=show_all)
                    self._json({"processes": [p.to_dict() for p in processes]})
                elif parsed.path.startswith("/api/processes/") and parsed.path.endswith(
                    "/log"
                ):
                    pid = int(parsed.path.split("/")[3])
                    process = next(
                        (p for p in find_minecraft_processes(True) if p.pid == pid),
                        None,
                    )
                    if process is None:
                        raise ProcessDiscoveryError("进程不存在或不可访问")
                    self._json({"lines": read_latest_log(process)})
                elif parsed.path == "/api/workspace":
                    self._json(state.workspace())
                elif parsed.path == "/api/status":
                    self._json(state.status())
                elif parsed.path == "/api/preview":
                    y = int(parse_qs(parsed.query).get("y", ["0"])[0])
                    self._json(state.preview(y, self.headers.get("X-Workspace-Revision")))
                elif parsed.path == "/api/export":
                    filename, content = state.export_function(self.headers.get("X-Workspace-Revision"))
                    self._bytes(
                        content.encode("utf-8"),
                        "text/plain; charset=utf-8",
                        {
                            "Content-Disposition": f"attachment; filename=build.mcfunction; filename*=UTF-8''{quote(filename)}"
                        },
                    )
                else:
                    self._json({"error": "接口不存在"}, 404)
            except Exception as exc:
                self._handle_error(exc)

        def do_POST(self):
            try:
                parsed = urlparse(self.path)
                if parsed.path == "/open" and mobile:
                    # A valid launch grants access to the same document and jobs,
                    # never to the native bridge or its independent API token.
                    if self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
                        self._json({"error": "只允许本机打开"}, 403)
                        return
                    key = self.server.redeem_browser_ticket(self.headers.get("X-Restorer-Launch", ""))
                    if not key:
                        self._json({"error": "请从应用重新打开"}, 403)
                        return
                    self._static_index(static_dir / "index.html", key)
                    return
                self._authorize(token)
                revision = self.headers.get("X-Workspace-Revision")
                if parsed.path == "/api/appearance":
                    self._json(appearance.save(prefs_file, self._json_body()))
                    return
                if parsed.path == "/api/site/versions":
                    site.catalog.start()
                    self._json(site.catalog.view())
                    return
                if parsed.path == "/api/account":
                    request = self._json_body()
                    with site.lock:
                        if request.get("op") != "status":
                            site.idle()
                            site.pending = None
                        result = site.account.action(request)
                    self._json(result)
                    return
                if parsed.path == "/api/site/upload":
                    self._json(
                        site.upload(
                            self.rfile, self._content_length(1024 * 1024 * 1024)
                        )
                    )
                    return
                if parsed.path == "/api/site":
                    self._json(site.request(self._json_body()))
                    return
                if parsed.path == "/api/schematic/upload":
                    length = self._content_length(256 * 1024 * 1024)
                    name = parse_qs(parsed.query).get("name", ["投影.litematic"])[0]
                    data = self.rfile.read(length)
                    self._json(state.load_bytes(data, name, revision))
                    return
                if parsed.path == "/api/merge":
                    args = parse_qs(parsed.query)
                    pos = [int(n) for n in args.get("center", [""])[0].split(",")]
                    data = self.rfile.read(self._content_length(256 * 1024 * 1024))
                    self._json(
                        studio(
                            state,
                            dict(
                                id=args.get("id", [""])[0],
                                op="merge",
                                a=pos,
                                b=pos,
                                rotation=int(args.get("rotation", ["0"])[0]),
                                file=data,
                            ),
                        )
                    )
                    return
                payload = self._json_body()
                if parsed.path == "/api/design":
                    from . import design
                    self._json(design.request(state,payload))
                elif parsed.path == "/api/capture":
                    op = payload.get("op")
                    if op == "download":
                        self._bytes(
                            capture.download(payload.get("id")),
                            "application/octet-stream",
                        )
                    elif op == "compare":
                        self._json(
                            compare(
                                capture,
                                payload.get("id"),
                                state,
                                payload.get("plan_id"),
                            )
                        )
                    elif op == "launch":
                        jar = get_agent_jar_path().resolve()
                        self._json({"argument": f'"-javaagent:{jar}=studio"'})
                    elif op == "connect":
                        pid = int(payload.get("pid") or 0)
                        if not any(
                            p.pid == pid and p.likely_minecraft
                            for p in find_minecraft_processes()
                        ):
                            raise ValueError("请刷新进程并选择运行中的 Minecraft")
                        with state._lock:
                            state._ensure_not_building()
                        self._json(
                            activate_capture(
                                pid, str(payload.get("jdk_path") or "")[:1024]
                            )
                        )
                    elif op == "menu":
                        self._json(menu_action(payload))
                    elif op == "stop":
                        self._json(stop_client(payload))
                    elif op == "clients":
                        self._json({"clients": clients()})
                    elif op == "start":
                        snapshot = None
                        if mobile and payload.get("source") == "disk":
                            payload["world"] = str(static_dir.parent / "world")
                            if "snapshot" in payload:
                                key = payload["snapshot"]
                                if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
                                    raise ValueError("采集来源已失效，请重新选择世界")
                                root = static_dir.parent / "snapshots"
                                pending = root / key
                                snapshot = root / ("reading-" + key)
                                try:
                                    if not pending.is_dir() or pending.is_symlink():
                                        raise ValueError("选区副本已失效，请重新开始采集")
                                    pending.rename(snapshot)
                                except OSError:
                                    raise ValueError("选区副本不可用，请重新开始采集") from None
                                payload["world"] = str(snapshot)
                        try:
                            reply = capture.start(payload, state, transient=snapshot is not None)
                        except Exception:
                            if snapshot is not None:
                                shutil.rmtree(snapshot, ignore_errors=True)
                            raise
                        self._json(reply)
                    elif op == "status":
                        self._json(capture.status())
                    elif op == "cancel":
                        self._json(capture.cancel())
                    else:
                        raise ValueError("未知采集操作")
                elif parsed.path == "/api/demo":
                    self._json(
                        state.load_bytes(
                            (static_dir / "island.litematic").read_bytes(),
                            "island.litematic", revision,
                        )
                    )
                elif parsed.path == "/api/studio":
                    result = studio(state, payload)
                    if isinstance(result, bytes):
                        self._bytes(result, "application/octet-stream")
                    else:
                        self._json(result)
                elif parsed.path == "/api/schematic/path":
                    if mobile:
                        raise ValueError("请通过系统选择文件")
                    self._json(state.load_path(str(payload.get("path", "")), revision))
                elif parsed.path == "/api/plan":
                    self._json(state.make_plan(payload))
                elif parsed.path == "/api/build/start":
                    self._json(state.start_build(payload))
                elif parsed.path == "/api/build/pause":
                    self._json(state.pause())
                elif parsed.path == "/api/build/resume":
                    self._json(state.resume())
                elif parsed.path == "/api/build/stop":
                    self._json(state.stop())
                elif parsed.path == "/api/agent/test":
                    self._json(state.test_agent(payload))
                else:
                    self._json({"error": "接口不存在"}, 404)
            except Exception as exc:
                self._handle_error(exc)

        def _authorize(self, expected: str) -> str:
            supplied = self.headers.get("X-Restorer-Token", "")
            if supplied.isascii():
                if hmac.compare_digest(supplied, expected):
                    return supplied
                if mobile:
                    with handoff_lock:
                        if browser_key and hmac.compare_digest(supplied, browser_key):
                            return supplied
            self._json({"error": "访问令牌无效"}, 403)
            raise PermissionError("访问令牌无效")

        def _content_length(self, maximum: int) -> int:
            raw = self.headers.get("Content-Length")
            if raw is None:
                raise ValueError("请求缺少 Content-Length")
            length = int(raw)
            if length < 0 or length > maximum:
                raise ValueError("请求内容超过大小限制")
            return length

        def _json_body(self) -> dict:
            length = self._content_length(1024 * 1024)
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(data, dict):
                raise ValueError("JSON 请求必须是对象")
            return data

        def _static_index(self, path: Path, app_token: str) -> None:
            content = path.read_text(encoding="utf-8").replace(
                "__APP_TOKEN__", app_token
            )
            content = content.replace("__APPEARANCE__", json.dumps(appearance.read(prefs_file)))
            # Supply the usable catalogue with the page, even if a subsequent
            # refresh fails or the local WebView suspends the request.
            versions = json.dumps(site.catalog.view(), separators=(",", ":")).replace("<", "\\u003c")
            content = content.replace("__JAVA_CATALOG__", versions)
            content = content.replace("__HAS_WORKSPACE__", "yes" if state.schematic is not None else "no")
            self._bytes(content.encode("utf-8"), "text/html; charset=utf-8")

        def _static_file(self, path: Path) -> None:
            content_type = (
                mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            )
            self._bytes(
                path.read_bytes(),
                content_type
                + (
                    "; charset=utf-8"
                    if content_type.startswith("text/") or "javascript" in content_type
                    else ""
                ),
            )

        def _json(self, data, status: int = 200) -> None:
            self._bytes(
                json.dumps(data, ensure_ascii=False).encode(
                    "utf-8", "backslashreplace"
                ),
                "application/json; charset=utf-8",
                status=status,
            )

        def _bytes(
            self,
            data: bytes,
            content_type: str,
            headers: dict | None = None,
            status: int = 200,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def _handle_error(self, exc: Exception) -> None:
            if isinstance(exc, PermissionError):
                return
            if isinstance(
                exc,
                (
                    ValueError,
                    RuntimeError,
                    ConnectionError,
                    OSError,
                    json.JSONDecodeError,
                ),
            ):
                self._json({"error": str(exc)}, 400)
            else:
                traceback.print_exc()
                self._json({"error": "软件内部错误，请查看启动窗口"}, 500)

    class StudioServer(ThreadingHTTPServer):
        def issue_browser_ticket(self):
            nonlocal handoff_code, expires
            if not mobile or self.server_address[0] != "127.0.0.1":
                raise RuntimeError("仅限 Android 本机工作台")
            with handoff_lock:
                handoff_code = secrets.token_hex(32)
                expires = time.monotonic() + 90
                return handoff_code

        def redeem_browser_ticket(self, code):
            nonlocal handoff_code, browser_key
            with handoff_lock:
                if not handoff_code or time.monotonic() >= expires:
                    handoff_code = None
                    return None
                if not code.isascii() or not hmac.compare_digest(code, handoff_code):
                    return None
                handoff_code = None
                browser_key = secrets.token_hex(32)
                return browser_key

        def authorization_pending(self) -> bool:
            """Only a boolean crosses into the Android service. No HTTP endpoint."""
            with site.lock:
                via_waiting = (
                    site.status.get("state") == "running"
                    and not site.stop.is_set()
                    and site.status.get("phase") in ("via_start", "via_code", "via_profile")
                )
            return via_waiting or site.account.snapshot()["stage"] in ("code", "waiting")

        def server_close(self):
            with site.lock:
                site.stop.set()
                site.via_login.release()
                worker = site.worker
            if worker and worker.is_alive():
                worker.join(8)
            super().server_close()

    server = StudioServer((host, port), Handler)
    server.daemon_threads = True
    server.app_state = state
    base = static_dir.parent if mobile else Path.home() / ".restorer"
    prefs_file = base / "appearance.json"
    site.catalog.load(base / "java-versions.json")
    server.catalog = site.catalog
    site.catalog.start()
    return server
