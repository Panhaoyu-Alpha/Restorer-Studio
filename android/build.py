"""Universal APK from this tree. Build on Linux with JRE 21 and Python 3.11+."""
from pathlib import Path
import embedded
from verify_apk import verify
import xml.etree.ElementTree as ET
import os,sys,shutil,subprocess,zipfile,hashlib,json,re,concurrent.futures,secrets
A=Path(__file__).resolve().parent
P=A.parent
D=Path(os.environ.get("ANDROID_CACHE",A/"cache")).resolve()
B=D/"build"
VERSION=ET.parse(A/"AndroidManifest.xml").getroot().attrib["{http://schemas.android.com/apk/res/android}versionName"]
TOOLS=D/"android-15"
JAR=D/"android-35/android.jar"
ABI=("arm64-v8a","armeabi-v7a","x86","x86_64")
def run(*args):
    subprocess.run(list(map(str,args)),check=True)
SHIZUKU=("api","provider","shared","aidl")
SHIZUKU_JARS=[D/f"shizuku-{n}.jar" for n in SHIZUKU]
def deps():
    D.mkdir(exist_ok=True,parents=True)
    mv="https://repo.maven.apache.org/maven2/"
    c=mv+"com/chaquo/python/"
    urls={"ecj.jar":mv+"org/eclipse/jdt/ecj/3.41.0/ecj-3.41.0.jar",
        "tools.zip":"https://dl.google.com/android/repository/build-tools_r35_linux.zip",
        "api.zip":"https://dl.google.com/android/repository/platform-35_r02.zip",
        "cp.jar":c+"runtime/chaquopy_java/17.0.0/chaquopy_java-17.0.0.jar",
        "plugin.jar":c+"gradle/17.0.0/gradle-17.0.0.jar",
        "annotations.jar":mv+"org/jetbrains/annotations/24.1.0/annotations-24.1.0.jar",
        "license":"https://raw.githubusercontent.com/chaquo/chaquopy/17.0.0/LICENSE.txt"}
    for arch in (*ABI,"stdlib-pyc"):
        n=f"target-3.11.14-0-{arch}.zip"
        urls[n]=c+"target/3.11.14-0/"+n
    for project in ("chaquopy","libchaquopy_java","bootstrap"):
        for suffix in ([".imy"] if project=="bootstrap" else [f"-{a}.so" for a in ABI]):
            n=f"{project}-17.0.0-3.11{suffix}"
            urls[n]=c+f"runtime/{project}/17.0.0/"+n
    for module in SHIZUKU:
        urls[f"shizuku-{module}.aar"]=mv+f"dev/rikka/shizuku/{module}/13.1.5/{module}-13.1.5.aar"
    pins=A/'dependencies.json'
    hashes=json.loads(pins.read_text()) if pins.exists() else {}
    def download(n):
        f=D/n
        if not f.is_file():
            run("curl","-fLsS","--retry","3",urls[n],"-o",str(f)+".part")
            Path(str(f)+".part").replace(f)
        h=hashlib.sha256(f.read_bytes()).hexdigest()
        if hashes and hashes.get(n)!=h: raise ValueError(f"Incorrect dependency {n}")
        return n,h
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        actual=dict(pool.map(download,urls))
    if not hashes:pins.write_text(json.dumps(actual,indent=2))
    for module,jar in zip(SHIZUKU,SHIZUKU_JARS):
        with zipfile.ZipFile(D/f"shizuku-{module}.aar") as module_archive:
            jar.write_bytes(module_archive.read("classes.jar"))
    if not JAR.exists():run("unzip","-qo",D/"api.zip","-d",D)
    if not TOOLS.exists():run("unzip","-qo",D/"tools.zip","-d",D)
def put(f,raw):
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes(raw)
def zipdir(root,file):
    with zipfile.ZipFile(file,"w",8) as z:
        for f in sorted(root.rglob("*")):
            if f.is_file():z.write(f,str(f.relative_to(root)))
def ecj(*args):run("java","-jar",D/"ecj.jar","-proc:none","-warn:none","-encoding","UTF-8",*args)
def compile_agent():
    ecj("-17","-d",B/"core",*(P/"java-agent/src").rglob("*.java"))
    with zipfile.ZipFile(P/"restorer/data/restorer-agent.jar") as old, zipfile.ZipFile(B/"assets/studio/restorer-agent.jar","w",8) as z:
        for n in old.namelist():
            if n.startswith(("META-INF/","studio/")):z.writestr(n,old.read(n))
        for f in (B/"core").rglob("*.class"):z.write(f,str(f.relative_to(B/"core")))
        assert "studio/early/Capture.class" in z.namelist()
