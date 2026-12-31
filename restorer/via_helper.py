"""ViaProxy CLI driver. Also exported to Termux with a single local pairing."""

import contextlib, hashlib, json, sys, os, re, shutil, socket, subprocess, tempfile, threading, time, urllib.request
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
                raise LoginError("integrity")

    if path.exists():
        try:
            verify(path)
            return path
        except LoginError:
            # The cache is app-private on Android. Replace a broken file only
            # after the new download passes the pinned digest.
            report("ViaProxy 缓存校验失败，正在重新下载")
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        tmp = Path(d) / "proxy.jar"
        try:
            report("从 GitHub 下载 ViaProxy 3.5.1")
            with urllib.request.urlopen(URL, timeout=25) as response, tmp.open(
                "wb"
            ) as out:
                if not response.url.startswith("https://"):
                    raise LoginError("download")
                while chunk := response.read(262144):
                    out.write(chunk)
                    if out.tell() > 90 * 1024**2:
                        raise LoginError("integrity")
                    report(f"下载 ViaProxy · {out.tell()/1048576:.1f} MiB")
        except OSError:
            raise LoginError("download") from None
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


# MinecraftAuth documents a 5-minute default. ViaProxy doesn't expose expires_in
# in its console prompt. This window controls the prompt only, never the outcome.
PROMPT_SECONDS = 300
HANDOFF_SECONDS = 90
START_SECONDS = 60
REQUEST_SECONDS = 90

# Only fixed messages/identifiers cross the process boundary. In particular, do
# not log, display or serialize a JVM line, which can contain an OAuth response.
ERRORS = {
    "expired": "微软报告本次设备码已过期，请关闭旧页面后重新取码",
    "declined": "微软授权已被拒绝，请核对你选择的账号和授权请求",
    "invalid": "微软未识别本次设备码，请关闭旧页面，使用本次任务的新码",
    "timeout": "ViaProxy 等待授权超时，未取得 Java 版角色，请重新取码",
    "handoff": "仍未收到 ViaProxy 的角色确认，请检查网络和 Java 版档案后重试",
    "xbox": "Xbox 登录未完成，请检查 Xbox 档案、家庭设置和多人游戏权限",
    "profile": "无法读取 Minecraft Java 版角色，请核对游戏许可和 Java 版档案",
    "network": "ViaProxy 无法连接登录服务，请检查网络、系统时间与证书",
    "service": "ViaProxy 未能完成账号验证。若微软页面已成功，请检查网络、Xbox 档案和 Java 版许可",
    "route": "ViaProxy 返回了未识别的验证地址，已停止，请核对组件版本",
    "code": "ViaProxy 链接和设备码不一致，请重新授权",
    "identity": "登录角色与预览不符，请核对本人 Java 版角色名",
    "changed": "本机已保存的 ViaProxy 登录发生变化，请重新核对角色和预览",
    "restore": "ViaProxy 未能恢复已验证的角色，请重新测试登录",
    "save": "ViaProxy 未能保留本次登录，请检查可用空间后重新测试",
    "start": "ViaProxy 未能启动，请检查 Java 运行时与本机端口",
    "request": "ViaProxy 未能取得设备码，请检查网络和系统时间",
    "exit": "ViaProxy 在确认角色前退出，请检查 Java 运行时并保持应用在前台",
    "pair": "ViaProxy 配对中断，请检查 Termux 进程并重新配对",
    "component": "ViaProxy 组件不可用，请检查 Java、下载和本机存储空间",
    "download": "无法从 GitHub 下载 ViaProxy 3.5.1，请检查网络后重试",
    "integrity": "ViaProxy 3.5.1 下载校验失败，组件未运行，请检查网络后重试",
    "runtime": "未发现 Java 运行时，请解压完整发行包，或在 Termux 安装 OpenJDK",
    "pair_expired": "本机配对已过期，请重新配对",
}


