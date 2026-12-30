"""In-process Minecraft command executor backed by the attached Java agent."""
from __future__ import annotations

import threading

from .agent_bridge import (
    AgentBridgeClient,
    AgentBridgeError,
    attach_agent,
    read_target_info,
    resolve_runtime_profiles,
)


class AgentExecutor:
    """Execute commands inside the target JVM without touching UI, keys, or focus."""

    def __init__(self, pid: int, delay: float = 0.05, java_path: str = ""):
        self.pid = int(pid)
        if self.pid <= 0:
            raise AgentBridgeError("游戏 PID 无效")
        self.delay = max(0.0, min(5.0, float(delay)))
        self.java_path = java_path or ""
        self._client: AgentBridgeClient | None = None
        self._lock = threading.Lock()
        self.connection_info: dict = {}

    def start(self) -> None:
        target = read_target_info(self.pid)
        profiles = resolve_runtime_profiles(target)
        client, info = attach_agent(target, profiles, self.java_path)
        with self._lock:
            old = self._client
            self._client = client
            self.connection_info = info
        if old is not None:
            old.close()

    def ping(self) -> dict:
        client = self._require_client()
        return client.ping()

    def execute(self, command: str) -> str:
        client = self._require_client()
        result = client.execute(command)
        if self.delay:
            import time
            time.sleep(self.delay)
        return result

    def query_world_blocks(self, points: list[tuple[int, int, int]]) -> list[str | None]:
        return self._require_client().query_blocks(points)

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.close()

    def _require_client(self) -> AgentBridgeClient:
        with self._lock:
            if self._client is None:
                raise AgentBridgeError("游戏内 Agent 尚未连接")
            return self._client


def test_agent_connection(pid: int, java_path: str = "") -> dict:
    executor = AgentExecutor(pid, delay=0, java_path=java_path)
    try:
        executor.start()
        info = executor.ping()
        return {
            "ok": True,
            "in_world": bool(info.get("in_world")),
            "profile": info.get("profile", ""),
            "mc_class": info.get("mc_class", ""),
            "message": (
                "Agent 已注入并处于世界中，可以直接还原"
                if info.get("in_world")
                else "Agent 已注入成功，但当前还未进入世界/服务器（请进入世界后再开始还原）"
            ),
        }
    finally:
        executor.close()


def activate_capture(pid: int, java_path: str = "") -> dict:
    executor = AgentExecutor(pid, delay=0, java_path=java_path)
    try:
        executor.start()
        if not executor.connection_info.get("in_world"):
            raise AgentBridgeError("请先进入游戏世界")
        executor._require_client().enable_capture()
        return {"ok": True, "pid": str(pid)}
    finally:
        executor.close()