def compile_java():
    bridge=os.pathsep.join(map(str, SHIZUKU_JARS))
    ecj("-1.8","-bootclasspath",f"{JAR}:{TOOLS}/core-lambda-stubs.jar","-cp",f"{D}/cp.jar:{D}/annotations.jar:{embedded.R}/ax.jar:{bridge}","-d",B/"ui",*(A/"src").glob("*.java"),*(B/"gen").rglob("*.java"),*embedded.V.glob("terminal-*/src/main/java/**/*.java"))
    zipdir(B/"ui",B/"ui.jar")
    run(TOOLS/"d8","--min-api","26","--lib",JAR,"--output",B,B/"ui.jar",D/"cp.jar",D/"annotations.jar",embedded.R/"ax.jar",*SHIZUKU_JARS)
def python_assets():
    dst=B/"assets/chaquopy"
    dst.mkdir(parents=True)
    shutil.copy(D/"bootstrap-17.0.0-3.11.imy",dst/"bootstrap.imy")
    shutil.copy(D/"target-3.11.14-0-stdlib-pyc.zip",dst/"stdlib-common.imy")
    with zipfile.ZipFile(D/"plugin.jar") as z:put(dst/"cacert.pem",z.read("com/chaquo/python/cacert.pem"))
    with zipfile.ZipFile(dst/"app.imy","w",8) as z:
        z.write(A/"python/mobile.py","mobile.py")
        for f in sorted((P/"restorer").glob("*.py")):z.write(f,"restorer/"+f.name)
    modules="_bz2 _ctypes _datetime _lzma _random _sha512 _struct binascii math mmap zlib".split()
    for abi in ABI:
        boot=dst/"bootstrap-native"/abi
        lib=B/"lib"/abi
        with zipfile.ZipFile(D/f"target-3.11.14-0-{abi}.zip") as src,zipfile.ZipFile(dst/f"stdlib-{abi}.imy","w",8) as z:
            for n in src.namelist():
                if n.endswith("/"):continue
                name=Path(n).name
                if n.startswith("jniLibs/"):put(lib/name,src.read(n))
                elif n.startswith("lib-dynload/"):
                    if name.split(".")[0] in modules:put(boot/name,src.read(n))
                    else:z.writestr(name,src.read(n))
        put(boot/"java/chaquopy.so",(D/f"chaquopy-17.0.0-3.11-{abi}.so").read_bytes())
        put(lib/"libchaquopy_java.so",(D/f"libchaquopy_java-17.0.0-3.11-{abi}.so").read_bytes())
    for k in (*ABI,"common"):
        with zipfile.ZipFile(dst/f"requirements-{k}.imy","w"):pass
    assets={str(f.relative_to(dst)):hashlib.sha1(f.read_bytes()).hexdigest() for f in dst.rglob("*") if f.is_file()}
    (dst/"build.json").write_text(json.dumps(dict(python_version="3.11",assets=assets,extract_packages=[])))
    shutil.copy(A/"Shizuku-LICENSE.txt",B/"assets/Shizuku-LICENSE.txt")
    shutil.copy(D/"license",B/"assets/Chaquopy-LICENSE.txt")
    shutil.copy(Path(os.__file__).parent/"LICENSE.txt",B/"assets/Python-LICENSE.txt")
def static():
    dst=B/"assets/studio/static"
    shutil.copytree(P/"static",dst)
    shutil.copy2(P/"restorer/via_helper.py",dst/"via_helper.py")
    def extra(n):return (A/"assets"/n).read_text()
    p=dst/"index.html"
    page=p.read_text().replace('<body data-resume=', '<body class="android" data-resume=').replace('JAVA EDITION   /   DESKTOP','JAVA EDITION   /   ANDROID').replace('<section class="card" id="scan-section">',extra('panel.html')+'<section class="card" id="scan-section">').replace('<nav class="steps">','<nav class="steps"><a href="#phone">启动器</a>')
    page=page.replace('拖放投影或原版结构文件到这里','点击选择投影或原版结构文件').replace('维度目录<input','<button type="button" class="button secondary" id="choose-world">导入维度备份目录</button><input').replace('将轻量 Java Agent 附加到游戏 JVM','先在上方完成启动器配对并进入世界').replace('进程参数只读检测；开始还原或测试连接时会向游戏 JVM 附加轻量 Agent。','此处只显示已通过本机配对验证的游戏 JVM。')
    p.write_text(page)
    p=dst/"style.css";p.write_text(p.read_text()+"\n"+extra('mobile.css'))
    p=dst/"studio.js";p.write_text(p.read_text().replace('function download(blob, name) {','function download(blob, name) {\n  if(window.phoneDownload)return window.phoneDownload(blob,name);'))
    p=dst/"app.js"
    s=p.read_text()
    s=s.replace("  link.click();",'''  if(window.phoneDownload){
    URL.revokeObjectURL(url);
    return window.phoneDownload(blob,link.download);
  }
  link.click();''',1)
    p.write_text(s.replace("只读取进程参数和日志，开始还原或测试连接时附加 Agent。","只显示完成配对的游戏 JVM，系统活动记录不能用于还原。").replace("游戏目录：","配对入口：").replace("正在附加 Agent 并测试游戏内连接…","正在验证已配对的游戏连接…").replace("附加轻量 Agent","连接已配对 Agent"))
    p=dst/"capture.js"
    s=p.read_text().replace('离线模式仅需粘贴已关闭的维度备份路径，无需连接游戏。','只读采集。输入两个角点后点「开始采集」，最多 128 个区块、25 万格。')
    s=s.replace('建议使用已关闭的维度副本。选择同时包含 region 和 entities 的目录，即可读取已保存的物品和实体，无需运行游戏。','使用上方选定的世界或导入的维度副本。游戏中的新改动请先保存。')
    s=s.replace('安卓请先在「启动器」完成 FCL 或 ZL2 配对。','安卓单人世界可直接选存档，实时采集请先配对。')
    s=s.replace('未找到游戏，请进入世界后刷新','未配对游戏 JVM，请先配对').replace('$("scan-help").open = true;', '$("pairing").open = true;')
    p.write_text(s+"\n"+extra("mobile.js")+"\n"+extra("navigation.js"))
