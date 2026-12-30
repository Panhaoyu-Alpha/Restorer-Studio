"""Prepare pinned Termux JDK modules and build the two native entrypoints."""
import hashlib,json,os,shutil,subprocess,re,zipfile
from pathlib import Path
A=Path(__file__).resolve().parent
V=A/'termux'
R=Path(os.environ.get('RESTORER_RUNTIME',A/'cache/runtime')).resolve()
N=Path(os.environ.get('ANDROID_NDK_HOME',R/'android-ndk-r27d'))/'toolchains/llvm/prebuilt/linux-x86_64/bin'
arches={'arm64-v8a':('aarch64','aarch64-linux-android'),'armeabi-v7a':('arm','armv7a-linux-androideabi'),'x86_64':('x86_64','x86_64-linux-android'),'x86':('i686','i686-linux-android')}
def run(*args):
    subprocess.run(list(map(str,args)),check=True)
def prepare():
    R.mkdir(parents=True,exist_ok=True)
    deps=json.loads((A/'runtime.json').read_text())
    for name,(url,sha) in deps.items():
        f=R/name
        if not f.is_file():run('curl','-fsSL','--retry','3',url,'-o',f)
        if hashlib.sha256(f.read_bytes()).hexdigest()!=sha:raise ValueError(name)
        if name.endswith('.deb'):
            arch=name.split('.')[0].split('-')[0]
            if not (R/('runtime-'+arch)/'release').exists():run('dpkg-deb','-x',f,R/arch)
    for arch,triple in arches.values():
        root=R/('runtime-'+arch)
        if (root/'release').exists():continue
        tool=Path(os.environ['JAVA21_HOME' if arch=='i686' else 'JAVA25_HOME'])/'bin/jlink'
        jmods=next((R/arch/'data/data/com.termux/files/usr/lib/jvm').glob('*/jmods'))
        run(tool,'-J-Xmx768m','--module-path',jmods,'--add-modules','java.se,jdk.crypto.ec,jdk.unsupported,jdk.zipfs,jdk.management,jdk.naming.dns,jdk.charsets,jdk.attach,jdk.net,jdk.security.auth,jdk.crypto.cryptoki,jdk.jfr','--no-header-files','--no-man-pages','--compress=zip-5','--output',root)
def build(B):
    prepare()
    assets=B/'assets/jre'
    assets.mkdir(parents=True,exist_ok=True)
    for n in ('GPL-2','LGPL-2.1','COPYING','LICENSE.md'):shutil.copy(V/n,assets/n)
    shutil.copy(A/'runtime.json',assets)
    for abi,(arch,triple) in arches.items():
        lib=B/'lib'/abi
        lib.mkdir(parents=True,exist_ok=True)
        cc=[N/(triple+'26-clang'),'-O2','-Wl,-z,max-page-size=16384','-Wl,-z,relro,-z,now']
        run(*cc,'-fPIE','-pie',A/'native/java.c','-ldl','-o',lib/'librestorerexec.so')
        run(*cc,'-fPIC','-shared',V/'terminal-emulator/src/main/jni/termux.c','-o',lib/'libtermux.so')
        root=R/('runtime-'+arch)
        usr=R/arch/'data/data/com.termux/files/usr'
        files={}
        for f in root.rglob('*'):
            key=f.relative_to(root).as_posix()
            if not f.is_file() or key.startswith('bin/') or f.name in ('jexec','jspawnhelper','libawt_xawt.so','libfontmanager.so','libjawt.so','libjsound.so','libsplashscreen.so'):continue
            files[key]=f
        for name in ('libandroid-spawn.so','libandroid-shmem.so','libc++_shared.so','libiconv.so','libjpeg.so.8','liblcms2.so','libz.so.1'):
            files['lib/'+name]=usr/'lib'/name
        for f in (usr/'share/doc').glob('*/copyright'):
            if f.is_file():files['legal/termux/'+f.parent.name]=f
        # HotSpot computes java.home from realpath(lib/server/libjvm.so).
        libs=[f for k,f in files.items() if '.so' in f.name]
        deps=set(re.findall(r'NEEDED.*?\[(.*?)\]',subprocess.check_output(['readelf','-d',*libs],text=True)))
        missing=deps-{f.name for f in libs}-{'libc.so','libm.so','libdl.so','liblog.so','libz.so'}
        if missing:raise ValueError((abi,missing))
        with zipfile.ZipFile(assets/(abi+'.zip'),'w',8,compresslevel=3) as z:
            for name,f in sorted(files.items()):z.write(f,name)
        print('Bundled',abi,(root/'release').read_text().splitlines()[0],flush=True)
