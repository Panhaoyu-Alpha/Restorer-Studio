"""Attach a Java agent into Minecraft and exchange commands over loopback IPC.

No keyboard, mouse, clipboard, chat window, or raw process-memory writes are used.
"""
from __future__ import annotations

import base64
import functools
import itertools
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

NAMED_PROFILE = {
    "label": "official-named",
    "mc": "net.minecraft.client.Minecraft",
    "getInstance": "getInstance",
    "getConnection": "getConnection",
    "conn": "net.minecraft.client.multiplayer.ClientPacketListener",
    "sendCommand": "sendCommand",
    "execute": "execute",
    "levelField": "level",
    "getBlockState": "getBlockState",
    "hasChunk": "hasChunk",
    "blockPos": "net.minecraft.core.BlockPos",
}


class AgentBridgeError(RuntimeError):
    pass


@dataclass(slots=True)
class TargetInfo:
    pid: int
    executable: str
    command_line: list[str]
    game_dir: str
    version: str


@dataclass(frozen=True, slots=True)
class MethodEntry:
    java_name: str
    return_type: str
    param_types: tuple[str, ...]
    obf_name: str


@dataclass(frozen=True, slots=True)
class ProguardData:
    classes: dict[str, str]
    methods: dict[str, tuple[MethodEntry, ...]]
    fields: dict[str, dict[str, tuple[str, str]]]


def read_target_info(pid: int) -> TargetInfo:
    try:
        import psutil
    except ImportError as exc:
        raise AgentBridgeError("缺少 psutil 依赖") from exc
    try:
        proc = psutil.Process(int(pid))
        cmdline = list(proc.cmdline() or [])
        exe = proc.exe() or ""
        try:
            cwd = proc.cwd() or ""
        except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
            cwd = ""
    except (psutil.NoSuchProcess, psutil.ZombieProcess) as exc:
        raise AgentBridgeError(f"进程 {pid} 不存在或已退出") from exc
    except psutil.AccessDenied as exc:
        raise AgentBridgeError(f"无权读取进程 {pid}，请以相同权限（如管理员）运行本软件") from exc

    game_dir = _arg_value(cmdline, "--gamedir") or _arg_value(cmdline, "--gameDir")
    if game_dir and not os.path.isabs(game_dir) and cwd:
        game_dir = str(Path(cwd, game_dir).resolve())
    if not game_dir and "--version" in cmdline:
        game_dir = cwd
    version = _arg_value(cmdline, "--version") or ""
    return TargetInfo(int(pid), exe, cmdline, game_dir, version)


def _arg_value(arguments: list[str], wanted: str) -> str:
    target = wanted.lower()
    for i, arg in enumerate(arguments):
        low = arg.lower()
        if low == target and i + 1 < len(arguments):
            return arguments[i + 1]
        if low.startswith(target + "="):
            return arg.split("=", 1)[1]
    return ""


# ---------------------------------------------------------------------------
# ProGuard (Mojang client.txt) + Tiny v1 (Fabric intermediary) mapping helpers
# ---------------------------------------------------------------------------

_PRIMITIVE_DESC = {
    "byte": "B", "short": "S", "int": "I", "long": "J",
    "float": "F", "double": "D", "boolean": "Z", "char": "C", "void": "V",
}


