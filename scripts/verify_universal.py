"""Validate unpacked Windows/Linux bundles on any build host."""
from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
import argparse,struct,os
ROOT=Path(__file__).resolve().parents[1]

def architecture(path, win, arm):
    with path.open("rb") as f:
        if win:
            f.seek(60)
            f.seek(int.from_bytes(f.read(4),"little"))
            if f.read(4)!=b"PE\0\0":raise ValueError(path)
            value=int.from_bytes(f.read(2),"little")
            expected=(0xaa64 if arm else 0x8664)
        else:
            if f.read(5)!=b"\x7fELF\x02":raise ValueError(path)
            f.seek(18)
            value=int.from_bytes(f.read(2),"little")
            expected=183 if arm else 62
        if value!=expected:raise ValueError(f"Wrong architecture {path} {value}")

def verify(folder):
    assert (folder/'FIELDBOOK.md').read_bytes() == (ROOT/'FIELDBOOK.md').read_bytes()
    win=(folder/'Restorer.exe').is_file()
    if win:
        assert (folder/'start.cmd').is_file()
        assert (folder/'Restorer.exe').stat().st_size>8192
    else:assert os.access(folder/'Restorer',os.X_OK)
    for arch in ('arm64','x64'):
        base=folder/arch
        rt=base/'runtime'
        j=base/'java25'
        assert 'jdk.attach' in (j/'release').read_text() and 'JAVA_VERSION="25.' in (j/'release').read_text()
        assert (j/'lib/modules').stat().st_size>10000000
        assert (j/'lib/security/cacerts').is_file()
        for fn in (ROOT/'static').glob('*'):
            if fn.is_file():assert (rt/'static'/fn.name).read_bytes()==fn.read_bytes(),fn
        for name in ('mobile.css', 'navigation.js'):
            extra=Path('android/assets')/name
            assert (rt/extra).read_bytes()==(ROOT/extra).read_bytes(),extra
        for fn in [ROOT/'app.py',*(ROOT/'restorer').glob('*.py')]:
            path=rt/fn.relative_to(ROOT).with_suffix('.pyc')
            assert path.stat().st_size>50,path
        with ZipFile(rt/'restorer/data/restorer-agent.jar') as z:
            assert z.testzip() is None
            for file in ['studio/Capture.class','studio/early/Capture.class','io/litematica/agent/AttachLauncher.class']:
                assert z.read(file)[:4]==bytes.fromhex('cafebabe')
        if win:
            assert (rt/'python312._pth').is_file()
            with ZipFile(rt/'python312.zip') as z:assert z.testzip() is None
            native=[rt/n for n in ('python.exe','python312.dll','psutil/_psutil_windows.pyd','cryptography/hazmat/bindings/_rust.pyd')]
            native.extend(j/n for n in ('bin/java.exe','bin/server/jvm.dll','bin/attach.dll'))
            native.extend(rt.glob('_cffi*.pyd'))
        else:
            lib=base/'python/lib/python3.12/site-packages'
            native=[base/'python/bin/python3.12',j/'bin/java',j/'lib/server/libjvm.so',j/'lib/libattach.so']
            for pattern in ['psutil/_psutil_linux*.so','cryptography/hazmat/bindings/_rust*.so','_cffi*.so']:
                native.append(next(lib.glob(pattern)))
            for file in native[:2]:assert os.access(file,os.X_OK),file
        for file in native:architecture(file,win,arch=='arm64')
        print('Verified',base,'Java, Python, Agent, native extensions and UI')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folders',nargs='+',type=Path)
    for path in p.parse_args().folders:verify(path)
