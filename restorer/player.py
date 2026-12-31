"""One headless player, one explicit target and one reviewed build per connection."""

import math, re, socket, struct, time, uuid
from dataclasses import replace
from .account import Profile
from .java_remote import endpoint
from .contents import unsafe, units
from .planner import plan_commands
from .player_wire import Client, Buffer, string, vi
from .world_copy import layout
from .packet_ids import CUBES


def destination(req, account):
    # No management port or console password in player mode.
    game = req.get("game")
    target = endpoint(
        dict(host=req.get("host", ""), game=game, port=1 if game != 1 else 2)
    )
    target.pop("port")
    if req.get("identity") == "local":
        name = str(req.get("name", "")).strip()
        if (
            not re.fullmatch("[a-zA-Z0-9_]{3,16}", name)
            or req.get("authorized") is not True
        ):
            raise ValueError("请填写自己的 3～16 位离线角色名并确认私服授权")
        target.update(name=name, session=None)
    elif req.get("identity") == "via":
        name = str(req.get("name", "")).strip()
        if not re.fullmatch("[a-zA-Z0-9_]{3,16}", name):
            raise ValueError("请填写本人的 Java 版角色名")
        if not re.fullmatch(r"[a-zA-Z0-9:][a-zA-Z0-9.:-]*", target["host"]):
            raise ValueError("请核对服务器地址")
        target.update(name=name, session=None, via=True)
    elif req.get("identity") == "mcc":
        name = str(req.get("name", "")).strip()
        link = req.get("link")
        if not re.fullmatch(r"[a-zA-Z0-9_]{3,16}", name):
            raise ValueError("请填写本人的 Java 版角色名")
        if link not in ("manual", "auto") or req.get("method") != "commands":
            raise ValueError("MCC 仅支持玩家指令，请检查连接方式")
        if (
            not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9.-]*", target["host"])
            or "." not in target["host"]
            and target["host"].lower() != "localhost"
        ):
            raise ValueError("MCC 需要完整域名、IPv4 或 localhost")
        target.update(name=name, session=None, mcc=link)
    elif req.get("identity") == "microsoft":
        p = account.require()
        target.update(name=p.name, session=p.session)
    else:
        raise ValueError("请选择登录方式")
    if req.get("method") not in ("hand", "commands"):
        raise ValueError("请选择玩家建造方式")
    if not target.get("mcc"):
        accept_rules = req.get("accept_rules", True)
        if not isinstance(accept_rules, bool):
            raise ValueError("请选择是否自动确认服务器规则")
        target["accept_rules"] = accept_rules
    target.update(player=True, method=req["method"])
    return target


def prepare(plan, target, version):
    if target["method"] == "hand":
        if plan.entities or plan.tiles:
            raise ValueError(
                "手持放置无法写入 NBT 或生成实体，请在放置设置取消相应选项，或使用玩家指令"
            )
        for state in set(plan.blocks.values()):
            if state.name not in CUBES[version] or state.properties:
                raise ValueError(
                    "手持放置只支持普通实心方块，当前含 "
                    + state.command()[:90]
                    + "，可改用玩家指令"
                )
        if len(plan.blocks) > 1024:
            raise ValueError("手持放置仅限角色触及范围内的小型选区")
        return []
    commands = plan_commands(
        plan.blocks,
        replace(plan.config, command_limit=200 if target.get("mcc") else 245),
        plan.tiles,
        plan.entities,
    )[0]
    for cmd in commands:
        if (
            unsafe(cmd)
            or units(cmd) > 256
            or not cmd.startswith(("/fill ", "/setblock ", "/summon ", "/data "))
        ):
            raise ValueError("部分玩家指令过长或格式不支持，可使用存档副本建造")
    return [cmd[1:] for cmd in commands]


def execute(c, command, success):
    c.last_message = None
    c.send("chat_command", string(command))
    c.wait(
        lambda: c.last_message is not None,
        6,
        "未收到指令回执，请检查角色权限与 sendCommandFeedback；为避免重复已停止",
    )
    result = c.last_message
    if result in success:
        return 1
    if result in (
        "commands.fill.failed",
        "commands.setblock.failed",
        "commands.data.merge.failed",
    ):
        return 0
    raise ValueError("服务器未确认指令，已停止 · " + result)