def parse_proguard_text(text: str) -> ProguardData:
    classes: dict[str, str] = {}
    methods: dict[str, list[MethodEntry]] = {}
    fields: dict[str, dict[str, tuple[str, str]]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not raw.startswith((" ", "\t")) and line.endswith(":") and " -> " in line:
            orig, obf = line[:-1].split(" -> ", 1)
            current = orig.strip()
            classes[current] = obf.strip()
            methods.setdefault(current, [])
            fields.setdefault(current, {})
            continue
        if current is None or " -> " not in line:
            continue
        if "(" not in line:
            left_f, obf_f = line.rsplit(" -> ", 1)
            sig_f = re.sub(r"^(?:\d+:)+", "", left_f.strip()).strip()
            tokens_f = sig_f.rsplit(None, 1)
            if len(tokens_f) == 2:
                fields[current][tokens_f[1].strip()] = (tokens_f[0].strip(), obf_f.strip())
            continue
        left, obf_name = line.rsplit(" -> ", 1)
        sig = re.sub(r"^(?:\d+:)+", "", left.strip()).strip()
        if "(" not in sig or ")" not in sig:
            continue
        before = sig[:sig.index("(")].strip()
        tokens = before.rsplit(None, 1)
        if len(tokens) != 2:
            continue
        ret_type, java_name = tokens[0].strip(), tokens[1].strip()
        params_raw = sig[sig.index("(") + 1:sig.rindex(")")].strip()
        params = tuple(p.strip() for p in params_raw.split(",") if p.strip())
        methods[current].append(MethodEntry(java_name, ret_type, params, obf_name.strip()))
    return ProguardData(classes, {k: tuple(v) for k, v in methods.items()}, fields)


def _obf_type_desc(java_type: str, classes: dict[str, str]) -> str:
    java_type = java_type.strip()
    dims = 0
    while java_type.endswith("[]"):
        dims += 1
        java_type = java_type[:-2].strip()
    if java_type in _PRIMITIVE_DESC:
        base = _PRIMITIVE_DESC[java_type]
    else:
        obf = classes.get(java_type, java_type)
        base = "L" + obf.replace(".", "/") + ";"
    return "[" * dims + base


def _parse_tiny_v1_full(text: str) -> tuple[
    dict[str, str],
    dict[tuple[str, str, str], str],
    dict[tuple[str, str, str], str],
]:
    lines = text.splitlines()
    if not lines or not lines[0].startswith("v1"):
        raise AgentBridgeError("intermediary 映射不是支持的 Tiny v1 格式")
    classes: dict[str, str] = {}
    methods: dict[tuple[str, str, str], str] = {}
    fields: dict[tuple[str, str, str], str] = {}
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0] == "CLASS":
            classes[parts[1]] = parts[2]
        elif len(parts) >= 5 and parts[0] == "METHOD":
            methods[(parts[1], parts[2], parts[3])] = parts[4]
        elif len(parts) >= 5 and parts[0] == "FIELD":
            fields[(parts[1], parts[2], parts[3])] = parts[4]
    return classes, methods, fields


def parse_tiny_v1_text(text: str) -> tuple[dict[str, str], dict[tuple[str, str, str], str]]:
    classes, methods, _ = _parse_tiny_v1_full(text)
    return classes, methods


@functools.lru_cache(maxsize=4)
def _load_proguard_cached(path_str: str, mtime_ns: int) -> ProguardData:
    return parse_proguard_text(Path(path_str).read_text(encoding="utf-8", errors="replace"))


@functools.lru_cache(maxsize=4)
def _load_tiny_cached(jar_str: str, mtime_ns: int) -> tuple[
    dict[str, str],
    dict[tuple[str, str, str], str],
    dict[tuple[str, str, str], str],
]:
    path = Path(jar_str)
    with zipfile.ZipFile(path) as zf:
        tiny_name = next((n for n in zf.namelist() if n.endswith("mappings.tiny")), None)
        if tiny_name is None:
            raise AgentBridgeError(f"intermediary jar 内未找到 mappings.tiny: {path.name}")
        text = zf.read(tiny_name).decode("utf-8")
    return _parse_tiny_v1_full(text)


