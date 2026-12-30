"""Thread-safe application state and controllable build worker."""

from __future__ import annotations

import copy
import threading
import time
import uuid
from pathlib import Path

from .agent_executor import AgentExecutor, test_agent_connection
from .contents import overview
from .planner import (
    plan_commands,
    BuildPlan,
    PlacementConfig,
    PlanningError,
    build_commands,
    create_plan,
)
from .schematic import LitematicSchematic, SchematicError
from .world_filter import WorldScanCancelled, scan_and_filter_blocks


class BuildStateError(RuntimeError):
    pass


class AppState:
    def __init__(self):
        self._lock = threading.RLock()
        self.schematic: LitematicSchematic | None = None
        self.source_id = ""
        self.plan: BuildPlan | None = None
        self.plan_id = ""
        self._executor = None
        self._worker: threading.Thread | None = None
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._status = self._empty_status()

    @staticmethod
    def _empty_status() -> dict:
        return {
            "state": "idle",
            "current": 0,
            "total": 0,
            "sent": 0,
            "failed": 0,
            "skipped_blocks": 0,
            "scanned_blocks": 0,
            "message": "尚未开始",
            "transport": "",
            "verified": False,
            "last_response": "",
            "log": [],
            "started_at": None,
            "finished_at": None,
        }

    def _ensure_not_building(self) -> None:
        if self._worker and self._worker.is_alive():
            raise BuildStateError("构建进行中，请先停止当前任务")

    def _check_revision(self, expected):
        if expected is not None and expected != self.source_id + "." + self.plan_id:
            raise BuildStateError("工作台已在其他页面更新，请刷新后重试")

    def workspace(self):
        """Return the current in-memory document, never credentials or a build confirmation."""
        with self._lock:
            result = {"source": None, "plan": None}
            if self.schematic is not None:
                result["source"] = dict(self.schematic.summary(), source_id=self.source_id)
            if self.plan is not None:
                result["plan"] = dict(self.plan.summary(), plan_id=self.plan_id,
                                      undo=len(self.history), redo=len(self.redo))
            return result

    def load_path(self, path: str, expected=None) -> dict:
        with self._lock:
            self._ensure_not_building()
        if not path or len(path) > 32768:
            raise SchematicError("请选择有效的 .litematic 文件")
        schematic = LitematicSchematic.load(Path(path))
        return self._set_schematic(schematic, expected)

    def load_bytes(self, data: bytes, name: str, expected=None) -> dict:
        with self._lock:
            self._ensure_not_building()
        if not data:
            raise SchematicError("上传文件为空")
        if len(data) > 256 * 1024 * 1024:
            raise SchematicError("压缩文件超过 256 MiB 安全上限")
        schematic = LitematicSchematic.loads(data, name=Path(name).name or "上传的投影")
        return self._set_schematic(schematic, expected)

    def _set_schematic(self, schematic: LitematicSchematic, expected=None) -> dict:
        with self._lock:
            self._ensure_not_building()
            self._check_revision(expected)
            self.source_id = uuid.uuid4().hex
            self.history, self.redo = [], []
            self.schematic = schematic
            self.plan = None
            self.plan_id = ""
            self._status = self._empty_status()
            return dict(schematic.summary(), source_id=self.source_id)

    def make_plan(self, options: dict) -> dict:
        with self._lock:
            self._ensure_not_building()
            if self.schematic is None:
                raise BuildStateError("请先加载投影文件")
            self._check_revision(options.get("revision"))
            previous = self.plan_id
            schematic = self.schematic
        config = parse_placement_config(options)
        plan = create_plan(schematic, config)
        with self._lock:
            self._ensure_not_building()
            if self.schematic is not schematic or previous != self.plan_id:
                raise BuildStateError("投影已切换，请重新预演")
            self.history, self.redo = [], []
            self.plan = plan
            self.plan_id = uuid.uuid4().hex
            self._status = self._empty_status()
            result = plan.summary()
            result["plan_id"] = self.plan_id
            return result

    def preview(self, y: int, expected=None) -> dict:
        with self._lock:
            self._check_revision(expected)
            if self.plan is None:
                raise BuildStateError("请先生成构建预览")
            return self.plan.layer_preview(y)

    def export_function(self, expected=None) -> tuple[str, str]:
        with self._lock:
            self._check_revision(expected)
            if self.plan is None:
                raise BuildStateError("请先生成构建预览")
            name = self.schematic.name if self.schematic else "litematica_build"
            safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
            return (
                f"{safe_name or 'litematica_build'}.mcfunction",
                self.plan.to_mcfunction(name),
            )

    def start_build(self, request: dict) -> dict:
        with self._lock:
            self._ensure_not_building()
            if (
                self.plan is None
                or not request.get("plan_id")
                or request["plan_id"] != self.plan_id
            ):
                raise BuildStateError("构建配置已变化，请重新生成预览")
            if request.get("confirm") is not True:
                raise BuildStateError("必须确认世界边界和覆盖范围")
            detail = overview(self.plan)
            if detail["long"] or detail["bad"]:
                raise BuildStateError(
                    "有指令超长或含特殊字符，未发送任何指令。请导出原版结构 NBT 或可用的函数"
                )
            if (
                detail["tiles"]
                and detail["write_tiles"]
                or detail["entities"]
                and detail["write_entities"]
            ) and request.get("confirm_contents") is not True:
                raise BuildStateError("请先核对并确认物品、方块实体和实体数据")
            channel = request.get("channel", "agent")
            if channel != "agent":
                raise BuildStateError("仅支持游戏内 Agent 指令模式")
            delay = _bounded_float(request.get("delay", 0.05), 0.0, 5.0, "指令间隔")
            pid = _integer(request.get("pid"), "游戏 PID")
            if pid <= 0:
                raise BuildStateError("请选择有效的 Minecraft 进程")
            java_path = str(request.get("jdk_path") or "")[:1024]
            try:
                executor = AgentExecutor(pid, delay=delay, java_path=java_path)
            except ValueError as exc:
                raise BuildStateError(str(exc)) from exc
            self._executor = executor
            self._pause.clear()
            self._stop.clear()
            self._status = self._empty_status()
            self._status.update(
                {
                    "state": "running",
                    "total": len(self.plan.commands),
                    "transport": "agent",
                    "verified": False,
                    "message": "正在附加游戏内 Agent",
                    "started_at": time.time(),
                }
            )
            skip_existing = request.get("skip_existing", True) is not False
            self._worker = threading.Thread(
                target=self._build_worker,
                args=(executor, skip_existing),
                daemon=True,
                name="litematica-build",
            )
            self._worker.start()
            return self.status()

    def test_agent(self, request: dict) -> dict:
        with self._lock:
            self._ensure_not_building()
        pid = _integer(request.get("pid"), "游戏 PID")
        if pid <= 0:
            raise BuildStateError("请选择 Minecraft 进程")
        java_path = str(request.get("jdk_path") or "")[:1024]
        return test_agent_connection(pid, java_path)

    def _build_worker(self, executor, skip_existing: bool = True) -> None:
        plan = self.plan
        assert plan is not None
        commands = list(plan.commands)
        total = len(commands)
        try:
            executor.start()
            ping = executor.ping()
            if not ping.get("in_world"):
                raise RuntimeError("游戏尚未进入世界或服务器，请先进入世界后再开始还原")
            info = getattr(executor, "connection_info", {}) or {}
            mode = (
                "Fabric intermediary"
                if info.get("profile") == "fabric-intermediary"
                else "官方命名"
            )
            self._update(
                message="游戏内 Agent 已连接，开始执行指令",
                log=f"游戏内 Agent 通道已建立（{mode}，进程内调用，不控制键鼠）",
            )

            if skip_existing:
                self._update(message="正在通过 Agent 扫描目标位置现有方块…")
                try:
                    filtered, scan_stats = scan_and_filter_blocks(
                        executor.query_world_blocks,
                        plan.blocks,
                        plan.config.replace_mode,
                        is_stopped=self._stop.is_set,
                        wait_if_paused=self._wait_pause,
                        on_progress=lambda done, scan_total, skipped: self._update(
                            skipped_blocks=skipped,
                            message=f"正在检测现有方块：{done}/{scan_total}（已跳过 {skipped} 格）",
                        ),
                    )
                except WorldScanCancelled:
                    self._update(
                        state="stopped",
                        message="已在世界方块检测阶段停止，未执行还原指令",
                    )
                    return
                # A matching block state is not evidence that inventory/NBT matches.
                if plan.config.write_tiles and plan.config.replace_mode == "replace":
                    for pos in plan.tiles:
                        if pos not in filtered:
                            scan_stats["skipped_blocks"] -= 1
                            filtered[pos] = plan.blocks[pos]
                commands, _, _, _ = plan_commands(
                    filtered, plan.config, plan.tiles, plan.entities
                )
                total = len(commands)
                skipped = scan_stats["skipped_blocks"]
                with self._lock:
                    self._status["skipped_blocks"] = skipped
                    self._status["scanned_blocks"] = scan_stats["scanned_blocks"]
                    self._status["total"] = total
                self._update(
                    message=f"世界检测完成，开始执行 {total} 条优化指令",
                    log=(
                        f"世界检测：扫描 {scan_stats['scanned_blocks']} 格，跳过 {skipped} 格，"
                        f"指令由 {len(plan.commands)} 条精简为 {total} 条"
                    ),
                )

            if not commands:
                self._update(
                    state="completed",
                    current=0,
                    total=0,
                    message=(
                        "世界检测后无需执行指令：目标方块均已符合要求"
                        if skip_existing
                        else "没有需要执行的指令"
                    ),
                    log="无需发送指令",
                )
                return

            consecutive_failures = 0
            for index, command in enumerate(commands):
                if self._stop.is_set():
                    break
                self._wait_pause()
                if self._stop.is_set():
                    break
                try:
                    response = executor.execute(command)
                except Exception as exc:
                    if self._stop.is_set():
                        break
                    if plan.tiles or plan.entities:
                        raise RuntimeError(
                            f"数据还原指令 {index+1} 发送失败，已停止。请检查已写入的部分：{exc}"
                        ) from exc
                    consecutive_failures += 1
                    with self._lock:
                        self._status["failed"] += 1
                        self._status["current"] = index + 1
                        self._status["last_response"] = str(exc)[-1000:]
                        self._status["log"].append(
                            f"指令 {index + 1} 失败：{str(exc)[:300]}"
                        )
                        self._status["log"] = self._status["log"][-200:]
                    if consecutive_failures >= 10:
                        raise RuntimeError(
                            f"连续 10 条指令执行失败，已保护性中止（最后错误：{exc}）"
                        ) from exc
                    continue
                consecutive_failures = 0
                with self._lock:
                    self._status["sent"] += 1
                    self._status["last_response"] = response[-1000:]
                    self._status["current"] = index + 1
                    if (index + 1) % 25 == 0 or index + 1 == total:
                        self._status["log"].append(
                            f"已处理 {index + 1}/{total} 条指令（已发送 {self._status['sent']}，失败 {self._status['failed']}）"
                        )
                        self._status["log"] = self._status["log"][-200:]
            with self._lock:
                sent, failed, current = (
                    self._status["sent"],
                    self._status["failed"],
                    self._status["current"],
                )
            if self._stop.is_set():
                self._update(
                    state="stopped",
                    message=f"已停止：处理 {current}/{total} 条（已发送 {sent}，失败 {failed}）",
                )
            elif failed:
                self._update(
                    state="completed",
                    message=f"构建结束：已发送 {sent} 条，失败 {failed} 条，请在游戏内核对",
                    log="构建任务结束（含失败项）",
                )
            else:
                skipped = self.status()["skipped_blocks"]
                extra = f"（另跳过已一致 {skipped} 格）" if skipped else ""
                self._update(
                    state="completed",
                    message=f"全部指令已通过游戏内接口发送{extra}，请在游戏内核对结果",
                    log="构建任务结束",
                )
        except Exception as exc:
            if self._stop.is_set():
                self._update(
                    state="stopped",
                    message=f"已停止，处理 {self._status['current']}/{total} 条",
                )
            else:
                self._update(state="error", message=str(exc), log="错误: " + str(exc))
        finally:
            try:
                executor.close()
            finally:
                with self._lock:
                    self._status["finished_at"] = time.time()
                    self._executor = None

    def _wait_pause(self) -> None:
        while self._pause.is_set() and not self._stop.is_set():
            time.sleep(0.1)

    def pause(self) -> dict:
        with self._lock:
            if self._status["state"] != "running":
                raise BuildStateError("当前任务不能暂停")
            self._pause.set()
            self._status["state"] = "paused"
            self._status["message"] = "已暂停（当前指令完成后生效）"
            return self.status()

    def resume(self) -> dict:
        with self._lock:
            if self._status["state"] != "paused":
                raise BuildStateError("当前任务不是暂停状态")
            self._pause.clear()
            self._status["state"] = "running"
            self._status["message"] = "继续构建"
            return self.status()

    def stop(self) -> dict:
        with self._lock:
            if not self._worker or not self._worker.is_alive():
                raise BuildStateError("当前没有运行中的任务")
            self._stop.set()
            self._pause.clear()
            self._status["message"] = "正在停止"
            executor = self._executor
        if executor is not None:
            executor.close()
        return self.status()

    def status(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._status)

    def _update(self, **values) -> None:
        with self._lock:
            log = values.pop("log", None)
            self._status.update(values)
            if log:
                self._status["log"].append(log)
                self._status["log"] = self._status["log"][-200:]