def commands(c, plan):
    chunks = sorted(layout(plan)[0])
    c.total = len(chunks)
    c.message = "确认角色权限和已加载区块"
    for i, (x, z) in enumerate(chunks):
        c.done = i
        c.progress(i, c.total, c.message)
        if not execute(
            c,
            f"execute if loaded {x*16} 64 {z*16}",
            {"commands.execute.conditional.pass"},
        ):
            raise ValueError("区块未加载")
    c.total = len(plan.commands)
    c.message = "玩家指令建造"
    changed = 0
    replies = {
        "fill": {"commands.fill.success"},
        "setblock": {"commands.setblock.success"},
        "summon": {"commands.summon.success"},
        "data": {"commands.data.block.modified", "commands.data.storage.modified"},
    }
    for i, command in enumerate(plan.commands):
        c.done = i
        c.progress(i, c.total, c.message)
        changed += execute(c, command, replies[command.split()[0]])
        time.sleep(0.12)
    return f"{c.profile.name} 已退出 · 服务器确认 {changed} 条，未改变 {c.total-changed} 条"


def packpos(pos):
    x, y, z = pos
    return struct.pack(
        ">Q", ((x & 0x3FFFFFF) << 38) | ((z & 0x3FFFFFF) << 12) | (y & 4095)
    )


