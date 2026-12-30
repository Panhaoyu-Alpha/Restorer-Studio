from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from restorer.agent_bridge import (
    TargetInfo,
    _clean_java_exe,
    build_intermediary_profile,
    find_attach_launcher,
    parse_proguard_text,
    parse_tiny_v1_text,
    probe_java,
)


SYNTH_PROGUARD = """
# synthetic proguard test data
net.minecraft.client.Minecraft -> a.b:
    10:10:net.minecraft.client.Minecraft getInstance() -> q
    11:11:net.minecraft.client.multiplayer.ClientPacketListener getConnection() -> c
net.minecraft.client.multiplayer.ClientPacketListener -> x.y:
    20:20:void sendCommand(java.lang.String) -> a
    21:21:void other(java.lang.String, int) -> a
net.minecraft.util.thread.BlockableEventLoop -> l.o:
    30:30:void execute(java.lang.Runnable) -> execute
"""

SYNTH_TINY = """v1\tofficial\tintermediary
CLASS\ta/b\tnet/minecraft/class_310
CLASS\tx/y\tnet/minecraft/class_634
CLASS\tl/o\tnet/minecraft/class_1255
METHOD\ta/b\t()La/b;\tq\tmethod_1551
METHOD\ta/b\t()Lx/y;\tc\tmethod_1562
METHOD\tx/y\t(Ljava/lang/String;)V\ta\tmethod_99999
"""


class MappingTests(unittest.TestCase):
    def test_proguard_and_tiny_parser_units(self):
        pg = parse_proguard_text(SYNTH_PROGUARD)
        self.assertEqual(pg.classes["net.minecraft.client.Minecraft"], "a.b")
        send = [m for m in pg.methods["net.minecraft.client.multiplayer.ClientPacketListener"] if m.java_name == "sendCommand"][0]
        self.assertEqual(send.obf_name, "a")
        self.assertEqual(send.param_types, ("java.lang.String",))

        classes, methods = parse_tiny_v1_text(SYNTH_TINY)
        self.assertEqual(classes["a/b"], "net/minecraft/class_310")
        self.assertEqual(methods[("x/y", "(Ljava/lang/String;)V", "a")], "method_99999")

    def test_build_intermediary_profile_exact_overload(self):
        with tempfile.TemporaryDirectory(prefix="lr-map-unit-") as tmp:
            root = Path(tmp)
            pg_file = root / "client.txt"
            pg_file.write_text(SYNTH_PROGUARD, encoding="utf-8")
            jar_file = root / "intermediary-test.jar"
            with zipfile.ZipFile(jar_file, "w") as zf:
                zf.writestr("mappings/mappings.tiny", SYNTH_TINY)
            profile = build_intermediary_profile(pg_file, jar_file)
        self.assertEqual(profile["mc"], "net.minecraft.class_310")
        self.assertEqual(profile["conn"], "net.minecraft.class_634")
        # Overload selection must pick (String)V -> method_99999, not the (String,int) overload.
        self.assertEqual(profile["sendCommand"], "method_99999")
        self.assertEqual(profile["getInstance"], "method_1551")
        self.assertEqual(profile["getConnection"], "method_1562")
        self.assertEqual(profile["execute"], "execute")

    def test_real_local_1_20_1_mappings_resolve_expected_names(self):
        root = Path(__file__).resolve().parents[1]
        pg_file = root / "mappings-cache" / "client-1.20.1.txt"
        inter_jar = Path(r"D:\minecraft\.minecraft\libraries\net\fabricmc\intermediary\1.20.1\intermediary-1.20.1.jar")
        if not pg_file.is_file() or not inter_jar.is_file():
            self.skipTest("本机无 1.20.1 映射缓存")
        profile = build_intermediary_profile(pg_file, inter_jar)
        self.assertEqual(profile["mc"], "net.minecraft.class_310")
        self.assertEqual(profile["conn"], "net.minecraft.class_634")
        self.assertEqual(profile["sendCommand"], "method_45730")
        self.assertEqual(profile["execute"], "execute")


class JavaAttachEnvironmentTests(unittest.TestCase):
    def test_clean_java_exe_handles_quoted_home_and_javaw(self):
        p = _clean_java_exe('"E:\\java21\\jdk\\jdk21\\bin\\java.exe"')
        self.assertEqual(p, Path(r"E:\java21\jdk\jdk21\bin\java.exe"))
        p2 = _clean_java_exe(Path(r"D:\runtime\bin\javaw.exe"))
        self.assertEqual(p2, Path(r"D:\runtime\bin\java.exe"))

    def test_jdk17_launcher_matched_for_java17_target(self):
        java17 = Path(r"D:\zulu17.64.17-ca-jdk17.0.18-win_x64\bin\java.exe")
        if not java17.is_file():
            self.skipTest("本机无 JDK 17")
        major, attach = probe_java(java17)
        self.assertEqual(major, 17)
        self.assertTrue(attach)
        target = TargetInfo(pid=1, executable=str(java17.parent / "javaw.exe"), command_line=[], game_dir="", version="1.20.1")
        launcher = find_attach_launcher(target)
        self.assertEqual(probe_java(launcher)[0], 17)


if __name__ == "__main__":
    unittest.main()