def build():
    store=Path(os.environ.get("RESTORER_KEY",D/"local.p12"))
    password=os.environ.get("RESTORER_PASSWORD")
    if os.environ.get("RESTORER_REQUIRE_EXISTING_KEY")=="1" and (not store.is_file() or not password):
        raise RuntimeError("Release requires an existing signing key and password")
    deps()
    if B.exists():shutil.rmtree(B)
    B.mkdir()
    # aapt2 snapshots the entire assets directory at link time.
    static()
    compile_agent()
    python_assets()
    base_apk = os.environ.get("RESTORER_FIX1_RUNTIME_APK")
    if base_apk:
        # Reuse the matching runtime only. Java, Python, DEX and UI are rebuilt.
        with open(base_apk, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() not in {
                "9c5774afce3a356dea810354c7c10fec3ffdf9bbf9d11e61f9f810c1c9ae6cfd",
                "10439c37c413402c6e2b77e4a35ab0950e11ae43893409eaa1597cf6403f3024",
            }:
                raise ValueError("Expected a supported Restorer Studio runtime APK")
        with zipfile.ZipFile(base_apk) as z:
            if json.loads(z.read("assets/jre/runtime.json")) != json.loads((A/"runtime.json").read_text()):
                raise ValueError("Runtime dependency list changed")
            for name in z.namelist():
                if name.startswith("assets/jre/") or re.fullmatch(r"lib/[^/]+/lib(restorerexec|termux)\.so", name):
                    z.extract(name, B)
        expected = json.loads((A/"runtime.json").read_text())["ax.jar"][1]
        if hashlib.sha256((embedded.R/"ax.jar").read_bytes()).hexdigest() != expected:
            raise ValueError("Incorrect ax.jar")
    else:
        embedded.build(B)
    run(TOOLS/"aapt2","compile","--dir",embedded.V/"terminal-view/src/main/res","-o",B/"term.zip")
    run(TOOLS/"aapt2","compile","--dir",A/"res","-o",B/"res.zip")
    run(TOOLS/"aapt2","link","-I",JAR,"--manifest",A/"AndroidManifest.xml","-A",B/"assets","-0","imy","-0","zip","--java",B/"gen","--extra-packages","com.termux.view","-o",B/"raw.apk",B/"res.zip",B/"term.zip")
    compile_java()
    with zipfile.ZipFile(B/"raw.apk","a",8) as z:
        z.write(B/"classes.dex","classes.dex")
        for f in (B/"lib").rglob("*.so"):z.write(f,str(f.relative_to(B)))
    run(TOOLS/"zipalign","-f","-P","16","4",B/"raw.apk",B/"aligned.apk")
    if not store.exists():
        if not password:password=secrets.token_urlsafe(32)
        os.environ["RESTORER_PASSWORD"]=password
        run("keytool","-genkeypair","-alias","restorer","-keyalg","RSA","-keysize","3072","-keystore",store,"-storepass:env","RESTORER_PASSWORD","-validity","10000","-dname","CN=Restorer Studio Local")
    if not password:raise RuntimeError("Set RESTORER_PASSWORD for existing key")
    candidate=B/"signed.apk"
    run(TOOLS/"apksigner","sign","--ks",store,"--ks-pass","env:RESTORER_PASSWORD","--v4-signing-enabled","false","--out",candidate,B/"aligned.apk")
    run(TOOLS/"apksigner","verify","--verbose",candidate)
    verify(candidate,B)
    candidate.replace(D/f"Restorer-{VERSION}-Universal.apk")
if __name__=="__main__":build()