class LoginError(ValueError):
    def __init__(self, kind):
        self.kind = kind
        super().__init__(ERRORS[kind])


def failure_kind(line, *, after_error=False):
    """Distinguish terminal replies from progress messages and account names."""
    if "authorization_pending" in line or "slow_down" in line:
        return None
    if re.search(r"\b(?:expired_token|code_expired)\b", line):
        return "expired"
    if re.search(r"\b(?:authorization_declined|access_denied)\b", line):
        return "declined"
    if re.search(r"\b(?:bad_verification_code|invalid_device_code)\b", line):
        return "invalid"
    if "authentication process timed out" in line or "device code timed out" in line:
        return "timeout"

    # Successful intermediate messages can also mention Xbox and Minecraft.
    # Only attribute a service stage when there is independent failure evidence.
    if not after_error and not re.search(
        r"exception|\b(?:error|failed|failure|denied|cannot|unable|4\d\d|5\d\d)\b|"
        r"does not own|connection (?:refused|reset)|timed out|invalid_(?:grant|client)", line
    ):
        return None
    for kind, markers in (
        ("network", ("unknownhostexception", "connectexception", "sockettimeoutexception",
                     "sslhandshakeexception", "pkix path building failed", "connection reset",
                     "connection refused", "read timed out", "connect timed out")),
        ("xbox", ("xsts", "xbox live", "xboxlive", "xblrequestexception", "xerr")),
        ("profile", ("minecraft profile", "minecraft:java", "minecraft/profile",
                     "minecraftprofile", "minecraft entitlement", "does not own minecraft")),
        ("service", ("error occurred while trying to authenticate", "authentication failed",
                     "failed to authenticate", "invalid_grant", "invalid_client")),
    ):
        if any(marker in line for marker in markers):
            return kind
    return None


def watch(proc, events):
    """Single writer of sanitized console observations. Never publish raw output."""
    direct = None
    try:
        for raw in iter(proc.stdout.readline, b""):
            if "name" in events:
                # Continue draining the pipe during the build.
                continue
            line = re.sub(r"\x1b\[[0-9;]*m", "", raw.decode("utf8", "replace")).strip()
            if events.get("restore"):
                if any(x in line for x in ("Failed to load an account", "Failed to load save accountsV4",
                                           "Failed to initialize SaveManager")):
                    events.update(failed=True, kind="restore")
                    continue
            if "Binding proxy server to 127.0.0.1:" in line and not events.get("started"):
                proc.stdin.write(b"account select 0\n" if events.get("restore") else b"account add microsoft\n")
                proc.stdin.flush()
                events["started"] = True
            if "Failed to bind" in line or (not events.get("started") and (
                "Failed to deserialize" in line or "ClassCastException" in line
            )):
                events.update(failed=True, kind="start")
                continue

            # A generic error may be followed by a more precise exception or
            # 'No accounts to select'. Never replace the actual cause with that.
            lower = line.lower()
            console = re.search(r"\bConsole-Handler/(INFO|WARN|ERROR)\b", line)
            if console or events.get("failed") or (
                events.get("code") and "minecraftauth" in lower and "exception" in lower
            ):
                if console and re.search(r"\b[a-zA-Z0-9_]{3,16} \(Microsoft\)", line):
                    # A Java player can actually be called "expired_token".
                    kind = None
                else:
                    kind = failure_kind(lower, after_error=events.get("failed", False))
                if kind and (not events.get("failed") or events.get("kind") == "service"):
                    events.update(failed=True, kind=kind)
            if events.get("failed") or not console or console[1] != "INFO":
                continue

            if "login with your microsoft account" in lower:
                direct = verification(line)
                if direct is None:
                    events.update(failed=True, kind="route")
                    continue
            code = re.search(r"please enter the code: ([A-Z0-9-]{6,16})\.$", line)
            if code:
                if (direct and direct[1] and direct[1] != code[1]) or (
                    events.get("code") and events["code"] != code[1]
                ):
                    events.update(failed=True, kind="code")
                    continue
                if direct:
                    events["route"] = direct[0]
                events["code"] = code[1]
                continue
            if "code" not in events and not events.get("restore"):
                continue
            selected = re.search(r"Selected account 0: ([a-zA-Z0-9_]{3,16}) \(Microsoft\)\.?$", line)
            if selected:
                events["name"] = selected[1]
            elif "no accounts" in lower or "no saved accounts" in lower:
                if events.get("restore"):
                    events.update(failed=True, kind="restore")
                    continue
                events["empty"] = events.get("empty", 0) + 1
            elif re.search(r"\b(?:added (?:a |the |new )?account|account (?:was )?added|"
                           r"successfully (?:logged in|authenticated))\b", lower) or (
                re.search(r"\b[a-zA-Z0-9_]{3,16} \(Microsoft\)", line)
            ):
                # An account-add acknowledgement or the response to a read-only
                # 'account list' is sufficient to attempt selection. Only the
                # explicit 'Selected account 0' reply can authorize a connection.
                events["available"] = True
    except (ValueError, OSError):
        if not events.get("failed"):
            events.update(failed=True, kind="exit")


