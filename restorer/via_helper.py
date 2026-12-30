"""ViaProxy CLI driver. Also exported to Termux with a single local pairing."""

import contextlib, hashlib, sys, os, re, shutil, socket, subprocess, tempfile, threading, time, urllib.request
from pathlib import Path

URL = (
    "https://github.com/ViaVersion/ViaProxy/releases/download/v3.5.1/ViaProxy-3.5.1.jar"
)
SHA = "d2e5a69bea90e3b5d9e1c8be182070f9af22b008d1ba2ddae998bd3961be660c"


mobile_root = None

# Pass only the matched route and user-facing code, never a console URL.
ROUTES = {
    "link": ("https://www.microsoft.com/link","https://microsoft.com/link"),
    "device": ("https://www.microsoft.com/devicelogin","https://microsoft.com/devicelogin"),
    "live": ("https://login.live.com/oauth20_remoteconnect.srf",),
}

def verification(line):
    match = re.search(r"(?<!\S)(https://[^\s]+)",line)
    if not match:return None
    url=match[1].rstrip(".,")
    base,_,query=url.partition("?")
    route=next((key for key,urls in ROUTES.items() if base.lower().rstrip("/") in urls),None)
    if not route:return None
    if query and not re.fullmatch(r"otc=[A-Z0-9-]{6,16}",query):return None
    return route,query[4:]



def jar(report):
    path = (mobile_root or Path.home()) / ".restorer" / "via" / "ViaProxy-3.5.1.jar"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    def verify(src):
        with src.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != SHA:
                raise ValueError("ViaProxy 3.5.1 校验失败，请核对或移除 " + str(path))

    if path.exists():
        verify(path)
    else:
        with tempfile.TemporaryDirectory(dir=path.parent) as d:
            tmp = Path(d) / "proxy.jar"
            try:
                report("从 GitHub 下载 ViaProxy 3.5.1")
                with urllib.request.urlopen(URL, timeout=25) as response, tmp.open(
                    "wb"
                ) as out:
                    if not response.url.startswith("https://"):
                        raise ValueError("需要 HTTPS")
                    while chunk := response.read(262144):
                        out.write(chunk)
                        if out.tell() > 90 * 1024**2:
                            raise ValueError("文件长度异常")
                        report(f"下载 ViaProxy · {out.tell()/1048576:.1f} MiB")
            except OSError:
                raise ValueError(
                    "下载失败。可从 ViaProxy 发布页手动保存 3.5.1 到 " + str(path)
                ) from None
            verify(tmp)
            tmp.replace(path)
    return path


def arguments(java, path, port, host, game):
    if ":" in host:
        host = "[" + host + "]"
    return [
        java,
        "-DskipUpdateCheck=true",
        "-Djava.awt.headless=true",
        "-jar",
        str(path),
        "cli",
        "--bind-address",
        f"127.0.0.1:{port}",
        "--backend-address",
        f"{host}:{game}",
        "--auth-method",
        "account",
    ]


def watch(proc, events):
    direct=None
    try:
        for raw in iter(proc.stdout.readline, b""):
            line = re.sub(r"\x1b\[[0-9;]*m", "", raw.decode("utf8", "replace")).strip()
            if (
                "Failed to deserialize" in line
                or "ClassCastException" in line
                or "Failed to bind" in line
            ):
                events["failed"] = True
            if "Binding proxy server to 127.0.0.1:" in line and not events.get(
                "started"
            ):
                events["started"] = True
                proc.stdin.write(b"account add microsoft\naccount select 0\n")
                proc.stdin.flush()
            if "name" in events or "Console-Handler/INFO" not in line:
                continue
            if "https://" in line and "login with your Microsoft account" in line:
                direct=verification(line)
                if direct is None:
                    events["failed"]=True
                    events["reason"]="ViaProxy 返回了未识别的验证地址，已停止。请核对组件版本"
                    return
            code = re.search(r"please enter the code: ([A-Z0-9-]{6,16})\.$", line)
            name = re.search(
                r"Selected account 0: ([a-zA-Z0-9_]{3,16}) \(Microsoft\)\.$", line
            )
            if code:
                if direct and direct[1] and direct[1]!=code[1]:
                    events["reason"]="ViaProxy 链接和设备代码不一致，请重新授权"
                    events["failed"]=True
                    return
                if direct:events["route"]=direct[0]
                events["code"] = code[1]
            if name:
                events["name"] = name[1]
                continue
            if any(
                k in line
                for k in (
                    "No accounts to select",
                    "authentication process timed out",
                    "expired_token",
                    "authorization_declined",
                    "error occurred while trying to authenticate",
                )
            ):
                events["reason"]="ViaProxy 授权已结束，请重新取码，核对账号、网络和游戏许可"
                events["failed"] = True
    except (ValueError, OSError):
        events["failed"] = True


