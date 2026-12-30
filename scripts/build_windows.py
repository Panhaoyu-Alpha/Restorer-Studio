"""Stage a Windows x64 portable release, with CPython runtime and bytecode."""
import argparse
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]

def compile_file(src, dest):
    dest.parent.mkdir(exist_ok=True,parents=True)
    py_compile.compile(str(src),cfile=str(dest.with_suffix(".pyc")),dfile=dest.name,
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,doraise=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("embed",type=Path,help="CPython 3.12 x64 embeddable ZIP")
    parser.add_argument("wheel",type=Path,help="psutil Windows AMD64 abi3 wheel")
    parser.add_argument("destination",type=Path)
    parser.add_argument("--zig",default="zig")
    parser.add_argument("--crypto-wheels",required=True,type=Path,help="Folder with Windows cryptography, cffi, pycparser wheels")
    args=parser.parse_args()
    if sys.version_info[:2]!=(3,12):
        raise RuntimeError("Build using CPython 3.12")
    root=args.destination.resolve()
    rt=root/"runtime"
    rt.mkdir(parents=True,exist_ok=False)
    with ZipFile(args.embed) as z:
        if "python312._pth" not in z.namelist(): raise ValueError("Use Python 3.12 embed")
        z.extractall(rt)
    with ZipFile(args.wheel) as z:
        if "psutil/_psutil_windows.pyd" not in z.namelist(): raise ValueError("Use a Windows x64 psutil wheel")
        z.extractall(rt)
    for prefix in ("cryptography","cffi","pycparser"):
        matches=list(args.crypto_wheels.glob(prefix+"-*.whl"))
        if len(matches)!=1:raise ValueError("Expected one wheel for "+prefix)
        with ZipFile(matches[0]) as z:z.extractall(rt)
    for src in (rt/"psutil").glob("*.py"):
        compile_file(src,src)
        src.unlink()
    for src in [ROOT/"app.py", *sorted((ROOT/"restorer").glob("*.py"))]:
        compile_file(src,rt/src.relative_to(ROOT))
    shutil.copytree(ROOT/"static",rt/"static")
    jar=ROOT/"restorer/data/restorer-agent.jar"
    (rt/"restorer/data").mkdir(exist_ok=True)
    shutil.copy2(jar,rt/"restorer/data"/jar.name)
    shutil.copy2(ROOT/"README.md",root)
    subprocess.run([args.zig,"cc","-target","x86_64-windows-gnu","-Os","-s","-municode",
                    str(ROOT/"scripts/windows_launcher.c"),"-o",str(root/"Restorer.exe")],check=True)
    (root/"start.cmd").write_bytes(b'@echo off\r\ncd /d "%~dp0runtime"\r\npython.exe -B -X utf8 app.pyc %*\r\nif errorlevel 1 pause\r\n')

if __name__=="__main__":
    main()
