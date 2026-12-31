"""Android-only host. Pair each launcher separately via an explicitly exported JAR."""
import sys, base64, hashlib, hmac, json, secrets, shutil, socket, threading, zipfile, re
from pathlib import Path
from restorer import agent_bridge as ab, agent_executor as ae, capture, web
from restorer.processes import MinecraftProcess

channels = {}
base = None
server = None
boot = None
lock = threading.Lock()


def init(path):
    global base,channels
    base = Path(path)
    # No ongoing capture survives a cold process start.
    shutil.rmtree(base/"snapshots", ignore_errors=True)
    capture.ROOT = base/"phone-capture"
    shutil.rmtree(capture.ROOT, ignore_errors=True)
    capture.ROOT.mkdir(mode=0o700)
    config=base/"pairing.json"
    if not config.exists():
        ports=secrets.SystemRandom().sample(range(24000,43999),2)
        data={k:dict(port=p,key=secrets.token_hex(32)) for k,p in zip(("FCL","ZL2"),ports)}
        tmp=base/"pair.tmp"
        tmp.write_text(json.dumps(data))
        tmp.replace(config)
    channels=json.loads(config.read_text())


def export_agent(launcher):
    pair=channels[launcher]
    target=base/f"Restorer-{launcher}.jar"
    with zipfile.ZipFile(base/"restorer-agent.jar") as z, zipfile.ZipFile(target,"w") as out:
        for info in z.infolist():
            out.writestr(info,z.read(info))
        out.writestr("lr-mobile.properties","launcher=%s\nport=%d\nkey=%s\n"%(launcher,pair["port"],pair["key"]))
    return str(target)


class PhoneClient(ab.AgentBridgeClient):
    def __init__(self,name):
        self.name=name
        pair=channels[name]
        super().__init__(pair['port'],pair['key'])
    def connect(self,timeout=1.2):
        try:
            self._sock=socket.create_connection(('127.0.0.1',self.port),timeout=timeout)
            self._sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            nonce=secrets.token_hex(16)
            self._send("MOBILE\t"+nonce+"\n")
            kind,other,proof=self._read_reply(timeout).split("\t")
            def sign(role):
                return hmac.new(self.token.encode(),f"{role}:{nonce}:{other}".encode(),hashlib.sha256).hexdigest()
            if kind!="PROOF" or not hmac.compare_digest(proof,sign("server")):
                raise ValueError("配对不匹配")
            self._send("AUTH\t"+sign("client")+"\n")
            if self._read_reply(timeout)!="OK\tAUTH": raise ValueError("配对失败")
            kind,pid,self.version,name=self.rpc("ID",timeout).split("\t")
            if name!=self.name or kind!="ID" or not pid.isdigit():raise ValueError("游戏身份不匹配")
            self.pid=pid
            return self
        except Exception:
            if self._sock: self._sock.close()
            self._sock=None
            raise
    def rpc(self,cmd,timeout=4):
        self._send("PHONE\t"+cmd+"\n")
        return self._read_reply(timeout)
    def fetch(self,cmd):
        line=self.rpc(cmd)
        if line=="NONE":return None
        typ,length=line.split("\t")
        left=int(length)
        if typ!="DATA" or not 0<=left<=67108864:raise ValueError("异常采集数据")
        out=bytearray()
        while left:
            part=base64.b64decode(self._read_reply(5),validate=True)
            if len(part)!=min(left,24576):raise ValueError("不完整的区块数据")
            out.extend(part)
            left-=len(part)
        return bytes(out)


def discover(include_all_java=False):
    found=[]
    for name in channels:
        try:
            c=PhoneClient(name).connect(.65)
            found.append(MinecraftProcess(int(c.pid),name,"",[],name,c.version,5))
            c.close()
        except (OSError,ValueError,ab.AgentBridgeError):
            pass
    return found


def link(pid):
    for name in channels:
        try: c=PhoneClient(name).connect()
        except (OSError,ValueError,ab.AgentBridgeError):continue
        if c.pid==str(pid):return c
        c.close()
    raise ab.AgentBridgeError("未连接游戏 JVM，请确认启动器已加载本机导出的 Agent 并刷新")


def connect_executor(self):
    c=link(self.pid)
    try:
        info=c.ping()
    except Exception:
        c.close()
        raise
    with self._lock:
        old,self._client=self._client,c
        self.connection_info=info
    if old:old.close()


def peers():
    result=[]
    for name in channels:
        try:
            c=PhoneClient(name).connect(.65)
            try:
                raw=c.fetch("STATUS")
                if raw:
                    (capture.ROOT/c.pid).mkdir(exist_ok=True)
                    result.append(dict(json.loads(raw),pid=c.pid))
            finally:c.close()
        except (OSError,ValueError,ab.AgentBridgeError):pass
    return result


def relay(op,pid,job=None,payload=None):
    try:c=link(pid)
    except Exception:
        if op=="END":return
        raise
    try:
        if op=="STOP":
            if c.rpc("STOP\t"+base64.b64encode(payload.encode()).decode())!="OK":raise ValueError("停止请求失败")
        elif op in ("JOB","MENU"):
            data=base64.b64encode(json.dumps(payload).encode()).decode()
            if c.rpc(op+"\t"+job.name+":"+data)!="OK":raise ValueError("游戏未接受采集请求")
        elif op=="PULL":
            line=c.rpc("LIST\t"+job.name)
            if not line.startswith("FILES\t"):raise ValueError("游戏任务已过期")
            for name in sorted(filter(None,line[6:].split(',')),key=lambda n:n=="done.json"):
                if not re.fullmatch(r'(?:(?:progress|done|error|menu-result)\.json|-?\d{1,8}_-?\d{1,8}\.nbt)',name):raise ValueError("回复无效")
                dest=job/name
                if dest.exists() and name!="progress.json":continue
                data=c.fetch("READ\t"+job.name+":"+name)
                if data is None:raise ValueError("回复已失效")
                dest.write_bytes(data)
        elif op=="END":
            try:c.rpc("END\t"+job.name)
            except Exception:pass
    finally:c.close()


def authorization_pending():
    """The UI can be suspended while the system browser handles sign-in."""
    return server is not None and server.authorization_pending()


def browser_ticket():
    # Only the native recovery button can request a handoff.
    with lock:
        if server is None:
            raise RuntimeError("本机工作台尚未启动")
        return server.issue_browser_ticket()


def start(path):
    global server,boot
    with lock:
        if server:
            server.catalog.start()
            return boot
        init(path)
        if sys.platform=="android" or hasattr(sys,"getandroidapilevel") or "java" in sys.modules:
            from restorer import transport, via_helper
            via_helper.mobile_root=base
            transport.ANDROID=True
        web.find_minecraft_processes=discover
        web.get_agent_jar_path=lambda:base/"restorer-agent.jar"
        capture.clients=peers
        web.clients=peers
        ae.AgentExecutor.start=connect_executor
        capture.phone=relay
        token=secrets.token_hex(32)
        server=web.make_server("127.0.0.1",0,token,base/"static",mobile=True,
                               login_path=base/".restorer"/"via"/"via.login")
        threading.Thread(target=server.serve_forever,daemon=True).start()
        boot=f"http://127.0.0.1:{server.server_port}/|{token}"
        return boot