def build_intermediary_profile(proguard_path: Path, intermediary_jar: Path) -> dict:
    pg = _load_proguard_cached(str(proguard_path), proguard_path.stat().st_mtime_ns)
    tiny_classes, tiny_methods, tiny_fields = _load_tiny_cached(
        str(intermediary_jar), intermediary_jar.stat().st_mtime_ns
    )

    mc_official = "net.minecraft.client.Minecraft"
    conn_official = "net.minecraft.client.multiplayer.ClientPacketListener"
    loop_official = "net.minecraft.util.thread.BlockableEventLoop"
    for needed in (mc_official, conn_official):
        if needed not in pg.classes:
            raise AgentBridgeError(f"官方映射文件缺少目标类 {needed}")

    mc_obf_slash = pg.classes[mc_official].replace(".", "/")
    conn_obf_slash = pg.classes[conn_official].replace(".", "/")
    mc_rt = tiny_classes.get(mc_obf_slash, mc_obf_slash).replace("/", ".")
    conn_rt = tiny_classes.get(conn_obf_slash, conn_obf_slash).replace("/", ".")

    def runtime_method(owner_official: str, java_name: str, param_types: tuple[str, ...] | None = None) -> str:
        owner_obf_slash = pg.classes[owner_official].replace(".", "/")
        for entry in pg.methods.get(owner_official, ()):
            if entry.java_name != java_name:
                continue
            if param_types is not None and entry.param_types != param_types:
                continue
            desc = "(" + "".join(_obf_type_desc(p, pg.classes) for p in entry.param_types) + ")" + _obf_type_desc(entry.return_type, pg.classes)
            return tiny_methods.get((owner_obf_slash, desc, entry.obf_name), entry.obf_name)
        raise AgentBridgeError(f"官方映射中未找到方法 {owner_official}.{java_name}{param_types or ''}")

    def best_mapped_method(candidates: list[tuple[str, str, tuple[str, ...]]], default: str = "") -> str:
        fallback = default
        for owner_off, java_name, ptypes in candidates:
            if owner_off not in pg.classes:
                continue
            owner_obf = pg.classes[owner_off].replace(".", "/")
            for entry in pg.methods.get(owner_off, ()):
                if entry.java_name != java_name or entry.param_types != ptypes:
                    continue
                desc = "(" + "".join(_obf_type_desc(p, pg.classes) for p in entry.param_types) + ")" + _obf_type_desc(entry.return_type, pg.classes)
                key = (owner_obf, desc, entry.obf_name)
                if key in tiny_methods:
                    return tiny_methods[key]
                fallback = fallback or entry.obf_name
        if not fallback and default != "":
            raise AgentBridgeError(f"未找到方法映射 {candidates[0]}")
        return fallback

    execute_name = "execute"
    if loop_official in pg.classes:
        try:
            execute_name = runtime_method(loop_official, "execute", ("java.lang.Runnable",))
        except AgentBridgeError:
            execute_name = "execute"

    level_field = "field_1687"
    field_info = pg.fields.get(mc_official, {}).get("level")
    if field_info is not None:
        ftype, fobf = field_info
        fdesc = _obf_type_desc(ftype, pg.classes)
        level_field = tiny_fields.get((mc_obf_slash, fdesc, fobf), fobf)

    bp_official = "net.minecraft.core.BlockPos"
    bp_obf_slash = pg.classes[bp_official].replace(".", "/") if bp_official in pg.classes else "net/minecraft/class_2338"
    bp_rt = tiny_classes.get(bp_obf_slash, bp_obf_slash).replace("/", ".")

    return {
        "label": "fabric-intermediary",
        "mc": mc_rt,
        "getInstance": runtime_method(mc_official, "getInstance"),
        "getConnection": runtime_method(mc_official, "getConnection"),
        "conn": conn_rt,
        "sendCommand": runtime_method(conn_official, "sendCommand", ("java.lang.String",)),
        "execute": execute_name,
        "levelField": level_field,
        "getBlockState": best_mapped_method([
            ("net.minecraft.world.level.BlockGetter", "getBlockState", ("net.minecraft.core.BlockPos",)),
            ("net.minecraft.world.level.Level", "getBlockState", ("net.minecraft.core.BlockPos",)),
        ], "method_8320"),
        "hasChunk": best_mapped_method([
            ("net.minecraft.world.level.LevelReader", "hasChunk", ("int", "int")),
        ], ""),
        "blockPos": bp_rt,
    }


# ---------------------------------------------------------------------------
# Locate client jar, version metadata, intermediary jar and Mojang mappings
# ---------------------------------------------------------------------------

def _candidate_client_jars(target: TargetInfo) -> list[Path]:
    found: list[Path] = []
    game_dir = Path(target.game_dir) if target.game_dir else None
    if game_dir and game_dir.is_dir():
        found.extend(sorted(game_dir.glob("*.jar")))
    for i, arg in enumerate(target.command_line):
        if arg.lower() in {"-cp", "-classpath"} and i + 1 < len(target.command_line):
            for part in target.command_line[i + 1].split(os.pathsep):
                p = Path(part.strip('"'))
                if p.suffix.lower() == ".jar" and p.is_file():
                    found.append(p)
        elif arg.startswith("-Djava.class.path="):
            cp = arg.split("=", 1)[1]
            for part in cp.split(os.pathsep):
                p = Path(part.strip('"'))
                if p.suffix.lower() == ".jar" and p.is_file():
                    found.append(p)
    unique: list[Path] = []
    seen = set()
    for p in found:
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def _inspect_jars(jars: list[Path]) -> tuple[list[Path], list[Path]]:
    named, obfuscated = [], []
    for jar in jars[:600]:
        try:
            with zipfile.ZipFile(jar) as zf:
                names = set(zf.namelist())
            if "net/minecraft/client/Minecraft.class" in names:
                named.append(jar)
            elif "net/minecraft/client/main/Main.class" in names:
                obfuscated.append(jar)
        except (OSError, zipfile.BadZipFile):
            continue
    return named, obfuscated


