"""Minimal bounded Java Edition packet transport for approved player builds."""

import io, socket, select, struct, time, uuid, zlib
from .java_remote import exact, number, varint as vi
from .packet_ids import TABLE, HAS_SESSION
from .build_versions import BUNDLED
from .contents import units
from . import transport
from .nbt import _Reader


def array(data):
    return vi(len(data)) + data


def string(text):
    return array(text.encode())


class Buffer(io.BytesIO):
    def n(self):
        return number(self.read)

    def take(self, n):
        if n < 0 or n > 8 << 20:
            raise ValueError("服务器数据长度无效")
        return exact(self.read, n)

    def unpack(self, fmt):
        return struct.unpack(">" + fmt, self.take(struct.calcsize(">" + fmt)))

    def blob(self, limit=8 << 20):
        size = self.n()
        if size > limit:
            raise ValueError("服务器字段过长")
        return self.take(size)

    def text(self):
        return self.blob(32767).decode("utf8")

    def flag(self):
        return self.take(1)[0] != 0


def component(packet):
    try:
        r = _Reader(packet, 65536)
        t = r.payload(r.byte())
        if isinstance(t, str):
            return "", t[:140]
        return str(t.get("translate", ""))[:160], str(t.get("text", ""))[:140]
    except (ValueError, AttributeError, IndexError, TypeError, struct.error):
        return "", ""