@contextlib.contextmanager
def session(host, game, version, name, report):
    java = "java" if mobile_root else None
    if not java and __package__:
        from .runtime import bundled
        exe=bundled()
        if exe:java=str(exe)
    java = java or shutil.which("java")
    if not java:
        raise ValueError("未发现内置 Java，请解压完整发行包")
    path = jar(report)
    report("启动 ViaProxy，等待 Microsoft 授权")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="restorer-via-") as tmp:
        # ViaProxy CLI YAML-coerces 26.3/26.4 to floats. The file preserves strings.
        label = "26.1-26.1.2" if version in ("26.1", "26.1.1", "26.1.2") else version
        (Path(tmp) / "viaproxy.yml").write_text(
            f'frontend:\n  bind-address: "127.0.0.1:{port}"\nbackend:\n  version: "{label}"\n',
            encoding="utf8",
        )
        env = dict(os.environ, VP_RUN_DIR=tmp)
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        elif hasattr(sys, "_MEIPASS"):
            env.pop("LD_LIBRARY_PATH", None)
        launcher=subprocess.Popen
        if mobile_root:
            from .mobile_process import AndroidProcess
            launcher=AndroidProcess
        elif os.path.isabs(java):
            env["JAVA_HOME"]=str(Path(java).parent.parent)
        proc = launcher(
            arguments(java, path, port, host, game),
            env=env,
            cwd=tmp,
            stdin=-1,
            stdout=-1,
            stderr=-2,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        events = {}
        thread = threading.Thread(target=watch, args=(proc, events), daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 600
            issued=None
            while "name" not in events:
                if events.get("code") and issued is None:
                    issued=time.monotonic()
                    deadline=issued+600
                if proc.poll() is not None or events.get("failed"):
                    raise ValueError(
                        events.get("reason","ViaProxy 登录或启动失败，请检查内置 Java、网络与游戏许可")
                    )
                if time.monotonic() > deadline or (
                    not events.get("started") and time.monotonic() > deadline - 540
                ):
                    raise ValueError("ViaProxy 启动或授权超时")
                report(
                    (
                        "请在微软官方页面确认 ViaProxy 登录"
                        if events.get("code")
                        else "等待 ViaProxy 发起登录"
                    ),
                    events.get("code", ""),
                    events.get("route","link"),
                )
                time.sleep(0.25)
            if events["name"].lower() != name.lower():
                raise ValueError("登录角色与预览不符，未建造")
            for attempt in range(40):
                if proc.poll() is not None or events.get("failed"):
                    raise ValueError("本机 ViaProxy 启动失败")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise ValueError("ViaProxy 未绑定本机端口")
            report("角色已核对，正在通过本机 ViaProxy 连接")
            yield port, events["name"]
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            thread.join(2)
            proc.stdin.close()
            proc.stdout.close()


def phone(port, key, proof, host, game, version, name):
    """Run in Termux. Never forwards account files, access tokens or console logs."""
    with socket.create_connection(
        ("127.0.0.1", port), timeout=6
    ) as control, control.makefile("rb") as reader:
        control.sendall((key + "\n").encode())
        if reader.readline(100) != (proof + "\n").encode():
            raise ValueError("请重新配对")

        def report(msg, code="", route="link"):
            control.sendall(("WAIT " + code + (" "+route if code else "") + "\n").encode())
            if reader.readline(32) != b"OK\n":
                raise ValueError("配对结束")

        try:
            print("请回到 Restorer 查看微软登录提示，并保持此进程运行。")
            with session(host, game, version, name, report) as (local, actual):
                control.sendall(f"READY {local} {actual}\n".encode())
                control.settimeout(12)
                while reader.readline(16) == b"PING\n":
                    control.sendall(b"OK\n")
        except Exception as exc:
            print(str(exc))
            raise SystemExit(1)