def palette(b, n, maximum):
    bits = b.take(1)[0]
    if not bits:
        return (b.n(), None, None)
    if bits > 31:
        raise ValueError("区段编码无效")
    table = None
    if bits <= maximum:
        count = b.n()
        if not 0 < count <= 1 << bits:
            raise ValueError("方块表无效")
        table = [b.n() for _ in range(count)]
    per = 64 // bits
    return bits, table, b.take(((n + per - 1) // per) * 8)


def cell(p, index):
    bits, table, data = p
    if data is None:
        return bits
    i, j = divmod(index, 64 // bits)
    value = struct.unpack_from(">Q", data, i * 8)[0] >> (bits * j) & ((1 << bits) - 1)
    if table is not None and value>=len(table):raise ValueError("区段调色板索引越界")
    return table[value] if table is not None else value


def stack(b):
    count = b.n()
    if not count:
        return (0, 0)
    item = b.n()
    if b.n() or b.n():
        raise ValueError("发现带组件的物品，请使用只携带普通方块的快捷栏与背包")
    return item, count


DIRECTIONS = ((0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0))


class Scene:
    def __init__(self, plan, dim, version):
        self.chunks = {}
        self.slots = {}
        self.updates = {}
        self.desired = set(layout(plan)[0])
        if len(self.desired) > 4:
            raise ValueError("手持模式限原地可触及的区域，请缩小范围")
        self.floor = -4 if dim == "overworld" else 0
        self.sections = 24 if dim == "overworld" else 16
        self.registry = CUBES[version]
        self.solids = {p[0] for p in self.registry.values()}
        self.slot = None
        self.inventory = False
        self.confirmed = set()

    def chunk(self, coord, b):
        if not any(
            abs(coord[0] - x) <= 1 and abs(coord[1] - z) <= 1 for x, z in self.desired
        ):
            return
        count = b.n()
        if count > 32:
            raise ValueError("异常区块高度图")
        for _ in range(count):
            b.n()
            b.take(8 * b.n())
        body = Buffer(b.blob())
        blocks = []
        for _ in range(self.sections):
            body.take(4)
            blocks.append(palette(body, 4096, 8))
            palette(body, 64, 3)
        if body.read(1):
            raise ValueError("非标准维度高度，手持放置已停止")
        self.forget(*coord)
        self.chunks[coord] = blocks

    def forget(self, x, z):
        self.chunks.pop((x, z), None)
        for p in list(self.updates):
            if (p[0] // 16, p[2] // 16) == (x, z):
                self.updates.pop(p)

    def state(self, p):
        if p in self.updates:
            return self.updates[p]
        x, y, z = p
        chunk = self.chunks.get((x // 16, z // 16))
        section = y // 16 - self.floor
        if not chunk or not 0 <= section < len(chunk):
            return None
        return cell(chunk[section], (y % 16) * 256 + (z % 16) * 16 + x % 16)

    def packet(self, k, b):
        if k == "container_set_content":
            if b.n() != 0:
                return
            b.n()
            if b.n() < 45:
                raise ValueError("快捷栏数据不完整")
            for i in range(45):
                data = stack(b)
                if i >= 36:
                    self.slots[i - 36] = data
            self.inventory = True
        elif k == "set_player_inventory":
            slot = b.n()
            if slot < 9:
                self.slots[slot] = stack(b)
        elif k == "container_set_slot":
            if b.n() != 0:
                return
            b.n()
            slot = b.unpack("h")[0]
            if 36 <= slot < 45:
                self.slots[slot - 36] = stack(b)
        elif k == "set_held_slot":
            self.slot = b.n()
        elif k == "block_update":
            v = b.unpack("Q")[0]

            def signed(n, bits):
                return (n + (1 << (bits - 1))) % (1 << bits) - (1 << (bits - 1))

            p = (signed(v >> 38, 26), signed(v, 12), signed(v >> 12, 26))
            self.updates[p] = b.n()
            self.confirmed.add(p)
        elif k == "section_blocks_update":
            v = b.unpack("Q")[0]

            def signed(n, bits):
                return (n + (1 << (bits - 1))) % (1 << bits) - (1 << (bits - 1))

            x, y, z = signed(v >> 42, 22), signed(v, 20), signed(v >> 20, 22)
            count = b.n()
            if count > 4096:
                raise ValueError("区域更新超限")
            for _ in range(count):
                t = b.n()
                p = (
                    16 * x + ((t >> 8) & 15),
                    16 * y + (t & 15),
                    16 * z + ((t >> 4) & 15),
                )
                self.updates[p] = t >> 12
                self.confirmed.add(p)

    def face(self, point, position):
        x, y, z = position[:3]
        eye = x, y + 1.62, z
        if (
            x - 0.3 < point[0] + 1
            and x + 0.3 > point[0]
            and z - 0.3 < point[2] + 1
            and z + 0.3 > point[2]
            and y < point[1] + 1
            and y + 1.8 > point[1]
        ):
            return
        for side in (1, 2, 3, 4, 5, 0):
            d = DIRECTIONS[side]
            support = tuple(a - b for a, b in zip(point, d))
            if self.state(support) not in self.solids:
                continue
            local = tuple(0.5 + n * 0.5 for n in d)
            ray = tuple(s + l - e for s, l, e in zip(support, local, eye))
            if math.hypot(*ray) > 4.5 or sum(a * b for a, b in zip(d, ray)) >= 0:
                continue
            if any(
                self.state(tuple(math.floor(e + n * j / 64) for e, n in zip(eye, ray)))
                != 0
                for j in range(64)
            ):
                continue
            return support, side, local

    def build(self, c, plan):
        c.wait(
            lambda: self.inventory and self.desired <= self.chunks.keys(),
            15,
            "未收到目标区域或背包，请确保角色在建筑附近",
        )
        remaining = {
            p: self.registry[s.name]
            for p, s in plan.blocks.items()
            if self.state(p) != self.registry[s.name][0]
        }
        c.total = len(remaining)
        c.message = "使用快捷栏放置"
        if any(self.state(p) != 0 for p in remaining):
            raise ValueError("目标有其他方块，手持模式不会拆除")
        first = self.slot
        try:
            while remaining:
                c.progress(c.done, c.total, c.message)
                for point in sorted(remaining, key=lambda p: (p[1], p[0], p[2])):
                    face = self.face(point, c.position)
                    if face:
                        break
                else:
                    raise ValueError(
                        "其余方块超出触及范围、视线受阻或缺少支撑，请调整起点"
                    )
                state, item = remaining[point]
                slot = next(
                    (s for s, (id, n) in self.slots.items() if id == item and n > 0),
                    None,
                )
                if slot is None:
                    raise ValueError("快捷栏缺少 " + plan.blocks[point].name)
                if self.state(point) != 0:
                    raise ValueError("目标空间已变化，已停止")
                support, side, local = face
                if slot != self.slot:
                    c.send("set_carried_item", struct.pack(">h", slot))
                    self.slot = slot
                self.confirmed.discard(point)
                self.slots[slot] = (item, self.slots[slot][1] - 1)
                c.send(
                    "use_item_on",
                    vi(0)
                    + packpos(support)
                    + vi(side)
                    + struct.pack(">3fBB", *local, 0, 0)
                    + vi(c.done + 1),
                )
                c.wait(
                    lambda: point in self.confirmed,
                    4,
                    "未收到放置确认，请检查权限、材料及距离",
                )
                if self.state(point) != state:
                    raise ValueError(f"服务器未接受 {point} 的放置")
                del remaining[point]
                c.done += 1
                time.sleep(0.22)
        finally:
            if first is not None and first != self.slot and 0 <= first < 9:
                c.send("set_carried_item", struct.pack(">h", first))
        return f"{c.profile.name} 已退出 · 确认放置 {c.done} 格，其余 {len(plan.blocks)-c.done} 格原已匹配"


def run(target, version, dim, plan, account, progress):
    if target["session"]:
        profile = account.require(target["session"])
    else:
        profile = Profile(target["name"], uuid.uuid4(), "", 0)
    progress(0, 1, "以角色 " + profile.name + " 连接服务器")
    with socket.create_connection((target["host"], target["game"]), timeout=10) as s:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        c = Client(s, version, profile, progress, accept_rules=target.get("accept_rules", True))
        if target["method"] == "hand":
            c.scene = Scene(plan, dim, version)
        c.login(target["host"], target["game"], dim)
        result = c.scene.build(c, plan) if c.scene else commands(c, plan)
        return result + " · 已自动确认服务器规则" if c.rules_accepted else result
