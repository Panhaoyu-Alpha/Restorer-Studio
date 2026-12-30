"""Java Edition status client and restricted vanilla RCON build transport."""

import ipaddress, io, json, re, socket, struct, time
from .world_copy import layout
from .catalog import Catalog, aliases
from .contents import unsafe
from .planner import plan_commands


def varint(n):
    result = bytearray()
    while n > 127:
        result.append((n & 127) | 128)
        n >>= 7
    return bytes(result) + bytes([n])


def exact(read, n):
    data = bytearray()
    while len(data) < n:
        part = read(n - len(data))
        if not part:
            raise ConnectionError("服务器提前断开了连接")
        data.extend(part)
    return bytes(data)


def number(read):
    n = 0
    for i in range(5):
        v = exact(read, 1)[0]
        n |= (v & 127) << (7 * i)
        if v < 128:
            return n
    raise ValueError("Java 服务器响应长度无效")


def endpoint(req):
    host = str(req.get("host", "")).strip().strip("[]")
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        host = host.encode("idna").decode()
        if not re.fullmatch("[A-Za-z0-9.-]{1,253}", host):
            raise ValueError("请单独填写主机名或 IP，端口填在下方")
    ports = [req.get("game"), req.get("port")]
    if (
        any(type(n) != int or not 1 <= n <= 65535 for n in ports)
        or ports[0] == ports[1]
    ):
        raise ValueError("请核对游戏和管理端口，两者不能相同")
    return dict(host=host, game=ports[0], port=ports[1], load=req.get("load") is True)


def ping(server, version, catalog=None):
    host, port = server["host"], server["game"]
    proto = (catalog or Catalog()).resolve(version)[1]
    addr = host.encode()
    hs = b"\0" + varint(proto) + varint(len(addr)) + addr + struct.pack(">HB", port, 1)
    with socket.create_connection((host, port), timeout=6) as s:
        s.sendall(varint(len(hs)) + hs + b"\x01\0")
        length = number(s.recv)
        if length > 1048576:
            raise ValueError("Java 状态包过大")
        f = io.BytesIO(exact(s.recv, length))
        if number(f.read) != 0:
            raise ValueError("端口没有返回 Java 版服务器状态")
        n = number(f.read)
        if n > length:
            raise ValueError("Java 状态包不完整")
        reported = json.loads(exact(f.read, n)).get("version", {})
    label = reported.get("name", "")[:96]
    if reported.get("protocol") != proto or not any(
        re.search(r"(?<![0-9.])" + re.escape(name) + r"(?![0-9.]|-(?:snapshot|pre|rc)-| (?:Snapshot|Pre-Release|Release Candidate) )", label)
        for name in aliases(version)
    ):
        raise ValueError(f"服务器报告 {label}，与所选 Java {version} 不符")
    return label


class Console:
    def __init__(self, s):
        self.sock = s
        self.seq = 0

    def _write(self, text, kind):
        self.seq += 1
        body = text.encode()
        if b"\0" in body or len(body) > 1400:
            raise ValueError("RCON 消息过长或含无效字符")
        self.sock.sendall(
            struct.pack("<iii", len(body) + 10, self.seq, kind) + body + b"\0\0"
        )
        return self.seq

    def _read(self, expected):
        n = struct.unpack("<i", exact(self.sock.recv, 4))[0]
        if not 10 <= n <= 65536:
            raise ValueError("管理端口返回异常，请核对 RCON 设置")
        data = exact(self.sock.recv, n)
        seq, typ = struct.unpack("<ii", data[:8])
        if seq == -1:
            raise ValueError("RCON 认证失败，未执行操作")
        if typ != expected or data[-2:] != b"\0\0":
            raise ValueError("RCON 回执异常")
        try:
            return seq, data[8:-2].decode("utf-8")
        except UnicodeError:
            raise ValueError("RCON 响应字符不完整") from None

    def send(self, text, kind=2):
        request = self._write(text, kind)
        seq, body = self._read(2 if kind == 3 else 0)
        if seq != request:
            raise ValueError("RCON 回执编号不匹配")
        # Vanilla splits by UTF-16 code units. A second read-only command marks
        # the end even for exact multiples of 4096. Send only after first reply.
        if kind == 2 and len(body.encode("utf-16-le")) >= 8192:
            marker = self._write("time query gametime", 2)
            parts = [body]
            for _ in range(256):
                seq, more = self._read(0)
                if seq == marker:
                    break
                if seq != request:
                    raise ValueError("RCON 分段响应编号不匹配")
                parts.append(more)
            else:
                raise ValueError("单次 RCON 回复过大，请分区采集")
            body = "".join(parts)
        return body.strip()


