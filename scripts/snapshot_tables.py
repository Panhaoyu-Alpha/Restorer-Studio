"""Read packet and block IDs from the output of java-agent/tests/ProtocolList.java.
Usage: python scripts/snapshot_tables.py DIR
DIR contains <id>.txt and login/<id>/ClientboundLoginFinishedPacket.class
from the same unmodified version JAR as each listing. No game files are packaged.
"""
import re,sys
from pathlib import Path
from pprint import pformat

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from restorer.build_versions import BUNDLED
from restorer.packet_ids import TABLE,CUBES

def build(folder):
    fields={k:set().union(*(v[k] for v in TABLE.values())) for k in TABLE['26.1']}
    uids=set()
    packets={}
    cubes={}
    for key,(_,kind,_,_) in BUNDLED.items():
        if kind!='snapshot':continue
        text=(folder/(key+'.txt')).read_text()
        data={}
        for stage,direction,name,i in re.findall(r"PKT (\w+) (\w+) (\w+) (\d+)",text):
            k=stage[0]+direction[0]
            if k in fields and name in fields[k]:data.setdefault(k,{})[name]=int(i)
        reg={"minecraft:"+n:(int(b),int(i)) for n,b,i in re.findall(r"REG (\w+) (\d+) (\d+)",text)
             if int(i)>0 and not n.endswith(("air","_ore","bedrock"))}
        finished=(folder/'login'/key/'ClientboundLoginFinishedPacket.class').read_bytes()
        if b'Ljava/util/UUID;' in finished:uids.add(key)
        assert (b'options' in finished.lower())==('apply_options' in data['LC'])
        assert len(data)==6 and len(reg)>100 and all(len(set(d.values()))==len(d) for d in data.values())
        for k,keys in [('PC',('player_position','login','system_chat','level_chunk_with_light')),
                       ('PS',('chat_command','client_tick_end','use_item_on','player_loaded'))]:
            assert all(n in data[k] for n in keys),(key,k)
        packets[key]=data
        cubes[key]=reg
    with (ROOT/'restorer/snapshot_ids.py').open('w') as out:
        print('"""Generated from per-version vanilla registries by scripts/snapshot_tables.py."""',file=out)
        print('SESSION_UUID =',pformat(sorted(uids),width=96),file=out)
        for name,items in [('PACKETS',packets),('BLOCKS',cubes)]:
            print(name+' = {}',file=out)
            for k,values in items.items():
                old=next(v for v in items if items[v]==values)
                body=pformat(values,width=112,sort_dicts=False) if k==old else f"{name}[{old!r}]"
                print(f"{name}[{k!r}] = {body}",file=out)

if __name__=='__main__':build(Path(sys.argv[1]))