def wait_for_account(proc, events, report):
    """Drive one login, with at most one outstanding read-only list request."""
    deadline = time.monotonic() + START_SECONDS
    bound = issued = selected = False
    empty = retry_at = 0
    next_list = pending_error = None
    while True:
        now = time.monotonic()
        state = events.copy()
        if state.get("failed"):
            kind = state["kind"]
            # Give a trailing exception a chance to refine the generic message.
            if pending_error is None:
                pending_error = now
            if kind != "service" or now - pending_error >= 0.5:
                raise LoginError(kind)
            report("正在核对 ViaProxy 登录结果", phase="via_profile")
            time.sleep(0.1)
            continue
        if proc.poll() is not None:
            raise LoginError("exit")
        if state.get("name") and state.get("started") and (state.get("code") or state.get("restore")):
            return state["name"]
        if state.get("restore"):
            if now >= deadline:
                raise LoginError("restore" if state.get("started") else "start")
            report("正在复用登录，核对 Java 版角色", phase="via_profile")
            time.sleep(0.2)
            continue
        if not bound and state.get("started"):
            bound = True
            deadline = now + REQUEST_SECONDS
        if not issued and state.get("code"):
            issued = True
            prompt_end = now + PROMPT_SECONDS
            deadline = prompt_end + HANDOFF_SECONDS
            next_list = now + 2
        if now >= deadline:
            raise LoginError("handoff" if issued else "request" if bound else "start")

        command = None
        if state.get("empty", 0) != empty:
            empty = state["empty"]
            # Account visibility can lag behind add. Only probe again after
            # a response, never fill a blocking CLI's stdin with queued commands.
            next_list = retry_at = now + 3
            selected = False
        if state.get("available") and not selected and now >= retry_at:
            command = b"account select 0\n"
            selected = True
            next_list = None
        elif not state.get("available") and next_list is not None and now >= next_list:
            command = b"account list\n"
            next_list = None
        if command:
            try:
                proc.stdin.write(command)
                proc.stdin.flush()
            except (OSError, ValueError):
                raise LoginError("exit") from None

        if not issued:
            report("等待 ViaProxy 发起登录")
        elif state.get("available") or now >= prompt_end:
            report("正在等待 ViaProxy 确认 Java 版角色，请勿重复授权", phase="via_profile")
        else:
            report("请在微软官方页面确认 ViaProxy 登录", state["code"], state.get("route", "link"))
        time.sleep(0.2)


