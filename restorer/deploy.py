"""One-use, plan-bound review and background jobs for client-free builds."""

import time, math, re, tempfile, threading, uuid, zipfile
from pathlib import Path
from dataclasses import replace
from . import java_remote, player, mcc, via
from .account import Account
from .via_store import VerifiedLogin
from .impact import compare_save
from .catalog import Catalog
from .contents import tile_at, entity_at, inventory_unknown, CONTAINERS
from .world_copy import inspect_world, build_copy, MIB, DIMS, VERSIONS, layout


def shifted(plan, center, turn, dim):
    if (
        not isinstance(center, list)
        or len(center) != 3
        or any(type(i) != int for i in center)
        or type(turn) != int
        or turn not in (0, 90, 180, 270)
    ):
        raise ValueError("需填写整数 XYZ 和有效旋转角度")
    cfg = replace(
        plan.config,
        center=tuple(center),
        rotation=turn,
        mirror="none",
        command_limit=900,
    )

    def rotate(p):
        x, y, z = p
        for _ in range(turn // 90):
            x, z = -z, x
        return x, y, z

    a, b = rotate(plan.world_min), rotate(plan.world_max)
    anchor = [(i + j) // 2 for i, j in zip(a, b)]
    if cfg.y_mode == "base":
        anchor[1] = min(a[1], b[1])
    delta = [x - y for x, y in zip(center, anchor)]

    def move(p):
        return tuple(x + y for x, y in zip(rotate(p), delta))

    blocks = {move(p): s.transform(turn) for p, s in plan.blocks.items()}
    tiles = {
        move(p): tile_at(t, move(p))
        for p, t in plan.tiles.items()
        if p in plan.blocks and cfg.write_tiles
    }
    entities = (
        [entity_at(e, (0, 0, 0), move, cfg) for e in plan.entities]
        if cfg.write_entities
        else []
    )
    if not blocks:
        raise ValueError("计划中没有待放置的方块")
    lo = tuple(min(p[i] for p in blocks) for i in range(3))
    hi = tuple(max(p[i] for p in blocks) for i in range(3))
    bottom, top = (-64, 320) if dim == "overworld" else (0, 256)
    for x, y, z in [lo, hi] + [e["Pos"] for e in entities]:
        if not (
            bottom <= y < top
            and -30000000 <= x < 30000000
            and -30000000 <= z < 30000000
        ):
            raise ValueError(
                f"目标超出维度边界，请核对 X/Z 和 Y（{bottom} 至 {top-1}）"
            )
    return replace(
        plan,
        config=cfg,
        blocks=blocks,
        tiles=tiles,
        entities=entities,
        world_min=lo,
        world_max=hi,
        commands=[],
    )


def validate(plan, offline):
    identifier = re.compile(r"(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+")
    for state in set(plan.blocks.values()):
        if not identifier.fullmatch(state.name) or any(
            not re.fullmatch("[a-z0-9_.-]+", value)
            for pair in state.properties
            for value in pair
        ):
            raise ValueError("方块标识或属性无效，请检查投影")
    for pos, tag in plan.tiles.items():
        if offline and not tag.get("id"):
            name = plan.blocks[pos].name.removeprefix("minecraft:")
            if name.endswith("_shulker_box"):
                name = "shulker_box"
            if name not in CONTAINERS:
                raise ValueError(f"方块实体 {pos} 缺少 id，无法安全写入存档")
            tag["id"] = "minecraft:" + name
            tag.types["id"] = 8
        if tag.get("id") and not identifier.fullmatch(str(tag["id"])):
            raise ValueError(f"方块实体 {pos} 的 id 无效")

    def check_entity(tag):
        name = tag.get("id", "")
        if (
            not isinstance(name, str)
            or not identifier.fullmatch(name)
            or name in ("player", "minecraft:player")
        ):
            raise ValueError("实体缺少有效的非玩家 id")
        for child in tag.get("Passengers", []):
            check_entity(child)

    for e in plan.entities:
        check_entity(e)


class Site:
    def __init__(self, app, mobile=False, *, login_path=None):
        self.mobile = mobile
        self.catalog = Catalog()
        self.worker = None
        self.renew=False
        self.issued=0
        self.app = app
        self.account = Account()
        self.tmp = tempfile.TemporaryDirectory(prefix="restorer-")
        self.path = Path(self.tmp.name)
        self.lock = threading.RLock()
        self.via_login = VerifiedLogin(login_path)
        self.stop = threading.Event()
        self.meta = self.pending = self.ticket = None
        self.status = dict(state="idle", message="")
        self.output = self.path / "result.zip"
        self.archive = self.path / "source.zip"

    def idle(self):
        if self.status["state"] == "running":
            if self.status.get("probe"):
                raise ValueError("ViaProxy 登录测试正在进行，请结束测试后再操作")
            raise ValueError("已有建造任务正在进行")

    def upload(self, stream, length):
        with self.lock:
            self.idle()
            if not 0 < length <= 1024 * MIB:
                raise ValueError("请选择不超过 1 GiB 的存档 ZIP")
            fresh = self.path / "upload.zip"
            try:
                with fresh.open("wb") as f:
                    while length:
                        buf = stream.read(min(MIB, length))
                        if not buf:
                            raise ValueError("存档上传不完整")
                        f.write(buf)
                        length -= len(buf)
                try:
                    meta = inspect_world(fresh, self.catalog)
                except (
                    zipfile.BadZipFile,
                    KeyError,
                    TypeError,
                    AttributeError,
                    EOFError,
                ) as e:
                    raise ValueError("无法解析 Java 世界 ZIP，请检查文件完整性") from e
                fresh.replace(self.archive)
                self.meta = dict(meta, id=uuid.uuid4().hex)
                self.pending = None
                return self.meta
            finally:
                fresh.unlink(missing_ok=True)

    def preview(self, r):
        version, dim, mode = r.get("version"), r.get("dim"), r.get("mode")
        if (
            not isinstance(version, str) or version not in self.catalog.rows
            or dim not in DIMS
            or mode not in ("world", "server", "player")
        ):
            raise ValueError("请选择目标、版本和维度")
        dv, _ = self.catalog.resolve(version)
        if mode == "player":
            from .packet_ids import TABLE
            if version not in TABLE:
                raise ValueError("玩家进服尚无该版本的数据包定义，请使用存档副本或 RCON")
            if version not in VERSIONS and r.get("identity") not in ("local","microsoft"):
                raise ValueError("快照版玩家进服请用项目 Client ID 正版直连或获授权的离线私服。ViaProxy 和 MCC 仅适配正式版")
        with self.app._lock:
            if not self.app.plan or r.get("plan") != self.app.plan_id:
                raise ValueError("计划已变化，请重新生成预演")
            plan = self.app.plan
            source_version = self.app.schematic.data_version
        target = None
        if mode == "world":
            if not self.meta or self.meta["id"] != r.get("world"):
                raise ValueError("请先选择完整的世界 ZIP")
            if version != self.meta["version"]:
                raise ValueError("请选择与存档一致的版本 " + self.meta["version"])
            title = self.meta["name"]
        elif mode == "player":
            target = player.destination(r, self.account)
            title = f"{target['name']} → {target['host']} · {target['game']}"
        else:
            target = java_remote.endpoint(r)
            title = f"{target['host']} · 游戏 {target['game']} / RCON {target['port']}"
        out = shifted(plan, r.get("center"), r.get("turn"), dim)
        if mode == "world" and r.get("protect") is True:
            out.config = replace(out.config, replace_mode="keep")
        validate(out, not target)
        impact = None
        if mode == "world":
            impact = compare_save(self.archive, self.meta, dim, out, dv)
        if mode == "player":
            out.commands = player.prepare(out, target, version)
            if target.get("mcc"):
                if self.mobile and target["mcc"] != "manual":
                    raise ValueError("Android 请选同机 MCC 配对")
                if target['mcc']=='auto':
                    from . import mcc_ea
                    mcc_ea.check(out,version,dim,target)
                else:mcc.check(out, version, dim)
        elif target:
            out.commands = java_remote.commands(out, dim)
        chunks = len(layout(out)[0])
        step = max(1, math.ceil(len(out.blocks) / 18000))
        cells = [
            [*p, s.name]
            for i, (p, s) in enumerate(out.blocks.items())
            if not i % step and not s.is_air
        ]
        cells.extend(
            [*e["Pos"], e.get("id", "entity"), "entity"] for e in out.entities[:1000]
        )
        with self.app._lock:
            if self.app.plan_id != r["plan"]:
                raise ValueError("检查期间计划已变化，请重新核对")
        key = uuid.uuid4().hex
        self.pending = (key, r["plan"], target, version, dim, out)
        return dict(
            key=key,
            title=title,
            impact=impact,
            lo=out.world_min,
            hi=out.world_max,
            cells=cells,
            tiles=len(out.tiles),
            unknown=sum(inventory_unknown(t) for t in out.tiles.values()),
            slots=sum(
                len(t["Items"])
                for t in out.tiles.values()
                if isinstance(t.get("Items"), list)
            ),
            entities=len(out.entities),
            count=len(out.blocks),
            chunks=chunks,
            step=step,
            commands=len(out.commands),
            keep=out.config.replace_mode == "keep",
            air=sum(s.is_air for s in out.blocks.values()),
            mismatch=source_version != dv,
            source=source_version,
        )

    def _download_job(self):
        # A login test has its own cancellation ID and cannot claim the ZIP
        # created by an earlier world build. Retain its original owner.
        if self.status.get("download_job"):
            return self.status["download_job"]
        return self.status.get("job") if self.status.get("download") else None

    def request(self, r):
        op = r.get("op")
        with self.lock:
            if op == "status":
                status = self.status.copy()
                status["via_session"] = self.via_login.info()
                status["via_unavailable"] = self.via_login.unavailable
                status["via_reusable"] = not self.mobile or bool(via.via_helper.mobile_root)
                if status.get("renewable"):
                    left = self.issued + via.PROMPT_SECONDS - time.monotonic()
                    if left > 0:
                        status["remaining"] = math.ceil(left)
                    else:
                        for key in ("device", "route", "renewable"):
                            status.pop(key, None)
                        status.update(phase="via_profile", message="正在等待 ViaProxy 确认 Java 版角色")
                return status
            if op == "renew":
                if (self.status.get("state")!="running" or self.stop.is_set()
                        or self.status.get("job")!=r.get("job") or not self.status.get("renewable")
                        or time.monotonic() >= self.issued + via.PROMPT_SECONDS
                        or not self.status.get("device") or r.get("device")!=self.status["device"]):
                    raise ValueError("本次登录已结束或设备码已更新，请检查任务进度")
                self.renew=True
                self.status.update(phase="via_start", message="正在重新取码，请关闭旧验证页")
                for key in ("device", "route", "renewable"):
                    self.status.pop(key, None)
                return self.status.copy()
            if op == "cancel":
                if not r.get("job") or r["job"] != self.status.get("job"):
                    raise ValueError("任务已更换")
                if self.status.get("state") != "running":
                    return self.status.copy()
                self.stop.set()
                self.status.update(message="正在取消…")
                for key in ("device", "route", "renewable", "script"):
                    self.status.pop(key, None)
                return self.status.copy()
            self.idle()
            if op == "logout_via":
                self.via_login.clear()
                if self.pending and self.pending[2] and self.pending[2].get("via"):
                    self.pending = None
                if self.status.get("probe"):
                    self.status.update(message="已退出 ViaProxy 登录。", phase="via_logout")
                return dict(via_session=None)
            if op == "ticket":
                if r.get("job") and self._download_job() == r["job"]:
                    self.ticket = (uuid.uuid4().hex, time.monotonic() + 60, r["job"])
                    return dict(ticket=self.ticket[0])
                raise ValueError("没有可保存的存档副本")
            if op == "test_via":
                if set(r) != {"op", "version", "name"}:
                    raise ValueError("登录测试只需要 Java 版角色名和正式版版本号")
                name, version = r["name"], r["version"]
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_]{3,16}", name.strip()):
                    raise ValueError("请填写本人 3～16 位的 Java 版角色名")
                if not isinstance(version, str) or version not in VERSIONS:
                    raise ValueError("ViaProxy 登录测试仅支持已适配的正式版")
                self.catalog.resolve(version)
                target = dict(via=True, probe=True, name=name.strip())
                self.via_login.clear()
                return self._start_job(uuid.uuid4().hex, target, version, None, None, None)
            if op == "preview":
                self.pending = None
                return self.preview(r)
            if (
                op != "start"
                or r.get("confirm") is not True
                or not self.pending
                or self.pending[0] != r.get("key")
            ):
                raise ValueError("请先核对最新预览并确认建造")
            key, pid, target, version, dim, plan = self.pending
            with self.app._lock:
                if self.app.plan_id != pid:
                    raise ValueError("预演已过期，请重新检查计划")
            is_player = target and target.get("player")
            if is_player and target["session"]:
                self.account.require(target["session"])
            pwd = r.get("password") if target and not is_player else None
            if (
                target
                and not is_player
                and (
                    not isinstance(pwd, str)
                    or not pwd
                    or len(pwd.encode()) > 1400
                    or "\0" in pwd
                )
            ):
                raise ValueError("需要有效的 RCON 密码")
            return self._start_job(key, target, version, dim, plan, pwd)

    def _start_job(self, key, target, version, dim, plan, pwd):
        """Caller holds the site lock. Every job consumes pending reviews."""
        previous = self._download_job()
        self.pending = None
        self.renew = False
        self.stop.clear()
        self.status = dict(
            state="running",
            job=key,
            message="正在准备建造",
            done=0,
            total=1,
            download=False,
        )
        if target and target.get("probe"):
            self.status.update(probe=True, phase="via_start", message="正在准备 ViaProxy 登录测试")
            if previous:
                self.status["download_job"] = previous
        self.worker = threading.Thread(
            target=self.work, args=(target, version, dim, plan, pwd), daemon=True
        )
        self.worker.start()
        return self.status.copy()

    def progress(self, i, n, message):
        if self.stop.is_set():
            raise RuntimeError("已取消")
        with self.lock:
            self.status.update(message=message, done=i, total=n)

    def work(self, target, version, dim, plan, pwd):
        profile = login_stamp = None
        reused = False
        try:
            if target and target.get("via"):
                if not self.mobile or via.via_helper.mobile_root:
                    with self.lock:
                        if not target.get("probe"):
                            profile = self.via_login.copy_for(target["name"])
                        login_stamp = self.via_login.stamp
                        reused = bool(profile)
                        if reused:
                            self.status["reused"] = True
                        else:
                            profile = bytearray()

                def verified(actual):
                    # Called with the Site lock held, after role verification and
                    # before any player connection. Never replace a newer login
                    # from another window or restore a login after its logout.
                    nonlocal login_stamp
                    self.via_login.info()
                    if self.via_login.stamp != login_stamp:
                        raise via.LoginError("changed")
                    if profile and not reused:
                        self.via_login.remember(actual, profile)
                        login_stamp = self.via_login.stamp

                try:
                    msg = via.build(self, target, version, dim, plan, profile, verified)
                finally:
                    if profile and not target.get("probe"):
                        with self.lock:
                            if (self.via_login.info() and self.status.get("phase") == "via_connect"
                                    and self.via_login.stamp == login_stamp and profile != self.via_login.raw
                                    and self.via_login.name.lower() == target["name"].lower()):
                                self.via_login.remember(target["name"], profile)
            elif target and target.get("mcc"):
                msg = mcc.build(self, target, version, dim, plan)
            elif target and target.get("player"):
                msg = player.run(
                    target, version, dim, plan, self.account, self.progress
                )
            elif target:
                msg = java_remote.build_remote(
                    target, version, dim, plan, pwd, self.progress, self.catalog
                )
            else:
                dst = self.path / "pending.zip"
                msg = build_copy(self.archive, dst, self.meta, dim, plan, self.progress, self.catalog)
                self.progress(1, 1, "完成写入")
                dst.replace(self.output)
            with self.lock:
                if self.status.get("probe"):
                    if self.stop.is_set():
                        raise RuntimeError("已取消登录测试")
                    if profile:
                        self.via_login.remember(target["name"], profile)
                    self.status["phase"] = "via_verified"
                self.status.update(
                    state="done",
                    done=self.status["total"],
                    message=msg,
                    download=not target or bool(self.status.get("download_job")),
                )
        except Exception as e:
            msg = str(e) or "发生错误"
            if profile and not target.get("probe"):
                if reused and isinstance(e, via.LoginError) and e.kind in ("identity", "restore"):
                    with self.lock:
                        if (self.via_login.info() and self.via_login.stamp == login_stamp
                                and self.via_login.name.lower() == target["name"].lower()):
                            try:
                                self.via_login.clear()
                            except ValueError:
                                self.via_login.release()
                elif ("Failed to fill player data" in msg
                      or "Failed to authenticate with Mojang servers" in msg):
                    # A disconnect string is not proof of revocation. Upstream
                    # services can also throttle an otherwise valid login.
                    msg = "ViaProxy 未能完成进服验证，请检查网络。若持续失败，请重新测试登录"
            if target and target.get("via") and self.status.get("phase") != "via_connect":
                # The connection gate in via.build hasn't been crossed. A new
                # preview is required, never replay an old build confirmation.
                with self.lock:
                    self.status["download"] = bool(self.status.get("download_job"))
                    if self.stop.is_set():
                        self.status.update(state="cancelled", phase="via_cancelled",
                                           message="已取消登录，未发送建造操作。")
                    else:
                        code = e.kind if isinstance(e, via.LoginError) else "component"
                        msg = str(via.LoginError(code))
                        self.status.update(state="error", phase="via_error",
                                           error_code="via_" + code, retryable=True,
                                           message=msg + "。未发送建造操作。")
                return
            if target:
                msg = (
                    msg.replace(pwd, "***") if pwd else msg
                ) + "。已发送的操作不会自动撤回，重试前请检查世界。"
            else:
                (self.path / "pending.zip").unlink(missing_ok=True)
                msg += "。原始存档未改动。"
            with self.lock:
                self.status.update(
                    state="cancelled" if self.stop.is_set() else "error", message=msg
                )
        finally:
            if profile is not None:
                profile[:] = bytes(len(profile))
                profile.clear()

    def download(self, job):
        with self.lock:
            if not job or job != self._download_job():
                raise ValueError("没有可下载的存档副本")
            return self.output.open("rb"), self.output.stat().st_size

    def redeem(self, nonce):
        with self.lock:
            if (
                not self.ticket
                or self.ticket[0] != nonce
                or time.monotonic() > self.ticket[1]
            ):
                raise ValueError("下载链接已失效，请重新点保存")
            job = self.ticket[2]
            self.ticket = None
            return self.download(job)
