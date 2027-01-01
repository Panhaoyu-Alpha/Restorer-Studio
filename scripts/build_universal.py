"""Build the Linux and Windows dual-architecture editions. Run with Python 3.12 on Linux."""
import argparse,hashlib,json,os,platform,shutil,subprocess,sys,tarfile,zipfile,tempfile,py_compile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
if __package__:
    from .release_version import version
else:
    from release_version import version

VERSION=version(ROOT)
PINS=json.loads(Path(__file__).with_name('universal.json').read_text())
MODULES='java.se,jdk.attach,jdk.crypto.ec,jdk.crypto.cryptoki,jdk.unsupported,jdk.zipfs,jdk.management,jdk.naming.dns,jdk.charsets,jdk.net,jdk.security.auth,jdk.jfr,jdk.localedata,jdk.httpserver,jdk.security.jgss,jdk.management.agent'

def run(*cmd,**kw):
    subprocess.run(list(map(str,cmd)),check=True,**kw)

def get(name):
    url,digest=PINS[name]
    f=opts.cache/name
    if not f.exists():
        f.parent.mkdir(parents=True,exist_ok=True)
        run('curl','-fsSL','--retry','2',url,'-o',str(f)+'.tmp')
        Path(str(f)+'.tmp').replace(f)
    with f.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
            raise ValueError('Unexpected archive '+name)
    return f

def runtime(tag, dest):
    if dest.exists():return
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        extra=[]
        if tag!='linux-x64':
            archive=get(tag+('.jdk' if tag=='windows-aarch64' else '.mods'))
            if tag.startswith('windows'):
                with zipfile.ZipFile(archive) as z:
                    for n in z.namelist():
                        if n.endswith('.jmod'):z.extract(n,tmp)
            else:
                with tarfile.open(archive) as t:t.extractall(tmp,filter='data')
            mods=next(Path(tmp).rglob('java.base.jmod')).parent
            extra=['--module-path',mods]
        run(opts.jdk/'bin/jlink','-J-Xmx640m','-J-XX:ActiveProcessorCount=3',*extra,'--add-modules',MODULES,
            '--strip-java-debug-attributes','--no-header-files','--no-man-pages','--compress=zip-5','--output',dest)
    print('Linked',tag,flush=True)

def python_runtime(win,arch,root):
    if win:
        lib=root/'runtime'
        if not lib.exists():
            with zipfile.ZipFile(get(arch+'.zip')) as z:z.extractall(lib)
        key='win_'+arch
    else:
        if not (root/'python').exists():
            with tarfile.open(get(arch+'.tar.gz')) as t:t.extractall(root,filter='data')
        lib=root/'python/lib/python3.12/site-packages'
        key='linux_'+arch
    for n in PINS:
        if n.startswith(key+'/'):
            with zipfile.ZipFile(get(n)) as z:z.extractall(lib)

def app(root):
    rt=root/'runtime'
    for f in [ROOT/'app.py',*(ROOT/'restorer').glob('*.py')]:
        dest=rt/f.relative_to(ROOT).with_suffix('.pyc')
        dest.parent.mkdir(parents=True,exist_ok=True)
        py_compile.compile(str(f),str(dest),f.name,doraise=True,
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    jar=ROOT/'restorer/data/restorer-agent.jar'
    (rt/'restorer/data').mkdir(exist_ok=True)
    shutil.copy2(jar,rt/'restorer/data'/jar.name)
    shutil.copytree(ROOT/'static',rt/'static',dirs_exist_ok=True)
    extras=rt/'android/assets'
    extras.mkdir(exist_ok=True,parents=True)
    for name in ('mobile.css','navigation.js'):
        shutil.copy2(ROOT/'android/assets'/name,extras/name)

def launcher(win,root):
    if win:
        run(opts.zig,'cc','-target','x86-windows-gnu','-Os','-s','-municode',
            ROOT/'scripts/windows_launcher.c','-o',root/'Restorer.exe')
        (root/'start.cmd').write_bytes(('''@echo off
setlocal
cd /d "%~dp0"
set "arch=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "arch=%PROCESSOR_ARCHITEW6432%"
if /i "%arch%"=="AMD64" set "arch=x64"
if /i "%arch%"=="ARM64" set "arch=arm64"
cd /d "%arch%\\runtime" || exit /b 1
python.exe -B -X utf8 app.pyc %*
if errorlevel 1 pause
''').replace('\n','\r\n').encode())
    else:
        script=root/'Restorer'
        script.write_text('''#!/bin/sh
set -eu
cd -P -- "$(dirname -- "$0")"
case "$(uname -m)" in
  x86_64|amd64) arch=x64 ;;
  aarch64|arm64) arch=arm64 ;;
  *) echo "Requires x86_64 or ARM64 Linux." >&2; exit 1 ;;
esac
cd "$arch"
exec ./python/bin/python3.12 -E -s -B -X utf8 ./runtime/app.pyc "$@"
''')
        script.chmod(0o755)

def build():
    if sys.version_info[:2]!=(3,12):raise ValueError('Build with CPython 3.12')
    if not opts.jdk:
        opts.jdk=opts.cache/'host-jdk'
        if not opts.jdk.exists():
            opts.jdk.mkdir(parents=True)
            run('tar','-xzf',get('linux-x64.jdk'),'-C',opts.jdk,'--strip-components=1')
    for os_name in ('windows','linux'):
        root=opts.dest/os_name
        win=os_name=='windows'
        root.mkdir(exist_ok=True,parents=True)
        if not opts.update:launcher(win,root)
        for cpu in ('x64','arm64'):
            tag=os_name+'-'+('aarch64' if cpu=='arm64' else cpu)
            path=root/cpu
            arch=('arm64' if win else 'aarch64') if cpu=='arm64' else ('amd64' if win else 'x86_64')
            if not opts.update:
                runtime(tag,path/'java25')
                python_runtime(win,arch,path)
            app(path)
        for f in ('README.md','功能介绍.md','FIELDBOOK.md','GUIDE.md','COMPONENTS.md','PLAYER.md','UNIVERSAL.md'):
            if (ROOT/f).exists():shutil.copy2(ROOT/f,root/f)
        shutil.copy2(ROOT/'scripts/universal.json',root)
        if opts.pack:
            if win:(opts.dest/f'Restorer-{VERSION}-Windows-Universal.zip').unlink(missing_ok=True)
            if win:run('zip','-q','-r',opts.dest/f'Restorer-{VERSION}-Windows-Universal.zip','windows',cwd=opts.dest)
            else:run('tar','-C',opts.dest,'-czf',opts.dest/f'Restorer-{VERSION}-Linux-Universal.tar.gz','linux')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('dest',type=lambda v:Path(v).resolve())
    p.add_argument('--cache',type=Path,default=ROOT.parent/'dependencies')
    p.add_argument('--jdk',type=Path)
    p.add_argument('--zig',default='zig')
    p.add_argument('--pack',action='store_true')
    p.add_argument('--update',action='store_true',help='Only refresh app files in existing dual-architecture trees')
    opts=p.parse_args()
    build()
