"""MCC 2.0 EA13 classic stdin/stdout transport. No legacy scripts or plugins."""
import platform,hashlib,os,queue,re,shutil,subprocess,sys,tarfile,tempfile,threading,time,urllib.request,zipfile
from pathlib import Path
from .world_copy import layout,VERSIONS
from .contents import unsafe,units

WIN=sys.platform=="win32"
FILE='Mcc-v2.0.0-early-access.13-'+('win-x64.zip' if WIN else 'linux-x64.tar.gz')
URL='https://github.com/MCCTeam/Minecraft-Console-Client/releases/download/v2.0.0-early-access.13/'+FILE
SHA='d73b1070359152e213b1d69755fe1d3d41d90f5487c64b169c5230e8cf2d78db' if WIN else '983318a3332b5c16835e72046d9758ced3435fd8063c9f5dddc6b3fc30c5b3d1'

def install(root,progress):
    cache=Path.home()/'.restorer'/'mcc-ea13'
    cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    pack=cache/FILE
    def verify(f):
        with f.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=SHA:raise ValueError('MCC EA13 校验失败，请检查 '+str(pack))
    if not pack.is_file():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            src=Path(tmp)/FILE
            progress(0,1,'下载 MCC 2.0 EA13')
            with urllib.request.urlopen(URL,timeout=30) as r,src.open('wb') as f:
                if not r.url.startswith('https://'):raise ValueError('需要 HTTPS')
                while data:=r.read(262144):
                    f.write(data)
                    if f.tell()>128*1024**2:raise ValueError('MCC 文件异常')
                    progress(0,1,f'下载 MCC EA13 · {f.tell()/1048576:.1f} MiB')
            verify(src)
            src.replace(pack)
    verify(pack)
    exe=root/('Mcc.Cli.exe' if WIN else 'Mcc.Cli')
    with exe.open('wb') as out:
        if WIN:
            with zipfile.ZipFile(pack) as z,z.open(next(n for n in z.namelist() if Path(n).name==exe.name)) as f:shutil.copyfileobj(f,out)
        else:
            with tarfile.open(pack) as z,z.extractfile(exe.name) as f:shutil.copyfileobj(f,out)
    exe.chmod(0o700)
    return exe

def prefix(dim,target):
    return f"/execute if dimension minecraft:{dim} if entity @s[name={target['name']}] run "

def check(plan,version,dim,target):
    if platform.machine().lower() in ("aarch64","arm64"):
        raise ValueError('MCC EA13 自动启动仅内置 x64 下载配置，ARM64 请选 ViaProxy、直连或手动配对')
    if VERSIONS[version][1]>777:raise ValueError('MCC EA13 最高支持 26.3，请选 ViaProxy')
    if any(unsafe(c) or units(prefix(dim,target)+c)>256 for c in plan.commands):
        raise ValueError('MCC 附加角色和维度检查后超过指令限制，请改用存档或 RCON')

def build(site,target,version,dim,plan):
    check(plan,version,dim,target)
    with tempfile.TemporaryDirectory(prefix='restorer-ea13-') as tmp:
        root=Path(tmp)
        exe=install(root,site.progress)
        args=[str(exe),target['name'],'-',f"{target['host']}:{target['game']}",'--auth','microsoft','-v',version,
              '--console.General.ConsoleMode=classic','--console.General.ConsoleColorMode=disable',
              '--accounts.SessionCache=none','--accounts.ProfileKeyCache=none']
        env=dict(os.environ,LANG='en_US.UTF-8',DOTNET_CLI_TELEMETRY_OPTOUT='1',SENTRY_ENABLED='false')
        if hasattr(sys,'_MEIPASS'):env['LD_LIBRARY_PATH']=env.get('LD_LIBRARY_PATH_ORIG','')
        if site.stop.is_set():raise RuntimeError('已取消')
        proc=subprocess.Popen(args,cwd=root,env=env,stdin=-1,stdout=-1,stderr=-2,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        q=queue.Queue(500)
        def read():
            try:
                for line in iter(proc.stdout.readline,b''):
                    q.put_nowait(re.sub(r'\x1b\[[0-9;]*m','',line.decode('utf8','replace')).strip())
            except (queue.Full,OSError,ValueError):
                if proc.poll() is None:proc.terminate()
        worker=threading.Thread(target=read,daemon=True)
        worker.start()
        def receive(pattern,seconds):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                if site.stop.is_set():raise RuntimeError('已取消')
                try:line=q.get(timeout=.2)
                except queue.Empty:
                    if proc.poll() is not None:break
                    continue
                if line.startswith(('[MCC] Disconnected','[MCC] Connection failed','[x]')):break
                if seconds>60:
                    match=re.search(r'enter the code: ([A-Z0-9-]{6,16})\b',line)
                    if match and line.startswith('[MCC]'):
                        with site.lock:
                            site.status['device']=match[1]
                            site.progress(0,1,'请在微软官方验证页确认 MCC 登录')
                if re.fullmatch(pattern,line):return line
            raise ValueError('MCC EA13 未取得预期回执，请检查登录、角色、维度、权限和区块加载')
        def send(cmd,pattern):
            if site.stop.is_set():raise RuntimeError('已取消')
            proc.stdin.write(('/send '+prefix(dim,target)+cmd+'\n').encode())
            proc.stdin.flush()
            line=receive(pattern,10)
            time.sleep(.18)
            return line
        try:
            site.progress(0,1,'正在等待 MCC EA13 登录')
            receive(r'\[MCC\] Server was successfully joined',600)
            with site.lock:site.status.pop('device',None)
            chunks=sorted(layout(plan)[0])
            for i,(x,z) in enumerate(chunks):
                site.progress(i,len(chunks),'MCC 核对角色、维度和区块')
                send(f'execute if loaded {16*x} 64 {16*z}',r'Test passed.*')
            patterns={'setblock':r'Changed the block at .*|Could not set the block',
                      'fill':r'Successfully filled .*|No blocks were filled',
                      'data':r'Modified (?:block data|storage).*|Nothing changed.*',
                      'summon':r'Summoned new .*'}
            changed=0
            for i,cmd in enumerate(plan.commands):
                site.progress(i,len(plan.commands),'MCC EA13 玩家建造')
                response=send(cmd,patterns[cmd.split()[0]])
                changed+=not response.startswith(('Could not','No blocks','Nothing changed'))
            return f'MCC EA13 · 已确认 {changed} 条，未改变 {len(plan.commands)-changed} 条'
        finally:
            with site.lock:site.status.pop('device',None)
            if proc.poll() is None:
                try:proc.stdin.write(b'/exit\n');proc.stdin.flush()
                except OSError:pass
            try:proc.wait(timeout=3)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            worker.join(1);proc.stdin.close();proc.stdout.close()
