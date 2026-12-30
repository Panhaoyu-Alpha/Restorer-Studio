"""Real JVM Attach API integration tests against simulated game classes.

These tests launch actual Java 17 / Java 21 processes, attach restorer-agent.jar,
and verify commands execute on the target JVM's game thread (no screen input).
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from restorer.agent_bridge import (
    AgentBridgeError,
    NAMED_PROFILE,
    TargetInfo,
    attach_agent,
)
from restorer.agent_executor import AgentExecutor
from scripts.build_agent import build_agent, find_build_javac

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ROOT = Path(__file__).resolve().parents[1]

BPPOS = r"""
package net.minecraft.core;
public class BlockPos {
    public final int x, y, z;
    public BlockPos(int x, int y, int z) { this.x = x; this.y = y; this.z = z; }
}
"""
LEVEL_JAVA = r"""
package net.minecraft.client.multiplayer;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
public class ClientLevel {
    private final Map<String, String> world = new ConcurrentHashMap<>();
    public ClientLevel() {
        try {
            String path = System.getProperty("mock.world", "");
            if (!path.isEmpty()) {
                java.nio.file.Path p = java.nio.file.Paths.get(path);
                if (java.nio.file.Files.exists(p)) {
                    for (String line : java.nio.file.Files.readAllLines(p, java.nio.charset.StandardCharsets.UTF_8)) {
                        String[] parts = line.split(" ", 4);
                        if (parts.length == 4) world.put(parts[0] + " " + parts[1] + " " + parts[2], parts[3]);
                    }
                }
            }
        } catch (Exception e) { throw new RuntimeException(e); }
    }
    public boolean hasChunk(int cx, int cz) { return cx != 99; }
    public String getBlockState(net.minecraft.core.BlockPos pos) {
        return world.getOrDefault(pos.x + " " + pos.y + " " + pos.z, "Block{minecraft:air}");
    }
}
"""
NMC = r"""
package net.minecraft.client;
public class Minecraft {
    private static final Minecraft INSTANCE = new Minecraft();
    private final net.minecraft.client.multiplayer.ClientPacketListener conn = new net.minecraft.client.multiplayer.ClientPacketListener();
    public final net.minecraft.client.multiplayer.ClientLevel level = new net.minecraft.client.multiplayer.ClientLevel();
    private final java.util.concurrent.ExecutorService loop = java.util.concurrent.Executors.newSingleThreadExecutor(r -> new Thread(r, "mock-game-main"));
    public static Minecraft getInstance() { return INSTANCE; }
    public net.minecraft.client.multiplayer.ClientPacketListener getConnection() { return conn; }
    public void execute(Runnable r) { loop.execute(r); }
}
"""
NCONN = r"""
package net.minecraft.client.multiplayer;
public class ClientPacketListener {
    private static final Object LOCK = new Object();
    public void sendCommand(String command) {
        if (command.contains("fail-test")) throw new RuntimeException("simulated failure");
        try {
            synchronized (LOCK) {
                java.nio.file.Path p = java.nio.file.Paths.get(System.getProperty("mock.out"));
                java.nio.file.Files.writeString(p, Thread.currentThread().getName() + "|" + command + System.lineSeparator(),
                    java.nio.charset.StandardCharsets.UTF_8, java.nio.file.StandardOpenOption.CREATE, java.nio.file.StandardOpenOption.APPEND);
            }
        } catch (Exception e) { throw new RuntimeException(e); }
    }
}
"""
IMC = r"""
package net.minecraft;
public class class_310 {
    private static final class_310 INSTANCE = new class_310();
    private final net.minecraft.class_634 conn = new net.minecraft.class_634();
    private final java.util.concurrent.ExecutorService loop = java.util.concurrent.Executors.newSingleThreadExecutor(r -> new Thread(r, "mock-game-main"));
    public static class_310 method_1551() { return INSTANCE; }
    public net.minecraft.class_634 method_1562() { return conn; }
    public void execute(Runnable r) { loop.execute(r); }
}
"""
ICONN = r"""
package net.minecraft;
public class class_634 {
    private static final Object LOCK = new Object();
    public void method_45730(String command) {
        if (command.contains("fail-test")) throw new RuntimeException("simulated failure");
        try {
            synchronized (LOCK) {
                java.nio.file.Path p = java.nio.file.Paths.get(System.getProperty("mock.out"));
                java.nio.file.Files.writeString(p, Thread.currentThread().getName() + "|" + command + System.lineSeparator(),
                    java.nio.charset.StandardCharsets.UTF_8, java.nio.file.StandardOpenOption.CREATE, java.nio.file.StandardOpenOption.APPEND);
            }
        } catch (Exception e) { throw new RuntimeException(e); }
    }
}
"""
MAIN = r"""
public class MockMain {
    public static void main(String[] args) throws Exception {
        for (String c : new String[]{"net.minecraft.client.Minecraft", "net.minecraft.class_310"}) {
            try { Class.forName(c); } catch (ClassNotFoundException ignored) {}
        }
        java.nio.file.Files.writeString(java.nio.file.Paths.get(System.getProperty("mock.ready")), "ready");
        Thread.sleep(180000);
    }
}
"""


def _run(cmd):
    return subprocess.run(
        cmd, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=NO_WINDOW, timeout=60,
    )


class RealJvmAttachTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent_jar = build_agent()
        javac = find_build_javac()
        cls.java21_home = Path(os.environ.get("STUDIO_TEST_JAVA_HOME",javac.parent.parent))
        cls.java17_home = Path(r"D:\zulu17.64.17-ca-jdk17.0.18-win_x64")
        cls.tmp_ctx = tempfile.TemporaryDirectory(prefix="lr-jvm-it-")
        cls.tmp = Path(cls.tmp_ctx.name)

        named_src = cls.tmp / "named-src"
        for rel, code in [
            ("net/minecraft/client/Minecraft.java", NMC),
            ("net/minecraft/client/multiplayer/ClientPacketListener.java", NCONN),
            ("net/minecraft/client/multiplayer/ClientLevel.java", LEVEL_JAVA),
            ("net/minecraft/core/BlockPos.java", BPPOS),
            ("MockMain.java", MAIN),
        ]:
            p = named_src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(code, encoding="utf-8")
        cls.named_cp = cls.tmp / "named-classes"
        cls.named_cp.mkdir()
        _run([str(javac), "--release", "17", "-encoding", "UTF-8", "-d", str(cls.named_cp)]
             + [str(p) for p in named_src.rglob("*.java")])

        inter_src = cls.tmp / "inter-src"
        for rel, code in [
            ("net/minecraft/class_310.java", IMC),
            ("net/minecraft/class_634.java", ICONN),
            ("MockMain.java", MAIN),
        ]:
            p = inter_src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(code, encoding="utf-8")
        cls.inter_cp = cls.tmp / "inter-classes"
        cls.inter_cp.mkdir()
        _run([str(javac), "--release", "17", "-encoding", "UTF-8", "-d", str(cls.inter_cp)]
             + [str(p) for p in inter_src.rglob("*.java")])

        cls._procs = []

    @classmethod
    def tearDownClass(cls):
        for proc, _out in cls._procs:
            if proc.poll() is None:
                proc.kill()
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
            _out.close()
        cls.tmp_ctx.cleanup()

    def _launch(self, label, java_home, cp, extra_args=None):
        java_exe = Path(java_home) / "bin" / ("java.exe" if os.name=="nt" else "java")
        ready_file = self.tmp / f"{label}.ready"
        log_file = self.tmp / f"{label}.log.txt"
        out_stream = open(self.tmp / f"{label}.stdout.txt", "w", encoding="utf-8")
        proc = subprocess.Popen(
            [str(java_exe), f"-Dmock.out={log_file}", f"-Dmock.ready={ready_file}",
             *(extra_args or []),
             "-Xms16m", "-Xmx64m", "-XX:ReservedCodeCacheSize=32m", "-XX:MaxMetaspaceSize=48m",
             "-cp", str(cp), "MockMain"],
            stdout=out_stream, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
        )
        self._procs.append((proc, out_stream))

        def _cleanup(p=proc, stream=out_stream):
            if p.poll() is None:
                p.kill()
            try:
                p.wait(timeout=10)
            except Exception:
                pass
            stream.close()

        self.addCleanup(_cleanup)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise AssertionError(f"mock JVM exited early: {proc.returncode}")
            if ready_file.is_file():
                break
            time.sleep(0.05)
        self.assertTrue(ready_file.is_file(), "mock JVM 未在预期时间内就绪")
        target = TargetInfo(proc.pid, str(java_exe), ["java", *(extra_args or []), "-cp", str(cp)], "", "mock")
        return target, log_file

    def test_startup_agent(self):
        from unittest.mock import patch
        target, log_file = self._launch("startup", self.java21_home, self.named_cp, [
            f"-Duser.home={self.tmp}", f"-javaagent:{self.agent_jar}=studio"])
        with patch.object(Path, "home", return_value=self.tmp):
            for _ in range(2):
                client, info = attach_agent(target, [dict(NAMED_PROFILE)])
                try:
                    self.assertTrue(info["in_world"])
                    self.assertEqual(client.query_blocks([(0, 64, 0)]), ["Block{minecraft:air}"])
                    with self.assertRaisesRegex(AgentBridgeError, "26.1"):
                        client.enable_capture()  # mock has no game classes
                    client.execute("/setblock 1 64 2 minecraft:stone replace")
                finally:
                    client.close()
        self.assertEqual(len(log_file.read_text().splitlines()), 2)

    def test_01_named_runtime_java21_attach_and_reattach(self):
        target, log_file = self._launch("named21", self.java21_home, self.named_cp)
        client, info = attach_agent(target, [dict(NAMED_PROFILE)])
        self.assertTrue(info["in_world"])
        self.assertEqual(info["profile"], "official-named")
        client.execute("/setblock 1 64 2 minecraft:stone replace")
        client.execute("fill 0 64 0 2 64 0 minecraft:stone replace")
        client.close()

        # Re-attach with a fresh port/token; old bridge listener must be replaced cleanly.
        client2, info2 = attach_agent(target, [dict(NAMED_PROFILE)])
        client2.execute("/setblock 5 70 5 minecraft:glass keep")
        client2.close()
        lines = log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, [
            "mock-game-main|setblock 1 64 2 minecraft:stone replace",
            "mock-game-main|fill 0 64 0 2 64 0 minecraft:stone replace",
            "mock-game-main|setblock 5 70 5 minecraft:glass keep",
        ])

    def test_02_intermediary_namespace_selected_and_error_feedback(self):
        inter_profile = {
            "label": "fabric-intermediary", "mc": "net.minecraft.class_310",
            "getInstance": "method_1551", "getConnection": "method_1562",
            "conn": "net.minecraft.class_634", "sendCommand": "method_45730", "execute": "execute",
        }
        target, log_file = self._launch("inter21", self.java21_home, self.inter_cp)
        client, info = attach_agent(target, [inter_profile, dict(NAMED_PROFILE)])
        try:
            self.assertEqual(info["profile"], "fabric-intermediary")
            self.assertEqual(info["mc_class"], "net.minecraft.class_310")
            with self.assertRaisesRegex(AgentBridgeError, "simulated failure"):
                client.execute("/fail-test")
            with self.assertRaisesRegex(AgentBridgeError, "256"):
                client.execute("/" + "x" * 300)
            client.execute("/setblock 9 64 9 minecraft:dirt replace")
        finally:
            client.close()
        lines = log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, ["mock-game-main|setblock 9 64 9 minecraft:dirt replace"])

    def test_query_blocks_reads_live_world_and_unknown_chunks(self):
        world_file = self.tmp / "world_query_seed.txt"
        world_file.write_text(
            "0 64 0 Block{minecraft:oak_log}[axis=z]\n1 64 0 Block{minecraft:dirt}\n",
            encoding="utf-8",
        )
        target, _ = self._launch("worldq", self.java21_home, self.named_cp, extra_args=[f"-Dmock.world={world_file}"])
        client, _info = attach_agent(target, [dict(NAMED_PROFILE)])
        try:
            pts = [(0, 64, 0), (1, 64, 0), (2, 64, 0), (99 * 16 + 1, 64, 0), (5, 64, 5)]
            values = client.query_blocks(pts, batch_size=2)
        finally:
            client.close()
        self.assertEqual(values[0], "Block{minecraft:oak_log}[axis=z]")
        self.assertEqual(values[1], "Block{minecraft:dirt}")
        self.assertEqual(values[2], "Block{minecraft:air}")
        self.assertIsNone(values[3])  # hasChunk=false -> unknown, never skip
        self.assertEqual(values[4], "Block{minecraft:air}")

    @unittest.skipUnless(Path(r"D:\zulu17.64.17-ca-jdk17.0.18-win_x64\bin\java.exe").is_file(), "本机无 JDK 17")
    def test_03_java17_jvm_target_via_agent_executor(self):
        target, log_file = self._launch("named17", self.java17_home, self.named_cp)
        executor = AgentExecutor(target.pid, delay=0)
        try:
            executor.start()
            ping = executor.ping()
            self.assertTrue(ping["in_world"])
            executor.execute("/fill 0 64 0 5 64 5 minecraft:oak_planks replace")
        finally:
            executor.close()
        lines = log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, ["mock-game-main|fill 0 64 0 5 64 5 minecraft:oak_planks replace"])


if __name__ == "__main__":
    unittest.main()
