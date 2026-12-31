"""Integration test for the actual packaged JAR with two simulated Minecraft Java processes."""
import sys, tempfile,subprocess,os,shutil,time,json,zipfile,threading,gzip
from pathlib import Path
D=Path(sys.argv[1]).resolve()
ROOT=Path(__file__).resolve().parents[1]
from urllib.request import Request, urlopen
from verify_apk import verify, APP
import xml.etree.ElementTree as ET
VERSION=ET.parse(Path(__file__).resolve().parent/"AndroidManifest.xml").getroot().attrib["{http://schemas.android.com/apk/res/android}versionName"]
apk=Path(sys.argv[2]).resolve() if len(sys.argv)>2 else D/f'Restorer-{VERSION}-Universal.apk'
verify(apk)
with tempfile.TemporaryDirectory() as t:
    work=Path(t)
    phone=work/'phone'
    with zipfile.ZipFile(apk) as z:
        (work/'app.imy').write_bytes(z.read(APP))
        for entry in z.namelist():
            if not entry.startswith('assets/studio/'):continue
            dst=phone/entry.removeprefix('assets/studio/')
            if not dst.resolve().is_relative_to(phone):raise ValueError(entry)
            dst.parent.mkdir(parents=True,exist_ok=True)
            dst.write_bytes(z.read(entry))
    sys.path[:0]=[str(work/'app.imy'),str(ROOT)]
    import mobile
    from restorer import capture
    from tests import test_agent_jvm_integration as j
    from tests.test_capture import nbt,part,wait
    assert all(str(m.__file__).startswith(str(work/'app.imy')) for m in (mobile,capture,mobile.web))
    url,token=mobile.start(str(phone)).split('|')
    for path in ['', 'api/health', *[p.lstrip('/') for p in mobile.web.STATIC_FILES]]:
        with urlopen(Request(url+path,headers={'X-Restorer-Token':token}),timeout=10) as res:
            data=res.read()
            assert res.status==200 and data
            if not path:assert token.encode() in data and b'pair-export' in data
            if path=='api/health':assert json.loads(data)['ok']
    print("Signed package Python, workbench and assets OK")
    src=work/'mock'
    for rel,code in [('net/minecraft/client/Minecraft.java',j.NMC),
        ('net/minecraft/client/multiplayer/ClientPacketListener.java',j.NCONN),
        ('net/minecraft/client/multiplayer/ClientLevel.java',j.LEVEL_JAVA),('net/minecraft/core/BlockPos.java',j.BPPOS),
        ('MockMain.java',j.MAIN)]:
        f=src/rel;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(code)
    subprocess.run(['java','-jar',str(D/'ecj.jar'),'-17','-proc:none','-d',str(src),*map(str,src.rglob('*.java'))],check=True)
    games={}
    try:
        for name in ['FCL','ZL2']:
            folder=work/name;folder.mkdir()
            jar=mobile.export_agent(name)
            games[name]=subprocess.Popen(['java',f'-javaagent:{jar}=mobile',f'-Duser.home={folder}',f'-Dmock.ready={folder}/ready',f'-Dmock.out={folder}/log','-cp',str(src),'MockMain'])
        for _ in range(45):
            if len(mobile.discover())==2:break
            time.sleep(.2)
        assert {p.name:p.pid for p in mobile.discover()}=={k:v.pid for k,v in games.items()}
        print('Paired PIDs OK')
        for name,g in games.items():
            ex=mobile.ae.AgentExecutor(g.pid)
            ex.start()
            assert ex.ping()['in_world']
            ex.execute('/setblock 1 64 2 minecraft:stone')
            assert ex.query_world_blocks([(1,64,2)])==['Block{minecraft:air}']
            ex.close()
            assert 'mock-game-main|setblock' in (work/name/'log').read_text()
        print('PING, QUERY, EXEC OK')
        pid=str(games['FCL'].pid)
        remote=work/'FCL'/'.lr-studio/capture-v3'/pid
        remote.mkdir(parents=True)
        (remote/'status.json').write_text(json.dumps(dict(session='ok',mode='multiplayer',busy=False,version=5141)))
        def respond():
            for _ in range(200):
                if (remote/'request.json').exists():break
                time.sleep(.02)
            req=json.loads((remote/'request.json').read_text())
            path=remote/req['id']
            tag=part(False)
            blob=gzip.compress(nbt(tag))
            (path/'-1_0.nbt').write_bytes(blob)
            (path/'done.json').write_text(json.dumps(dict(count=1,version=5141,session='ok')))
        threading.Thread(target=respond).start()
        cap=capture.Capture()
        cap.start(dict(source=pid,session='ok',protocol='vanilla',a=[-1,64,0],b=[-1,65,0]))
        result=wait(cap)
        assert result['state']=='ready' and result['slots']==1 and result['entities']==1,result
        print('Capture relay, inventory, entity and litematic OK')
        time.sleep(.2)
        for g in games.values():g.terminate();g.wait()
        assert not mobile.discover()
        print('Exit detection OK')
    finally:
        for g in games.values():
            if g.poll() is None:g.kill();g.wait()