def check_profile(raw, name, error):
    """Only trust our pinned CLI's single Microsoft profile. Never expose its contents."""
    try:
        records = json.loads(raw)["accountsV4"]
        if (len(raw) <= 2**20 and isinstance(records, list) and len(records) == 1
                and records[0]["accountType"] == "net.raphimc.viaproxy.saves.impl.accounts.MicrosoftAccount"
                and re.fullmatch(r"[a-zA-Z0-9_]{3,16}", records[0]["minecraftProfile"]["name"])
                and (name is None or records[0]["minecraftProfile"]["name"].lower() == name.lower())):
            return records[0]["minecraftProfile"]["name"]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    raise LoginError(error)


def capture_profile(path, name, profile):
    try:
        with path.open("rb") as stream:
            raw = stream.read(2**20 + 1)
    except OSError:
        raise LoginError("save") from None
    if len(raw) > 2**20:
        raise LoginError("save")
    check_profile(raw, name, "save")
    profile[:] = raw


@contextlib.contextmanager
def session(host, game, version, name, report, profile=None):
    # None = external helper. Empty buffer = new local login. Nonempty =
    # restore in a new private work directory, with a fresh backend address.
    restore = bool(profile)
    java = "java" if mobile_root else None
    if not java and __package__:
        from .runtime import bundled
        exe = bundled()
        if exe:
            java = str(exe)
    java = java or shutil.which("java")
    if not java:
        raise LoginError("runtime")
    path = jar(report)
    report("正在启动 ViaProxy，复用已验证的角色" if restore else "启动 ViaProxy，等待 Microsoft 授权")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="restorer-via-") as tmp:
        save = Path(tmp) / "saves.json"
        if restore:
            check_profile(profile, name, "restore")
            with open(save, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
                file.write(profile)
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
        launcher = subprocess.Popen
        if mobile_root:
            from .mobile_process import AndroidProcess
            launcher = AndroidProcess
        elif os.path.isabs(java):
            env["JAVA_HOME"] = str(Path(java).resolve().parent.parent)
        try:
            proc = launcher(
                arguments(java, path, port, host, game),
                env=env,
                cwd=tmp,
                stdin=-1,
                stdout=-1,
                stderr=-2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, ValueError):
            raise LoginError("start") from None
        events = {"restore": restore}
        thread = threading.Thread(target=watch, args=(proc, events), daemon=True)
        thread.start()
        try:
            actual = wait_for_account(proc, events, report)
            if actual.lower() != name.lower():
                raise LoginError("identity")
            for attempt in range(40):
                report("已核对 Java 版角色，正在检查本机代理", phase="via_profile")
                if proc.poll() is not None or events.get("failed"):
                    raise LoginError("exit")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise LoginError("start")
            if profile is not None and not restore:
                capture_profile(save, actual, profile)
            try:
                yield port, actual
            finally:
                if profile is not None:
                    # ViaProxy can refresh a token before a later game disconnect.
                    # A missing refresh must not replace a valid saved login.
                    try:
                        capture_profile(save, actual, profile)
                    except LoginError:
                        pass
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

        def report(msg, code="", route="link", phase=None):
            if phase == "via_profile":
                control.sendall(b"PROFILE\n")
            else:
                prompt = code + " " + route if code else ""
                control.sendall(("WAIT " + prompt + "\n").encode())
            if reader.readline(32) != b"OK\n":
                raise ValueError("配对结束")

        try:
            print("请回到 Restorer 查看微软登录提示，并保持此进程运行。")
            with session(host, game, version, name, report) as (local, actual):
                control.sendall(f"READY {local} {actual}\n".encode())
                control.settimeout(12)
                while reader.readline(16) == b"PING\n":
                    control.sendall(b"OK\n")
        except LoginError as exc:
            with contextlib.suppress(OSError):
                control.sendall(("ERROR " + exc.kind + "\n").encode())
            print(str(exc))
            raise SystemExit(1)
        except Exception:
            print("ViaProxy 进程或配对已结束，请在 Restorer 检查任务进度")
            raise SystemExit(1)
