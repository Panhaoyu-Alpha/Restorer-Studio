"""Read-only Minecraft Java process discovery (no process-memory access)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class ProcessDiscoveryError(RuntimeError):
    pass


@dataclass(slots=True)
class MinecraftProcess:
    pid: int
    name: str
    executable: str
    command_line: list[str]
    game_dir: str
    version: str
    confidence: int
    log_path: str = ""

    @property
    def likely_minecraft(self) -> bool:
        return self.confidence >= 2

    def to_dict(self) -> dict:
        return {
            "pid": self.pid,
            "name": self.name,
            "executable": self.executable,
            "game_dir": self.game_dir,
            "version": self.version,
            "confidence": self.confidence,
            "likely_minecraft": self.likely_minecraft,
            "log_path": self.log_path,
            "log_exists": bool(self.log_path and Path(self.log_path).is_file()),
        }


def find_minecraft_processes(include_all_java: bool = False) -> list[MinecraftProcess]:
    try:
        import psutil
    except ImportError as exc:
        raise ProcessDiscoveryError("检测游戏进程需要 psutil。可用 python -m pip install psutil 安装。离线编辑和存档分析仍可使用。") from exc

    found = []
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline", "cwd"]):
        try:
            name = (process.info.get("name") or "").lower()
            if name not in {"java.exe", "javaw.exe", "java", "javaw"}:
                continue
            cmdline = list(process.info.get("cmdline") or [])
            joined = " ".join(cmdline).lower()
            markers = (
                "minecraft", "net.minecraft", "fabric", "forge", "quilt",
                "cpw.mods", "neoforge", "mojang", "lunarclient", "badlion",
            )
            confidence = sum(1 for marker in markers if marker in joined)
            if name == "javaw.exe":
                confidence += 1
            if not include_all_java and confidence < 2:
                continue
            game_dir = _argument_value(cmdline, "--gamedir")
            cwd = process.info.get("cwd") or ""
            if game_dir and not os.path.isabs(game_dir):
                game_dir = str(Path(cwd, game_dir).resolve())
            if not game_dir:
                game_dir = cwd
            version = _argument_value(cmdline, "--version")
            log_path = str(Path(game_dir, "logs", "latest.log")) if game_dir else ""
            found.append(MinecraftProcess(
                pid=process.pid,
                name=process.info.get("name") or name,
                executable=process.info.get("exe") or "",
                command_line=cmdline,
                game_dir=game_dir,
                version=version or "未识别",
                confidence=confidence,
                log_path=log_path,
            ))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
    return sorted(found, key=lambda p: (-p.confidence, p.pid))


def read_latest_log(process: MinecraftProcess, max_lines: int = 80) -> list[str]:
    if not process.log_path or not Path(process.log_path).is_file():
        raise ProcessDiscoveryError("未找到该进程的游戏 logs/latest.log")
    path = Path(process.log_path)
    # latest.log is local game output; read only a bounded tail, never modify it.
    with path.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(0, size - 256 * 1024))
        text = stream.read().decode("utf-8", errors="replace")
    return text.splitlines()[-max_lines:]


def _argument_value(arguments: list[str], wanted: str) -> str:
    wanted = wanted.lower()
    for index, argument in enumerate(arguments):
        if argument.lower() == wanted and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.lower().startswith(wanted + "="):
            return argument.split("=", 1)[1]
    return ""