def _find_version_jsons(target: TargetInfo) -> list[Path]:
    results: list[Path] = []
    gd = Path(target.game_dir) if target.game_dir else None
    if gd and gd.is_dir():
        preferred = gd / f"{gd.name}.json"
        if preferred.is_file():
            results.append(preferred)
        for p in sorted(gd.glob("*.json")):
            if p not in results and p.name in {"version.json", f"{gd.name}.json"}:
                results.append(p)
        for p in sorted(gd.glob("*.json")):
            if p not in results and p.stat().st_size > 1000:
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if "mainClass" in data or "inheritsFrom" in data:
                        results.append(p)
                        break
                except (OSError, json.JSONDecodeError):
                    continue
    return results


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_version_json_and_intermediary(
    target: TargetInfo, obf_jars: list[Path]
) -> tuple[dict, Path | None, Path | None]:
    """Return (version_json, intermediary_jar, game_libraries_root)."""
    candidates_meta: list[dict] = []
    for vjson in _find_version_jsons(target):
        try:
            data = _read_json(vjson)
        except (OSError, json.JSONDecodeError):
            continue
        candidates_meta.append(data)
        # Follow inheritsFrom chain for client_mappings / libraries.
        current = data
        mc_root = vjson.parent.parent.parent if vjson.parent.parent.name.lower() == "versions" else None
        while current.get("inheritsFrom") and mc_root:
            parent_json = mc_root / "versions" / current["inheritsFrom"] / f"{current['inheritsFrom']}.json"
            if not parent_json.is_file():
                break
            try:
                current = _read_json(parent_json)
            except (OSError, json.JSONDecodeError):
                break
            candidates_meta.append(current)

    # Locate .minecraft root from game_dir or version json or libraries on classpath.
    roots: list[Path] = []
    gd = Path(target.game_dir) if target.game_dir else None
    if gd:
        roots.extend([gd, gd.parent, gd.parent.parent])
    for i, arg in enumerate(target.command_line):
        if arg.lower() in {"-cp", "-classpath"} and i + 1 < len(target.command_line):
            for part in target.command_line[i + 1].split(os.pathsep):
                idx = part.lower().find(f"{os.sep}libraries{os.sep}")
                if idx > 0:
                    roots.append(Path(part[:idx]))
    mc_root: Path | None = None
    for root in roots:
        try:
            if (root / "libraries").is_dir():
                mc_root = root.resolve()
                break
        except OSError:
            continue

    # Intermediary jar from classpath or libraries directory.
    inter_jars: list[Path] = []
    for part in _all_classpath_parts(target.command_line):
        p = Path(part)
        if p.is_file() and p.name.startswith("intermediary-") and p.name.endswith(".jar"):
            inter_jars.append(p)
    if mc_root:
        base = mc_root / "libraries" / "net" / "fabricmc" / "intermediary"
        if base.is_dir():
            inter_jars.extend(base.glob("*/*.jar"))

    versions_wanted: list[str] = []
    for meta in candidates_meta:
        for lib in meta.get("libraries", []):
            name = lib.get("name", "") if isinstance(lib, dict) else ""
            if name.startswith("net.fabricmc:intermediary:"):
                versions_wanted.insert(0, name.rsplit(":", 1)[1])
        for key in ("id", "inheritsFrom"):
            if meta.get(key):
                versions_wanted.append(str(meta[key]))
    if target.version:
        versions_wanted.append(target.version)
    for jar in obf_jars:
        versions_wanted.append(jar.stem)

    chosen_inter: Path | None = None
    seen_paths = set()
    ordered: list[Path] = []
    for p in inter_jars:
        try:
            key = str(p.resolve())
        except OSError:
            continue
        if key not in seen_paths:
            seen_paths.add(key)
            ordered.append(p)
    for wanted in versions_wanted:
        for p in ordered:
            if f"-{wanted}.jar" in p.name or p.parent.name == wanted:
                chosen_inter = p
                break
        if chosen_inter:
            break
    if chosen_inter is None and ordered and len(ordered) == 1:
        chosen_inter = ordered[0]

    primary_meta = candidates_meta[0] if candidates_meta else {}
    return primary_meta, chosen_inter, mc_root


def _all_classpath_parts(cmdline: list[str]) -> list[str]:
    parts: list[str] = []
    for i, arg in enumerate(cmdline):
        if arg.lower() in {"-cp", "-classpath"} and i + 1 < len(cmdline):
            parts.extend(cmdline[i + 1].split(os.pathsep))
    return parts


