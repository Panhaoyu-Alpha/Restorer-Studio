"""Check a just-built Android Activity with the signed APK's resources, without JNI."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import hashlib
import json
import os
import subprocess
import sys


tests = Path(__file__).resolve().parent
cache = Path(os.environ.get("ANDROID_CACHE", tests.parent / "cache")).resolve()
runtime = Path(os.environ.get("RESTORER_RUNTIME", tests.parent / "cache/runtime")).resolve()
launch = cache / "launch"


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def prepare(item):
    relative, (url, expected) = item
    target = launch / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    source = target
    if not target.exists():
        source = target.with_suffix(".part")
        run("curl", "-fsSL", "--retry", 3, url, "-o", source)
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Dependency checksum mismatch for {relative}")
    if target != source:
        source.replace(target)
    return target


def check(apk, tmp):
    config = tmp / "com/android/tools/test_config.properties"
    config.parent.mkdir(parents=True)
    config.write_text(
        "android_custom_package=io.litematica.restorer.studio.mobile\n"
        f"android_merged_manifest={tests.parent / 'AndroidManifest.xml'}\n"
        f"android_resource_apk={apk}\n", encoding="utf-8")
    dependencies = json.loads((tests / "dependencies.json").read_text())
    libraries = [cache / "build/ui.jar", cache / "cp.jar", cache / "annotations.jar", runtime / "ax.jar"]
    libraries.extend(cache / f"shizuku-{name}.jar" for name in ("api", "provider", "shared", "aidl"))
    for library in [*libraries, apk]:
        if not library.is_file():
            raise FileNotFoundError(f"Build the APK first. Missing {library}")
    with ThreadPoolExecutor(5) as pool:
        for path in pool.map(prepare, dependencies.items()):
            if path.parent == launch / "sdk":
                continue
            if path.suffix == ".aar":
                with ZipFile(path) as archive:
                    path = tmp / (path.stem + ".jar")
                    path.write_bytes(archive.read("classes.jar"))
            libraries.append(path)
    jdk = Path(os.environ.get("JAVA21_HOME") or os.environ["JAVA_HOME"]) / "bin"
    deps = os.pathsep.join(map(str, libraries))
    sdk = launch / "sdk"
    api = next(sdk.glob("android-all-instrumented-15-*.jar"))
    run(jdk / "javac", "-d", tmp, "-classpath", f"{deps}:{cache}/android-35/android.jar",
        tests / "LaunchTest.java")
    run(jdk / "java", "-Xmx980m", "--add-opens", "java.base/java.lang=ALL-UNNAMED",
        f"-Djava.io.tmpdir={tmp}", "-Drobolectric.offline=true",
        f"-Drobolectric.dependency.dir={sdk}", "-cp", f"{tmp}:{deps}:{api}",
        "org.junit.runner.JUnitCore", "io.litematica.restorer.LaunchTest")


if __name__ == "__main__":
    with TemporaryDirectory() as workspace:
        check(Path(sys.argv[1]).resolve(), Path(workspace))