def commands(plan, dim):
    prefix = f"execute in minecraft:{dim} run "
    cmds = plan_commands(plan.blocks, plan.config, plan.tiles, plan.entities)[0]
    for i, c in enumerate(cmds):
        if unsafe(c) or not c.startswith(
            ("/setblock ", "/fill ", "/summon ", "/data ")
        ):
            raise ValueError("投影含不支持的控制字符或指令")
        cmds[i] = prefix + c[1:]
        if len(cmds[i].encode()) > 1400:
            raise ValueError(f"第 {i+1} 条指令超过 RCON 限制，可使用存档副本建造")
    return cmds


def build_remote(server, version, dim, plan, password, progress, catalog=None):
    progress(0, 1, "核对 Java 服务器版本")
    ping(server, version, catalog)
    chunks = sorted(layout(plan)[0])
    prefix = f"execute in minecraft:{dim} "
    tickets = []
    skipped = 0
    replies = (
        "Changed the block at ",
        "Successfully filled ",
        "Summoned new ",
        "Modified block data of ",
        "Modified storage ",
    )
    with socket.create_connection((server["host"], server["port"]), timeout=10) as sock:
        remote = Console(sock)
        remote.send(password, 3)
        try:
            for i, (cx, cz) in enumerate(chunks):
                progress(i, len(chunks), "检查区块载入状态")
                x, z = cx * 16, cz * 16
                test = prefix + f"if loaded {x} 64 {z}"
                if remote.send(test).startswith("Test passed"):
                    continue
                if not server["load"]:
                    raise ValueError(
                        f"区块 {cx},{cz} 未加载，请加载该区域或允许临时加载"
                    )
                if len(tickets) >= 256:
                    raise ValueError("临时加载超出 256 个区块，请分区建造")
                coords = f"{x} {z}"
                answer = remote.send(prefix + "run forceload add " + coords)
                if answer.startswith("Marked chunk "):
                    tickets.append(coords)
                elif not answer.startswith("No chunks were marked"):
                    raise ValueError("无法临时加载区块：" + answer[:140])
                for _ in range(80):
                    progress(i, len(chunks), "等待区块加载")
                    if remote.send(test).startswith("Test passed"):
                        break
                    time.sleep(0.15)
                else:
                    raise ValueError(f"加载区块 {cx},{cz} 超时")
            for i, cmd in enumerate(plan.commands):
                progress(i, len(plan.commands), "发送建造指令")
                reply = remote.send(cmd)
                if reply.startswith(
                    (
                        "Could not set the block",
                        "No blocks were filled",
                        "Nothing changed.",
                    )
                ):
                    skipped += 1
                elif not reply.startswith(replies):
                    raise ValueError(
                        f"第 {i+1} 条指令未收到原版成功回执，已停止 · {reply[:180] or '空响应'}"
                    )
                time.sleep(0.04)
        finally:
            failed = []
            for coords in tickets:
                try:
                    if remote.send(
                        prefix + "run forceload remove " + coords
                    ).startswith("Unmarked chunk "):
                        continue
                except Exception:
                    pass
                failed.append(coords)
            if failed:
                raise RuntimeError(
                    "部分临时加载未能解除，请在目标维度检查 forceload · "
                    + ", ".join(failed)
                )
    return f"指令处理完毕 · 成功 {len(plan.commands)-skipped} 条，未更改或跳过 {skipped} 条。请核对世界。"