def parse_placement_config(options: dict) -> PlacementConfig:
    center_raw = options.get("center", [0, 64, 0])
    if not isinstance(center_raw, (list, tuple)) or len(center_raw) != 3:
        raise PlanningError("中心点格式无效")
    center = tuple(_integer(v, "中心坐标") for v in center_raw)
    regions_raw = options.get("regions", [])
    if not isinstance(regions_raw, list) or any(
        not isinstance(v, str) for v in regions_raw
    ):
        raise PlanningError("区域选择格式无效")
    return PlacementConfig(
        center=center,
        y_mode=str(options.get("y_mode", "base")),
        rotation=_integer(options.get("rotation", 0), "旋转角度"),
        mirror=str(options.get("mirror", "none")),
        include_air=options.get("include_air") is True,
        replace_mode=str(options.get("replace_mode", "replace")),
        regions=tuple(regions_raw),
        command_limit=250,
        write_tiles=options.get("write_tiles", True) is not False,
        write_entities=options.get("write_entities", True) is not False,
    )


def _integer(value, label: str) -> int:
    if isinstance(value, bool):
        raise BuildStateError(f"{label}必须是整数")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise BuildStateError(f"{label}必须是整数") from exc


def _bounded_float(value, minimum: float, maximum: float, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise BuildStateError(f"{label}无效") from exc
    if not minimum <= result <= maximum:
        raise BuildStateError(f"{label}必须在 {minimum}～{maximum} 之间")
    return result
