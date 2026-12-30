from __future__ import annotations

import time
import unittest
from unittest.mock import patch

from restorer.agent_bridge import AgentBridgeError
from restorer.service import AppState
from tests.nbt_helper import make_litematic


class FakeAgentExecutor:
    fail_all = False

    def __init__(self, pid, delay=0.05, java_path=""):
        self.pid = pid
        self.delay = delay
        self.java_path = java_path
        self.commands = []
        self.started = False
        self.closed = False
        self.connection_info = {"profile": "official-named", "in_world": True}
        self.in_world = True
        self.world_responses = None
        self.query_calls = []

    def ping(self):
        return {"in_world": self.in_world, "profile": "official-named", "mc_class": "net.minecraft.client.Minecraft"}

    def query_world_blocks(self, points):
        self.query_calls.append(list(points))
        if self.world_responses is None:
            return [None] * len(points)
        return [self.world_responses.get(p, "Block{minecraft:air}") for p in points]

    def start(self):
        self.started = True

    def execute(self, command):
        if self.fail_all:
            raise AgentBridgeError("simulated in-game failure")
        self.commands.append(command)
        return "已调用游戏内指令接口"

    def close(self):
        self.closed = True


class FlakyAgentExecutor(FakeAgentExecutor):
    def execute(self, command):
        self.commands.append(command)
        if len(self.commands) == 1:
            raise AgentBridgeError("permission denied once")
        return "已调用游戏内指令接口"