class Client:
    def __init__(self, sock, version, profile, progress, *, accept_rules=True):
        self.sock = sock
        sock.settimeout(12)
        self.ids = TABLE[version]
        self.protocol = BUNDLED[version][3]
        self.has_session = version in HAS_SESSION
        self.profile = profile
        self.progress = progress
        self.accept_rules = accept_rules is True
        self.rules_accepted = False
        self.rx = self.tx = self.threshold = self.pending = self.compression = None
        self.key_seen = False
        self.stage = "L"
        self.done = 0
        self.total = 1
        self.message = "登录服务器"
        self.last_tick = time.monotonic()
        self.position = None
        self.dimension = None
        self.loaded = False
        self.scene = None
        self.chunks = set()
        self.last_message = None

    def send_frame(self, data):
        if self.threshold is not None:
            data = (
                vi(len(data)) + zlib.compress(data)
                if len(data) >= self.threshold
                else b"\0" + data
            )
        data = array(data)
        self.sock.sendall(self.tx(data) if self.tx else data)

    def send(self, kind, data=b""):
        self.send_frame(vi(self.ids[self.stage + "S"][kind]) + data)

    def read(self, n):
        raw = self.sock.recv(n)
        return self.rx(raw) if self.rx and raw else raw

    def receive(self):
        length = number(self.read)
        if not 0 < length <= 2097151:
            raise ValueError("Java 数据包超出长度上限")
        b = Buffer(exact(self.read, length))
        if self.threshold is not None:
            size = b.n()
            if size:
                if not self.threshold <= size <= 8 << 20:
                    raise ValueError("压缩包长度无效")
                d = zlib.decompressobj()
                raw = d.decompress(b.read(), size + 1)
                if len(raw) != size or not d.eof or d.unused_data:
                    raise ValueError("服务器压缩数据不完整")
                b = Buffer(raw)
        idx = b.n()
        return (
            next((k for k, v in self.ids[self.stage + "C"].items() if v == idx), None),
            b,
        )

    def wait(self, predicate, seconds, timeout):
        end = time.monotonic() + seconds
        while not predicate():
            now = time.monotonic()
            if now > end:
                raise ValueError(timeout)
            self.progress(self.done, self.total, self.message)
            if self.stage == "P" and self.position and now - self.last_tick >= 0.05:
                self.send("client_tick_end")
                self.last_tick = now
            if select.select([self.sock], [], [], 0.045)[0]:
                kind, b = self.receive()
                self.handle(kind, b)

    def negotiate(self, kind, b):
        if self.key_seen:
            raise ValueError("重复登录协商")
        self.key_seen = True
        salt = b.take(8) if kind == "key" else None
        server = b.text()
        peer = b.blob(4096)
        challenge = b.blob(1024) if salt is None else None
        auth = b.flag()
        if auth and not self.profile.access:
            raise ValueError("服务器需要正版验证，请使用微软登录")
        if not auth and self.profile.access:
            raise ValueError("服务器未要求正版会话校验，请核实服务器类型")
        if salt is None:
            digest, s, c, rx, tx = transport.legacy(server, peer, challenge)
            payload = array(s) + array(c)
        else:
            digest, p, proof, rx, tx = transport.modern(
                server, peer, salt, self.profile.name, self.protocol, auth
            )
            payload = array(p) + proof
        if auth:
            self.profile.join(digest)
        self.send("key", payload)
        if salt is None:
            self.rx, self.tx = rx, tx
        else:
            self.pending = rx, tx

    def apply(self, flags):
        if flags & ~3:
            raise ValueError("未支持的连接选项")
        if flags & 1:
            if not self.pending:
                raise ValueError("服务器缺少密钥协商")
            self.rx, self.tx = self.pending
            self.pending = None
        if flags & 2:
            if self.compression is None:
                raise ValueError("服务器缺少压缩阈值")
            self.threshold = self.compression
            self.compression = None

    def confirm_rules(self, b):
        if (
            self.stage != "C"
            or "code_of_conduct" not in self.ids["CC"]
            or "accept_code_of_conduct" not in self.ids["CS"]
        ):
            raise ValueError("服务器规则请求与当前连接阶段或版本不符，已停止")
        if self.rules_accepted:
            raise ValueError("服务器重复要求确认规则，已停止")
        if not self.accept_rules:
            raise ValueError("服务器要求确认规则，自动确认已关闭，请在游戏内阅读并确认")

        # STRING_UTF8 is a single string limited by Java String.length(), not bytes.
        start = b.tell()
        try:
            raw = b.blob(3 * 32767)
            if b.tell() - start != len(vi(len(raw))) + len(raw) or b.read(1):
                raise ValueError
            text = raw.decode("utf-8")
            if units(text) > 32767 or not text.strip() or "\0" in text:
                raise ValueError
        except (ConnectionError, ValueError):
            raise ValueError("服务器规则格式无效，未自动确认") from None

        # Check cancellation before accepting. Never echo or execute server text.
        self.progress(self.done, self.total, "正在确认服务器规则")
        self.send("accept_code_of_conduct")
        self.rules_accepted = True
        self.message = "已自动确认服务器规则，继续同步配置"

    def handle(self, k, b):
        if k in ("disconnect", "login_disconnect"):
            key, msg = component(b)
            raise ValueError(
                "服务器断开连接 · " + (key or msg or "请检查白名单、版本和账号")
            )
        if k == "cookie_request":
            self.send("cookie_response", string(b.text()) + b"\0")
        elif k == "custom_query":
            self.send("custom_query_answer", vi(b.n()) + b"\0")
        elif k in ("key", "hello"):
            self.negotiate(k, b)
        elif k == "login_compression":
            self.threshold = b.n()
        elif k == "setup_compression":
            self.compression = b.n()
        elif k == "apply_options":
            flags = b.take(1)[0]
            self.send("options_applied")
            self.apply(flags)
        elif k == "login_finished":
            uid = uuid.UUID(bytes=b.take(16))
            name = b.text()
            if (
                name != self.profile.name
                or self.profile.access
                and (uid != self.profile.uid or not self.key_seen)
            ):
                raise ValueError("服务器返回的账号与已登录角色不一致，已停止")
            count = b.n()
            if not 0 <= count <= 1024:
                raise ValueError("登录角色属性数量无效")
            for _ in range(count):
                b.text()
                b.text()
                if b.take(1)[0]:
                    b.text()
            if self.has_session:
                self.session_id = uuid.UUID(bytes=b.take(16))
            flags = b.take(1)[0] if "apply_options" in self.ids["LC"] else 0
            if b.read(1):
                raise ValueError("登录响应长度与选择的协议不符")
            self.send("login_acknowledged")
            self.apply(flags)
            if self.profile.access and not self.rx:
                raise ValueError("正版连接未启用加密")
            self.stage = "C"
            self.message = "同步服务器配置"
            self.send(
                "client_information",
                string("zh_cn") + bytes([3, 0, 1, 127, 1, 0, 1, 2]),
            )
            self.send("custom_payload", string("minecraft:brand") + string("Restorer"))
        elif k == "keep_alive":
            self.send("keep_alive", b.take(8))
        elif k == "ping":
            self.send("pong", b.take(4))
        elif k == "select_known_packs":
            self.send("select_known_packs", b"\0")
        elif k == "resource_pack_push":
            uid = b.take(16)
            b.text()
            b.text()
            required = b.flag()
            self.send("resource_pack", uid + vi(1))
            if required:
                raise ValueError("服务器要求资源包，当前无界面模式无法加载")
        elif k == "code_of_conduct":
            self.confirm_rules(b)
        elif k in (
            "transfer",
            "show_dialog",
            "start_configuration",
            "respawn",
        ):
            raise ValueError("服务器要求转服、打开交互窗口或切换世界，已停止 · " + k)
        elif k == "finish_configuration":
            self.send("finish_configuration")
            self.stage = "P"
            self.message = "等待角色进入世界"
        elif k == "login":
            b.take(5)
            count = b.n()
            if count > 2048:
                raise ValueError("维度列表过长")
            for _ in range(count):
                b.text()
            b.n()
            b.n()
            b.n()
            b.take(3)
            b.n()
            self.dimension = b.text()
        elif k == "player_position":
            tid = b.n()
            x, y, z, _, _, _, yaw, pitch, flags = b.unpack("6d2fI")
            old = self.position or (0, 0, 0, 0, 0)
            self.position = tuple(
                n + (old[i] if flags & (1 << i) else 0)
                for i, n in enumerate((x, y, z, yaw, pitch))
            )
            self.send("accept_teleportation", vi(tid))
            self.send("move_player_pos_rot", struct.pack(">3d2fB", *self.position, 0))
            if not self.loaded:
                self.send("player_loaded")
                self.loaded = True
        elif k == "chunk_batch_finished":
            self.send("chunk_batch_received", struct.pack(">f", 4.0))
        elif k == "level_chunk_with_light":
            coord = b.unpack("ii")
            self.chunks.add(coord)
            if self.scene:
                self.scene.chunk(coord, b)
        elif k == "forget_level_chunk":
            z, x = b.unpack("ii")
            self.chunks.discard((x, z))
            if self.scene:
                self.scene.forget(x, z)
        elif k == "system_chat":
            key, text = component(b)
            if key.startswith(
                (
                    "commands.",
                    "argument.",
                    "command.",
                    "block.",
                    "multiplayer.disconnect.",
                )
            ):
                self.last_message = key
        elif self.scene and self.stage == "P":
            self.scene.packet(k, b)

    def login(self, host, port, dim):
        self.send_frame(
            b"\0" + vi(self.protocol) + string(host) + struct.pack(">HB", port, 2)
        )
        self.send("hello", string(self.profile.name) + self.profile.uid.bytes)
        self.wait(
            lambda: self.loaded and self.dimension,
            65,
            "未能及时进服，请核对版本、登录与服务器配置",
        )
        if self.dimension != "minecraft:" + dim:
            raise ValueError(
                "角色所在维度为 " + self.dimension + "，与预览不同，已停止"
            )
