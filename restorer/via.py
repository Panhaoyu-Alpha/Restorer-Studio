"""Use a verified, separate ViaProxy process with a short-lived per-job profile."""

import contextlib, hmac, re, secrets, socket, threading, time
from . import player, via_helper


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
                raise ValueError("配对已过期")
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
                    if line.startswith("READY "):
                        break
                    if not re.fullmatch(r"WAIT (?:[A-Z0-9-]{6,16}(?: (?:link|live|device))?)?", line):
                        raise ValueError("ViaProxy 连接中断，请查看 Termux 提示")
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
                    raise ValueError("角色或本机端口不符")
                report("正在通过 ViaProxy 连接")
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

def build(site, target, version, dim, plan):
    def report(msg, code="", route="link"):
        with site.lock:
            site.progress(0, 1, msg)
            if site.renew:
                site.renew=False
                raise Renew()
            if code and code!=site.status.get("device"):
                site.issued=time.monotonic()
            site.status.update(device=code,route=route,renewable=bool(code))

    args = (target["host"], target["game"], version, target["name"])
    while True:
        try:
            session = (
                phone_session(site, args, report)
                if site.mobile and not via_helper.mobile_root
                else via_helper.session(*args, report)
            )
            with session as (port, actual):
                report("角色已核对，正在通过 ViaProxy 连接")
                local = dict(target, host="127.0.0.1", game=port, name=actual)
                return player.run(local, version, dim, plan, None, site.progress)
        except Renew:
            site.progress(0,1,"正在重新申请设备代码，请关闭旧验证页")
        finally:
            with site.lock:
                for k in ("device", "script", "via","route","renewable"):
                    site.status.pop(k, None)