def _mappings_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path(tempfile.gettempdir())
    path = root / "LitematicaRestorer" / "mappings"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_mojang_client_mappings(meta: dict, mc_root: Path | None) -> Path:
    current = meta
    for _ in range(6):
        dm = current.get("downloads", {}) if isinstance(current, dict) else {}
        cm = dm.get("client_mappings")
        if isinstance(cm, dict) and cm.get("url"):
            url = cm["url"]
            key = cm.get("sha1") or hashlib_sha256_text(url)
            dest = _mappings_cache_dir() / f"client-{key[:16]}.txt"
            if dest.is_file() and dest.stat().st_size > 10000:
                return dest
            _download_mapping(url, dest)
            return dest
        parent = current.get("inheritsFrom") if isinstance(current, dict) else None
        if not parent or not mc_root:
            break
        parent_path = mc_root / "versions" / parent / f"{parent}.json"
        if not parent_path.is_file():
            break
        try:
            current = _read_json(parent_path)
        except (OSError, json.JSONDecodeError):
            break
    raise AgentBridgeError("未找到该版本的官方 client_mappings 下载地址（仅混淆版本需要）")


def hashlib_sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _download_mapping(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(f".download-{os.getpid()}-{secrets.token_hex(3)}")
    try:
        curl = shutil.which("curl") or shutil.which("curl.exe")
        if curl:
            proc = subprocess.run(
                [curl, "-sSL", "--fail", "-A", "Mozilla/5.0", "--max-time", "60", "-o", str(tmp), url],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=75, creationflags=NO_WINDOW,
            )
            if proc.returncode != 0:
                raise AgentBridgeError(f"官方映射下载失败: {proc.stderr.strip() or proc.stdout.strip()}")
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
                shutil.copyfileobj(resp, out)
        head = tmp.read_text(encoding="utf-8", errors="ignore")[:20000]
        if " -> " not in head:
            raise AgentBridgeError("下载的映射文件格式无效")
        tmp.replace(dest)
    except AgentBridgeError:
        raise
    except Exception as exc:
        raise AgentBridgeError(
            f"首次解析该混淆版本需要联网获取官方映射文件，下载失败：{exc}。"
            "请检查网络后重试（成功后仅缓存在本机）"
        ) from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def resolve_runtime_profiles(target: TargetInfo) -> list[dict]:
    """Build candidate runtime profiles. Agent picks whichever is loaded in the JVM."""
    if is_preloaded(target):
        return [dict(NAMED_PROFILE)]
    profiles: list[dict] = []
    jars = _candidate_client_jars(target)
    named_jars, obf_jars = _inspect_jars(jars)
    # For named/unobfuscated runtimes (26.x+) the named profile suffices and needs no download.
    if not named_jars:
        meta, inter_jar, mc_root = _resolve_version_json_and_intermediary(target, obf_jars)
        if obf_jars and inter_jar is not None:
            pg_path = get_mojang_client_mappings(meta, mc_root)
            profiles.append(build_intermediary_profile(pg_path, inter_jar))
    profiles.append(dict(NAMED_PROFILE))
    return profiles


# ---------------------------------------------------------------------------
# Attach launcher selection (same Java major + jdk.attach module)
# ---------------------------------------------------------------------------

_JAVA_INFO_CACHE: dict[str, tuple[int, bool]] = {}
_JAVA_INFO_LOCK = threading.Lock()


def _clean_java_exe(value: str | Path) -> Path | None:
    text = str(value or "").strip().strip('"').strip("'")
    if not text:
        return None
    p = Path(text)
    if p.is_dir():
        return p / "bin" / ("java.exe" if os.name=="nt" else "java")
    if text.lower().endswith(r"\javaw.exe"):
        return Path(text[:-9] + "java.exe")
    if p.name.lower() == "javaw.exe":
        return p.parent / "java.exe"
    return p


def probe_java(java_exe: Path) -> tuple[int, bool]:
    key = str(java_exe)
    with _JAVA_INFO_LOCK:
        if key in _JAVA_INFO_CACHE:
            return _JAVA_INFO_CACHE[key]
    result = (0, False)
    try:
        ver = subprocess.run(
            [key, "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=8, creationflags=NO_WINDOW,
        )
        m = re.search(r'version "(\d+)(?:\.(\d+))?', (ver.stderr or "") + (ver.stdout or ""))
        if m:
            major = int(m.group(1))
            if major == 1 and m.group(2):
                major = int(m.group(2))
            attach = False
            if major >= 9:
                mods = subprocess.run(
                    [key, "--list-modules"], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=8, creationflags=NO_WINDOW,
                )
                attach = any(line.startswith("jdk.attach@") or line.strip() == "jdk.attach"
                             for line in (mods.stdout or "").splitlines())
            result = (major, attach)
    except (OSError, subprocess.SubprocessError):
        result = (0, False)
    with _JAVA_INFO_LOCK:
        _JAVA_INFO_CACHE[key] = result
    return result


def _candidate_java_exes(target: TargetInfo) -> list[Path]:
    name="java.exe" if os.name=="nt" else "java"
    out: list[Path] = []
    from .runtime import bundled
    built_in=bundled()
    if built_in:out.append(built_in)
    target_java = _clean_java_exe(target.executable)
    if target_java:
        out.append(target_java)
    home = os.environ.get("JAVA_HOME", "").strip().strip('"').strip("'")
    if home:
        hp = Path(home)
        out.append(hp / name if hp.name.lower() == "bin" else hp / "bin" / name)
    javac_which = shutil.which("javac")
    if javac_which:
        out.append(Path(javac_which).parent / name)
    java_which = shutil.which("java")
    if java_which:
        out.append(Path(java_which))
    patterns = [
        r"C:\Program Files\Java\*\bin\java.exe",
        r"C:\Program Files\Eclipse Adoptium\*\bin\java.exe",
        r"C:\Program Files\Microsoft\jdk*\bin\java.exe",
        r"D:\*jdk*\bin\java.exe",
        r"E:\java*\bin\java.exe",
        r"E:\java*\*\bin\java.exe",
        r"D:\minecraft\.minecraft\runtime\*\bin\java.exe",
        r"C:\Users\LENOVO\.minecraft\runtime\*\bin\java.exe",
        r"E:\lunarmc\runtime\*\bin\java.exe",
        r"E:\*\runtime\*\bin\java.exe",
    ]
    import glob
    for pattern in patterns:
        out.extend(Path(p) for p in glob.glob(pattern))
    return out


def find_attach_launcher(target: TargetInfo, override: str = "") -> Path:
    target_java = _clean_java_exe(target.executable)
    target_major = probe_java(target_java)[0] if target_java and target_java.is_file() else 0

    if override and override.strip():
        exe = _clean_java_exe(override)
        if exe is None or not exe.is_file():
            raise AgentBridgeError(f"指定的 Java 路径不存在: {override}")
        major, attach = probe_java(exe)
        if not attach:
            raise AgentBridgeError(f"指定的 Java 不包含 jdk.attach 模块（需要 匹配游戏版本的完整 JDK）：{exe}")
        if target_major and major != target_major:
            raise AgentBridgeError(f"指定的 Java 是 {major}，但游戏进程是 Java {target_major}，主版本必须一致")
        return exe

    checked: set[str] = set()
    for exe in _candidate_java_exes(target):
        try:
            key = str(exe.resolve())
        except OSError:
            key = str(exe)
        if key in checked or not exe.is_file():
            continue
        checked.add(key)
        major, attach = probe_java(exe)
        if attach and target_major and major == target_major:
            return exe
    label = f"Java {target_major}" if target_major else "相同 Java 主版本"
    raise AgentBridgeError(
        f"未找到支持 {label} 且包含 jdk.attach 模块的 java.exe。"
        "请安装对应版本的 JDK（如 JDK 17、21 或 25），或在高级选项中填写 JDK 目录"
    )


# ---------------------------------------------------------------------------
# Bundled agent jar, Attach invocation and loopback client
# ---------------------------------------------------------------------------

def get_agent_jar_path() -> Path:
    import sys
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "restorer" / "data" / "restorer-agent.jar")
    candidates.append(Path(__file__).resolve().parent / "data" / "restorer-agent.jar")
    for p in candidates:
        if p.is_file():
            return p
    raise AgentBridgeError("发布包内缺少 Agent 文件（restorer-agent.jar），请使用完整新版发布包")


def is_preloaded(target: TargetInfo) -> bool:
    return any(a.startswith("-javaagent:") and a.endswith("restorer-agent.jar=studio")
               for a in target.command_line)


def attach_agent(
    target: TargetInfo,
    profiles: list[dict],
    java_override: str = "",
) -> tuple["AgentBridgeClient", dict]:
    if is_preloaded(target):
        path = Path.home() / ".lr-studio" / "local-agent" / f"{target.pid}.txt"
        for _ in range(40):
            if path.is_file():
                break
            time.sleep(0.1)
        try:
            port_text, token = path.read_text(encoding="utf8").splitlines()
            client = AgentBridgeClient(int(port_text), token)
        except (OSError, ValueError) as exc:
            raise AgentBridgeError("预加载 Agent 尚未就绪，请确认启动参数、游戏版本和系统用户") from exc
        try:
            client.connect(timeout=5)
            return client, client.ping()
        except Exception:
            client.close()
            raise
    launcher_java = find_attach_launcher(target, java_override)
    agent_jar = get_agent_jar_path()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    token = secrets.token_hex(20)

    fd, config_str = tempfile.mkstemp(prefix="lr-agent-cfg-", suffix=".properties")
    error_path = config_str + ".error.txt"
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"port={port}\n")
            f.write(f"token={token}\n")
            f.write(f"error_file={error_path}\n")
            f.write(f"profile.count={len(profiles)}\n")
            for i, p in enumerate(profiles):
                for key in (
                    "label", "mc", "getInstance", "getConnection", "conn", "sendCommand", "execute",
                    "levelField", "getBlockState", "hasChunk", "blockPos",
                ):
                    f.write(f"p{i}.{key}={p.get(key, '')}\n")
        cmd = [
            str(launcher_java), "--add-modules", "jdk.attach",
            "-jar", str(agent_jar), str(target.pid), config_str,
        ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=90, creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            raise AgentBridgeError("附加到游戏 JVM 超时；游戏是否正在卡死，或被安全软件拦截？") from exc
        if proc.returncode != 0:
            detail = _short_attach_error(proc.stderr or proc.stdout)
            inner = ""
            if os.path.isfile(error_path):
                try:
                    inner = Path(error_path).read_text(encoding="utf-8", errors="replace").strip()
                except OSError:
                    inner = ""
            combined = f"{inner}（{detail}）" if inner else detail
            if "AttachNotSupportedException" in combined or "AgentLoadException" in combined:
                raise AgentBridgeError(
                    "目标 JVM 未接受动态连接。可在游戏启动器添加本工具的 -javaagent 参数后重启游戏，再选择该进程。"
                    + " 详细信息：" + combined
                )
            raise AgentBridgeError(f"Java Agent 附加失败：{combined}。请检查游戏与本程序是否由同一用户运行。")
    finally:
        for p in (config_str, error_path):
            try:
                os.unlink(p)
            except OSError:
                pass

    client = AgentBridgeClient(port, token)
    client.connect()
    try:
        info = client.ping()
    except Exception:
        client.close()
        raise
    return client, info


def _short_attach_error(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    summary = [ln for ln in lines if "ATTACH_FAILED" in ln or "Exception" in ln or "Error" in ln]
    chosen = summary[:3] if summary else lines[:3]
    joined = " | ".join(chosen)
    return joined[:600] if joined else "未知附加错误"


class AgentBridgeClient:
    def __init__(self, port: int, token: str):
        self.port = int(port)
        self.token = token
        self._sock: socket.socket | None = None
        self._buffer = bytearray()
        self._ids = itertools.count(1)
        self._lock = threading.RLock()

    def connect(self, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        last_exc: Exception | None = None
        while time.monotonic() < deadline:
            try:
                sock = socket.create_connection(("127.0.0.1", self.port), timeout=3.0)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self._sock = sock
                self._send(f"AUTH\t{self.token}\n")
                reply = self._read_reply(10.0)
                if reply != "OK\tAUTH":
                    raise AgentBridgeError("游戏内 Agent 拒绝了连接令牌")
                return
            except (OSError, AgentBridgeError) as exc:
                last_exc = exc
                self.close()
                time.sleep(0.2)
        raise AgentBridgeError(f"无法连接游戏内 Agent（端口 {self.port}）：{last_exc}")

    def ping(self) -> dict:
        with self._lock:
            self._require_socket()
            self._send("PING\n")
            reply = self._read_reply(20.0)
        parts = reply.split("\t")
        if len(parts) >= 4 and parts[0] == "PONG":
            return {
                "in_world": parts[1] == "1",
                "mc_class": parts[2],
                "profile": parts[3],
            }
        raise AgentBridgeError(reply.split("\t", 2)[-1] if reply else "连接测试返回为空")

    def enable_capture(self):
        with self._lock:
            self._send("CAPTURE\n")
            reply = self._read_reply(20.0)
        if reply != "OK\tCAPTURE":
            raise AgentBridgeError(reply.split("\t", 2)[-1] or "无法启动采集端")

    def execute(self, command: str) -> str:
        if "\n" in command or "\r" in command:
            raise AgentBridgeError("指令不能包含换行")
        cmd_id = f"{next(self._ids):x}{secrets.token_hex(3)}"
        with self._lock:
            self._require_socket()
            self._send(f"EXEC\t{cmd_id}\t{command}\n")
            reply = self._read_reply(35.0)
        parts = reply.split("\t", 2)
        if len(parts) >= 2 and parts[0] == "OK" and parts[1] == cmd_id:
            return parts[2] if len(parts) == 3 and parts[2] else "已调用游戏内指令接口"
        if len(parts) >= 2 and parts[0] == "ERR":
            raise AgentBridgeError(parts[2] if len(parts) >= 3 else "指令执行失败")
        raise AgentBridgeError(f"Agent 返回异常响应: {reply[:200]}")

    def query_blocks(self, points: list[tuple[int, int, int]], batch_size: int = 800) -> list[str | None]:
        """Read current block-state strings in the client world on the game thread.

        Returns one entry per requested point: raw BlockState.toString() text, or
        None when the position is unknown (e.g. chunk not loaded or read failed).
        """
        results: list[str | None] = []
        limit = max(1, min(1000, int(batch_size)))
        for start in range(0, len(points), limit):
            chunk = points[start:start + limit]
            bid = f"{next(self._ids):x}{secrets.token_hex(3)}"
            payload_lines = [f"QUERY\t{bid}\t{len(chunk)}"]
            payload_lines.extend(f"{int(x)} {int(y)} {int(z)}" for x, y, z in chunk)
            with self._lock:
                self._require_socket()
                self._send("\n".join(payload_lines) + "\n")
                header = self._read_reply(60.0)
                hparts = header.split("\t", 3)
                if hparts[0] == "ERR":
                    raise AgentBridgeError(hparts[2] if len(hparts) >= 3 else "世界方块检测失败")
                if len(hparts) != 3 or hparts[0] != "QOK" or hparts[1] != bid:
                    raise AgentBridgeError(f"世界检测返回异常: {header[:200]}")
                count = int(hparts[2])
                if count != len(chunk):
                    raise AgentBridgeError("世界检测返回数量不匹配")
                deadline = time.monotonic() + 45.0
                for expected in chunk:
                    line = self._read_reply(max(1.0, deadline - time.monotonic()))
                    coords = line.split(" ", 3)
                    if len(coords) != 4:
                        raise AgentBridgeError(f"世界检测结果行格式异常: {line[:120]}")
                    if (int(coords[0]), int(coords[1]), int(coords[2])) != tuple(expected):
                        raise AgentBridgeError("世界检测结果坐标顺序不一致")
                    token = coords[3]
                    if token == "?":
                        results.append(None)
                    else:
                        try:
                            raw = base64.b64decode(token.encode("ascii")).decode("utf-8", errors="replace")
                        except ValueError as exc:
                            raise AgentBridgeError("世界检测返回编码无效") from exc
                        results.append(raw)
        return results

    def close(self) -> None:
        with self._lock:
            sock, self._sock = self._sock, None
            self._buffer.clear()
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass

    def _require_socket(self) -> socket.socket:
        if self._sock is None:
            raise AgentBridgeError("游戏内 Agent 尚未连接")
        return self._sock

    def _send(self, text: str) -> None:
        sock = self._require_socket()
        try:
            sock.sendall(text.encode("utf-8"))
        except OSError as exc:
            raise AgentBridgeError("向游戏内 Agent 发送请求失败（连接已断开）") from exc

    def _read_reply(self, timeout: float) -> str:
        sock = self._require_socket()
        sock.settimeout(timeout)
        deadline = time.monotonic() + timeout
        while True:
            nl = self._buffer.find(b"\n")
            if nl >= 0:
                raw = bytes(self._buffer[:nl])
                del self._buffer[:nl + 1]
                return raw.rstrip(b"\r").decode("utf-8", errors="replace")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AgentBridgeError("等待游戏内 Agent 响应超时")
            try:
                chunk = sock.recv(4096)
            except socket.timeout as exc:
                raise AgentBridgeError("等待游戏内 Agent 响应超时") from exc
            except OSError as exc:
                raise AgentBridgeError("与游戏内 Agent 的连接已中断") from exc
            if not chunk:
                raise AgentBridgeError("与游戏内 Agent 的连接已关闭")
            self._buffer.extend(chunk)
            if len(self._buffer) > 65536:
                raise AgentBridgeError("Agent 响应超过长度限制")