class ServiceBuildTests(unittest.TestCase):
    def make_state(self, spaced=False):
        state = AppState()
        if spaced:
            # 12 separated stone blocks -> 12 individual setblock commands.
            indices = [1 if x % 2 == 0 else 0 for x in range(23)]
            regions = [{"name": "多块", "size": (23, 1, 1), "palette": ["minecraft:air", "minecraft:stone"], "indices": indices}]
        else:
            regions = [{"name": "单块", "size": (1, 1, 1), "palette": ["minecraft:stone"], "indices": [0]}]
        state.load_bytes(make_litematic(regions), "test.litematic")
        return state

    def wait_finished(self, state, timeout=5):
        deadline = time.time() + timeout
        status = state.status()
        while time.time() < deadline:
            status = state.status()
            if status["state"] in {"completed", "error", "stopped"}:
                return status
            time.sleep(0.02)
        return status

    def test_complete_build_with_agent_commands(self):
        state = self.make_state()
        plan = state.make_plan({"center": [0, 64, 0]})
        executor = FakeAgentExecutor(123)
        with patch("restorer.service.AgentExecutor", return_value=executor):
            state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123, "delay": 0, "jdk_path": "D:/jdk"})
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "completed", status)
        self.assertEqual(status["transport"], "agent")
        self.assertEqual(status["sent"], 1)
        self.assertEqual(status["failed"], 0)
        self.assertEqual(executor.commands, ["/setblock 0 64 0 minecraft:stone replace"])
        self.assertTrue(executor.started)
        self.assertTrue(executor.closed)

    def test_stale_plan_cannot_start(self):
        state = self.make_state()
        first = state.make_plan({})
        second = state.make_plan({"center": [1, 64, 1]})
        with self.assertRaisesRegex(Exception, "重新生成预览"):
            state.start_build({"plan_id": first["plan_id"], "confirm": True, "channel": "agent", "pid": 123})
        self.assertNotEqual(first["plan_id"], second["plan_id"])

    def test_non_agent_channels_including_old_chat_and_rcon_rejected(self):
        state = self.make_state()
        plan = state.make_plan({})
        for channel in ("network", "chat", "rcon"):
            with self.subTest(channel=channel):
                with self.assertRaisesRegex(Exception, "仅支持游戏内 Agent"):
                    state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": channel, "pid": 123})

    def test_default_channel_is_agent(self):
        state = self.make_state()
        plan = state.make_plan({})
        executor = FakeAgentExecutor(123)
        with patch("restorer.service.AgentExecutor", return_value=executor) as cls_mock:
            status = state.start_build({"plan_id": plan["plan_id"], "confirm": True, "pid": 123, "jdk_path": "E:/java21"})
            self.assertEqual(status["transport"], "agent")
            self.assertEqual(cls_mock.call_args.kwargs.get("java_path"), "E:/java21")
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "completed", status)
        self.assertEqual(executor.commands, ["/setblock 0 64 0 minecraft:stone replace"])

    def test_consecutive_failures_abort_build_safely(self):
        state = self.make_state(spaced=True)
        plan = state.make_plan({})
        self.assertEqual(plan["command_count"], 12)
        FakeAgentExecutor.fail_all = True
        try:
            executor = FakeAgentExecutor(123)
            with patch("restorer.service.AgentExecutor", return_value=executor):
                state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123})
                status = self.wait_finished(state)
        finally:
            FakeAgentExecutor.fail_all = False
        self.assertEqual(status["state"], "error", status)
        self.assertEqual(status["failed"], 10)
        self.assertIn("连续 10 条", status["message"])
        self.assertTrue(executor.closed)

    def test_single_failure_is_counted_and_build_continues(self):
        state = self.make_state(spaced=True)
        plan = state.make_plan({})
        executor = FlakyAgentExecutor(123)
        with patch("restorer.service.AgentExecutor", return_value=executor):
            state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123})
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "completed", status)
        self.assertEqual(status["failed"], 1)
        self.assertEqual(status["sent"], plan["command_count"] - 1)
        self.assertIn("失败", status["message"])

    def test_world_detection_skips_matching_and_unknown_is_kept(self):
        state = self.make_state(spaced=True)
        plan = state.make_plan({})
        positions = sorted(state.plan.blocks)
        # 10 positions already stone, 2 unknown (None -> kept safely).
        world = {p: "Block{minecraft:stone}" for p in positions[:10]}
        executor = FakeAgentExecutor(123)
        executor.world_responses = world
        original_query = executor.query_world_blocks
        executor.query_world_blocks = lambda pts: [world.get(p) for p in pts]
        with patch("restorer.service.AgentExecutor", return_value=executor):
            state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123, "skip_existing": True})
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "completed", status)
        self.assertEqual(status["skipped_blocks"], 10)
        self.assertEqual(status["total"], 2)
        self.assertEqual(status["sent"], 2)
        self.assertEqual(len(executor.commands), 2)

    def test_all_matching_sends_zero_commands(self):
        state = self.make_state(spaced=True)
        plan = state.make_plan({})
        world = {p: "Block{minecraft:stone}" for p in state.plan.blocks}
        executor = FakeAgentExecutor(123)
        executor.query_world_blocks = lambda pts: [world.get(p) for p in pts]
        with patch("restorer.service.AgentExecutor", return_value=executor):
            state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123, "skip_existing": True})
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "completed", status)
        self.assertEqual(status["skipped_blocks"], 12)
        self.assertEqual(status["sent"], 0)
        self.assertEqual(status["total"], 0)
        self.assertEqual(executor.commands, [])
        self.assertIn("无需执行", status["message"])

    def test_skip_existing_false_bypasses_world_scan(self):
        state = self.make_state(spaced=True)
        plan = state.make_plan({})
        executor = FakeAgentExecutor(123)
        world = {p: "Block{minecraft:stone}" for p in state.plan.blocks}
        executor.query_world_blocks = lambda pts: [world.get(p) for p in pts]
        with patch("restorer.service.AgentExecutor", return_value=executor):
            state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123, "skip_existing": False})
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "completed", status)
        self.assertEqual(status["skipped_blocks"], 0)
        self.assertEqual(status["sent"], 12)
        self.assertEqual(len(executor.query_calls), 0)

    def test_not_in_world_aborts_before_scan_or_commands(self):
        state = self.make_state(spaced=True)
        plan = state.make_plan({})
        executor = FakeAgentExecutor(123)
        executor.in_world = False
        with patch("restorer.service.AgentExecutor", return_value=executor):
            state.start_build({"plan_id": plan["plan_id"], "confirm": True, "channel": "agent", "pid": 123})
            status = self.wait_finished(state)
        self.assertEqual(status["state"], "error", status)
        self.assertIn("尚未进入世界", status["message"])
        self.assertEqual(executor.commands, [])

    def test_agent_connection_test_calls_backend(self):
        state = self.make_state()
        expected = {"ok": True, "in_world": True, "profile": "official-named", "mc_class": "net.minecraft.client.Minecraft", "message": "ok"}
        with patch("restorer.service.test_agent_connection", return_value=expected) as mocked:
            result = state.test_agent({"pid": 4321, "jdk_path": "D:/jdk17"})
        self.assertEqual(result, expected)
        mocked.assert_called_once_with(4321, "D:/jdk17")


if __name__ == "__main__":
    unittest.main()
