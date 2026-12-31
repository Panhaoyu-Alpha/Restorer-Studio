"""Use a verified, separate ViaProxy process with a short-lived per-job profile."""

import contextlib, hmac, re, secrets, socket, threading, time
from . import player, via_helper
from .via_helper import LoginError, PROMPT_SECONDS


@contextlib.contextmanager
def phone_session(site, params, report):
    key, proof = secrets.token_hex(32), secrets.token_hex(32)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.3)
        args = (listener.getsockname()[1], key, proof, *params)
        script = (
            site.helper.read_text(encoding="utf8") + "\nphone(*" + repr(args) + ")\n"
        )
        with site.lock:
            site.status.update(script=script, via=True)
        deadline = time.monotonic() + 600
        while True:
            report("请在本机 Termux 运行下方配对文件 · 10 分钟内有效")
            if time.monotonic() > deadline:
                raise LoginError("pair_expired")
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(5)
                if not hmac.compare_digest(stream.readline(100), (key + "\n").encode()):
                    continue
                listener.close()
                with site.lock:
                    site.status.pop("script", None)
                conn.sendall((proof + "\n").encode())
                conn.settimeout(35)
                while True:
                    line = stream.readline(100).decode("ascii", "replace").rstrip("\n")
                    if re.fullmatch(r"READY [0-9]{4,5} [A-Za-z0-9_]{3,16}", line):
                        break
                    if line == "PROFILE":
                        report("等待 ViaProxy 确认 Java 版角色", phase="via_profile")
                        conn.sendall(b"OK\n")
                        continue
                    if line.startswith("ERROR ") and line[6:] in via_helper.ERRORS:
                        raise LoginError(line[6:])
                    if not re.fullmatch(r"WAIT (?:[A-Z0-9-]{6,16}(?: (?:link|live|device))?)?", line):
                        raise LoginError("pair")
                    report(
                        (
                            "请在微软官方页面确认 ViaProxy 登录"
                            if line[5:]
                            else "正在准备 ViaProxy，请保持 Termux 运行"
                        ),
                        line[5:].partition(" ")[0],line[5:].partition(" ")[2] or "link",
                    )
                    conn.sendall(b"OK\n")
                _, port, name = line.split()
                if name.lower() != params[-1].lower() or not 1024 <= int(port) <= 65535:
                    raise LoginError("pair")
                report("已核对 Java 版角色", phase="via_profile")
                stop = threading.Event()

                def ping():
                    try:
                        while not stop.wait(2):
                            conn.sendall(b"PING\n")
                            if stream.readline(16) != b"OK\n":
                                break
                    except (OSError, ValueError):
                        pass

                thread = threading.Thread(target=ping, daemon=True)
                thread.start()
                try:
                    yield int(port), name
                finally:
                    stop.set()
                    try:
                        conn.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    thread.join(1)
                return


class Renew(Exception):
    """Abandon this pending login before connecting a player."""

def build(site, target, version, dim, plan, profile=None, verified=None):
    def report(msg, code="", route="link", phase=None):
        with site.lock:
            site.progress(0, 1, msg)
            if site.renew:
                site.renew = False
                raise Renew()
            if code:
                if code != site.status.get("device"):
                    site.issued = time.monotonic()
                site.status.update(phase="via_code", device=code, route=route, renewable=True)
            else:
                site.status["phase"] = phase or "via_start"
                for key in ("device", "route", "renewable"):
                    site.status.pop(key, None)

    probe = target.get("probe") is True
    reused = bool(profile)
    while True:
        # An abandoned attempt can already have produced a valid profile
        # before a pending renewal reaches the worker. Never restore that one.
        if profile and not reused:
            profile[:] = bytes(len(profile))
            profile.clear()
        try:
            report("正在准备 ViaProxy")
            with contextlib.ExitStack() as stack:
                if probe:
                    # ViaProxy requires a backend address. Reserve a local port
                    # without listening so even an incidental probe cannot reach
                    # a game server. Keep it reserved until ViaProxy exits.
                    unused = stack.enter_context(socket.socket())
                    unused.bind(("127.0.0.1", 0))
                    host, game = unused.getsockname()
                else:
                    host, game = target["host"], target["game"]
                args = (host, game, version, target["name"])
                if site.mobile and not via_helper.mobile_root:
                    session = phone_session(site, args, report)
                elif profile is not None:
                    session = via_helper.session(*args, report, profile)
                else:
                    session = via_helper.session(*args, report)
                port, actual = stack.enter_context(session)
                if actual.lower() != target["name"].lower():
                    raise LoginError("identity")
                if probe:
                    report("角色已核对，正在关闭测试代理", phase="via_profile")
                    if profile:
                        return f"已核对 Java 版角色 {actual}，未连接游戏服务器。"
                    return f"已核对 Java 版角色 {actual}。未连接游戏服务器，未保留登录凭据。"
                with site.lock:
                    report("角色已核对，正在准备连接", phase="via_profile")
                    if profile is not None and verified:
                        verified(actual)
                    report("已复用登录，正在通过 ViaProxy 连接" if reused else
                           "角色已核对，正在通过 ViaProxy 连接", phase="via_connect")
                local = dict(target, host="127.0.0.1", game=port, name=actual)
                return player.run(local, version, dim, plan, None, site.progress)
        except Renew:
            site.progress(0, 1, "正在重新申请设备码，请关闭旧验证页")
        except Exception:
            # An old process can fail between a valid renewal and the next
            # progress callback. Renewal is accepted only before via_connect.
            with site.lock:
                if not site.renew or site.status.get("phase") == "via_connect":
                    raise
                site.renew = False
        finally:
            with site.lock:
                for key in ("device", "script", "via", "route", "renewable"):
                    site.status.pop(key, None)
