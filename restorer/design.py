"""Bounded declarative designs. No commands, arbitrary NBT, tools or script execution."""
from collections import Counter,deque
import json,re,urllib.request,urllib.parse,urllib.error
from .schematic import BlockState
from .catalog import Catalog
from .packet_ids import CUBES
from .writer import encode

PALETTE = """stone stone_bricks cobblestone mossy_cobblestone cracked_stone_bricks mossy_stone_bricks polished_andesite andesite tuff_bricks polished_tuff
deepslate_bricks deepslate_tiles polished_deepslate cobbled_deepslate blackstone polished_blackstone_bricks basalt smooth_basalt
oak_planks dark_oak_planks spruce_planks birch_planks cherry_planks jungle_planks acacia_planks mangrove_planks bamboo_planks
oak_log birch_log spruce_log dark_oak_log cherry_log stripped_oak_log stripped_spruce_log stripped_dark_oak_log
moss_block grass_block dirt coarse_dirt rooted_dirt mud_bricks packed_mud sandstone cut_sandstone smooth_sandstone red_sandstone
bricks terracotta quartz_block quartz_bricks smooth_quartz calcite diorite polished_diorite granite polished_granite
sea_lantern glowstone shroomlight ochre_froglight verdant_froglight pearlescent_froglight glass tinted_glass bookshelf
gold_block iron_block copper_block oxidized_copper cut_copper oxidized_cut_copper prismarine dark_prismarine prismarine_bricks
amethyst_block obsidian crying_obsidian purpur_block end_stone_bricks packed_ice nether_bricks red_nether_bricks""".split()
PALETTE += [color+'_'+kind for color in 'white orange magenta light_blue yellow lime pink gray light_gray cyan purple blue brown green red black'.split() for kind in ('concrete','terracotta','wool','stained_glass')]
PALETTE+=['air','oak_leaves','spruce_leaves','cherry_leaves']
STYLES={'auto':'遵照描述','wood':'山地木构','court':'中式庭院','modern':'现代住宅','gothic':'哥特石构','city':'街区与路网'}
FACES={'south':(0,-1),'north':(0,1),'east':(-1,0),'west':(1,0)}
def palette(version, catalog=None):
    # The generated registry only contains ordinary blocks with item forms.
    extra = {name.removeprefix("minecraft:") for name in CUBES.get(version, {})}
    if catalog is not None:
        extra.update(catalog.materials.get(version, ()))
    return PALETTE + sorted(extra.difference(PALETTE, {"fletching_table","lodestone","reinforced_deepslate"}))

def limits(req, catalog=None):
    size=req.get('size')
    if not isinstance(size,list) or len(size)!=3 or not all(type(i)==int and 3<=i<=96 for i in size):
        raise ValueError('宽、高、深须为 3 到 96 之间的整数')
    for k,vals in [('style',STYLES),('face',FACES)]:
        if not isinstance(req.get(k),str) or req[k] not in vals:raise ValueError('请检查风格、朝向和版本')
    if not isinstance(req.get('version'),str):
        raise ValueError('请选择 Java 版本')
    (catalog or Catalog()).resolve(req['version'])
    return size

def compile_design(obj,req,catalog=None):
    size=limits(req,catalog)
    allowed=set(palette(req['version'],catalog))
    ops=obj.get('ops') if isinstance(obj,dict) else None
    if not isinstance(ops,list) or not 1<=len(ops)<=512:raise ValueError('需提供 1 至 512 条几何操作')
    blocks={}
    cost=0
    for n,row in enumerate(ops,1):
        why=f'第 {n} 条'
        if not isinstance(row,list) or len(row)!=8 or not all(isinstance(x,str) for x in row[:2]):
            raise ValueError(why+'需要形状、材质和两组三维坐标')
        mode,name,*xyz=row
        name=name.removeprefix('minecraft:')
        if mode not in ('box','walls','shell','roof','disc','ring') or name not in allowed:
            raise ValueError(why+'的形状或材质不在可用清单中')
        if any(type(v)!=int or v<0 or v>=size[i%3] for i,v in enumerate(xyz)):
            raise ValueError(why+'坐标超出场地，最大值为 '+str([v-1 for v in size]))
        a,b,c=[min(pair) for pair in zip(xyz[:3],xyz[3:])]
        d,e,f=[max(pair) for pair in zip(xyz[:3],xyz[3:])]
        cost+=(d-a+1)*(e-b+1)*(f-c+1)
        if cost>1500000:raise ValueError('几何计算量过大，请减少重叠范围')
        state=BlockState('minecraft:'+name,(('persistent','true'),) if name.endswith('_leaves') else ())
        for x in range(a,d+1):
            for z in range(c,f+1):
                if mode in ('ring','disc'):
                    def inside(dx=0,dz=0):
                        return ((2*(x+dx)-a-d)/(d-a+1))**2+((2*(z+dz)-c-f)/(f-c+1))**2<=1
                    if not inside() or mode=='ring' and all(inside(*p) for p in FACES.values()):continue
                edge=x in (a,d) or z in (c,f)
                if mode=='walls' and not edge:continue
                ys=range(b,e+1)
                if mode=='roof':
                    y=b+round((e-b)*min(x-a,d-x)/max(1,(d-a)//2))
                    ys=[y]
                for y in ys:
                    if mode=='shell' and not edge and y not in (b,e):continue
                    if name=='air':blocks.pop((x,y,z),None)
                    else:blocks[x,y,z]=state
                if len(blocks)>120000:raise ValueError('超过 12 万方块，请减小场地或用空心结构')
    if not blocks:raise ValueError('方案没有留下可用方块')
    return blocks

def review(blocks,req,catalog=None):
    w,h,d=limits(req,catalog)
    ix,iz=FACES[req['face']]
    # Ground-level walking cells with two free blocks above a floor.
    floor={(x,z) for x,y,z in blocks if y==0 and (x,1,z) not in blocks and (x,2,z) not in blocks}
    edge={(x,z) for x,z in floor if (x-ix,z-iz) not in floor and (x-ix,0,z-iz) not in blocks}
    queue=deque((p,0) for p in edge if not any((p[0]-ix*t,0,p[1]-iz*t) in blocks for t in range(1,max(w,d))))
    seen=set()
    while queue:
        p,dist=queue.popleft()
        if p in seen:continue
        seen.add(p)
        for dx,dz in FACES.values():
            q=p[0]+dx,p[1]+dz
            if q in floor and q not in seen:queue.append((q,dist+1))
    checks=[]
    if not seen:checks.append('从指定入口方向未发现两格净高的地面通道')
    elif len(seen)<len(floor):checks.append('首层部分地面与入口不连通，请检查庭院、隔墙和门洞')
    if not any(v.name.split(':')[1] in ('sea_lantern','glowstone','shroomlight') or v.name.endswith('froglight') for v in blocks.values()):checks.append('未找到常用光源，可考虑补充照明')
    lone=sum(1 for x,y,z in blocks if y and all((x+i,y+j,z+k) not in blocks for i,j,k in ((0,-1,0),(0,1,0),(1,0,0),(-1,0,0),(0,0,1),(0,0,-1))))
    if lone:checks.append(f'有 {lone} 个孤立方块，请核对悬空装饰')
    step=(len(blocks)+9999)//10000
    return dict(count=len(blocks),walk=len(seen),floor=len(floor),checks=checks,
        blocks=[[*p,v.name] for i,(p,v) in enumerate(blocks.items()) if i%step==0],
        materials=Counter(v.name.split(':')[1] for v in blocks.values()).most_common(8))

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*_,**__):return None

def endpoint(req):
    url,key=[str(req.get(x,'')).strip() for x in ('endpoint','key')]
    try:
        u=urllib.parse.urlsplit(url)
        local=u.hostname in ('127.0.0.1','localhost','::1')
        if not u.hostname or u.username is not None or u.query or u.fragment or not url.isascii() or re.search(r'[\\\s\x00-\x1f]',url):raise ValueError
        if u.scheme!='https' and not (local and u.scheme=='http' and not key):raise ValueError
        _=u.port
    except ValueError:raise ValueError('请使用可信的 HTTPS 接口地址，禁止附带账号或查询参数。本机 HTTP 仅限免密模型') from None
    if not local and not key:raise ValueError('请填写 API Key')
    if not re.fullmatch(r'[!-~]{0,2048}',key):raise ValueError('请检查 API Key 格式')
    base=url.rstrip('/')
    for suffix in ('/chat/completions','/models'):
        if base.endswith(suffix):
            base=base[:-len(suffix)]
            break
    headers={'Accept':'application/json'}
    if key:headers['Authorization']='Bearer '+key
    opener=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}) if local else urllib.request.ProxyHandler())
    return base,headers,opener

def models(req):
    base,headers,opener=endpoint(req)
    try:
        request=urllib.request.Request(base+'/models',headers=headers)
        with opener.open(request,timeout=12) as response:
            raw=response.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:raise ValueError
        obj=json.loads(raw)
        entries=obj.get('data',obj.get('models')) if isinstance(obj,dict) else obj
        if not isinstance(entries,list):raise ValueError
        ids=set()
        for entry in entries[:10000]:
            name=entry.get('id',entry.get('name')) if isinstance(entry,dict) else entry
            if isinstance(name,str) and 0<len(name.strip())<=150 and name.isprintable():
                ids.add(name.strip())
    except urllib.error.HTTPError as e:
        raise ValueError(f'模型列表 HTTP {e.code}，请核对地址与授权，或手动填写模型 ID。') from None
    except Exception:
        raise ValueError('无法读取模型列表，请检查网络、证书或服务商的 /models 接口。可手动填写。') from None
    if not ids:raise ValueError('接口未返回可选模型，请手动填写模型 ID。')
    return dict(models=sorted(ids,key=lambda v:(v.casefold(),v)))

def generate(req,catalog=None):
    size=limits(req,catalog)
    model,brief=[str(req.get(x,'')).strip() for x in ('model','brief')]
    if not 1<=len(model)<=150 or not 1<=len(brief)<=3000:raise ValueError('请检查模型和建筑描述（最长 3000 字）')
    base,headers,opener=endpoint(req)
    url=base+'/chat/completions'
    if catalog is not None:catalog.sync_materials(req['version'])
    system="""你是 Minecraft Java 原版建筑设计师。只输出单个 JSON 对象 {"ops":[["box","oak_planks",0,0,0,5,0,5],...]}。不要输出代码、命令、注释和 Markdown。按顺序覆写，坐标均为整数，含两端。box 实心长方体，walls 仅四面墙，shell 含顶底的空壳，disc 椭圆柱，ring 椭圆柱外壁，roof 沿 X 轴两侧低、中间高的双坡屋面，air 用于挖空。Y0 是可走地板，Y1 为脚，X 向东 Z 向南。先确定入口与路径，再搭体量、楼面、屋顶、柱梁，后挖门窗并放玻璃、安排家具与光源。保证主入口连到室外且至少两格净高，楼层之间有通路。注意檐口厚度、转角、墙脚、材料层次与建筑用途。场地是上限，不强求铺满。优先满足用户的明确尺寸、留空和禁用项，完成后检查朝向与边界。尽量用 30 至 120 条操作，最多 512 条。只可选以下材质："""+' '.join(palette(req['version'],catalog))
    spec=dict(java=req['version'],max_inclusive=[v-1 for v in size],front=req['face'],style=STYLES[req['style']],description=brief)
    if req.get('previous'):
        previous=req['previous']
        prev=compile_design(previous,req,catalog)
        spec.update(previous=previous,feedback=review(prev,req,catalog)['checks'],revision='按要求修订并返回完整方案，保留无关部分')
    data=json.dumps(dict(model=model,messages=[dict(role='system',content=system),dict(role='user',content=json.dumps(spec,ensure_ascii=False))],stream=False),ensure_ascii=False).encode()
    headers['Content-Type']='application/json'
    try:
        with opener.open(urllib.request.Request(url,data,headers),timeout=100) as r:raw=r.read(1048577)
    except urllib.error.HTTPError as e:
        raise ValueError('AI 接口 HTTP '+str(e.code)+'，请核对地址、模型、授权和额度。出于安全考虑不跟随重定向') from None
    except Exception as err:raise ValueError('无法连接 AI 接口，请检查网络和证书，稍后再试 · '+type(err).__name__) from None
    try:
        if len(raw)>1048576:raise ValueError
        txt=json.loads(raw)['choices'][0]['message']['content'].strip()
        obj=json.loads(re.sub(r'^\x60{3}(?:json)?\s*|\s*\x60{3}$','',txt,flags=re.I))
    except Exception:raise ValueError('模型未返回完整 JSON 方案，请缩小规模或更换模型') from None
    blocks=compile_design(obj,req,catalog)
    return dict(design={'ops':obj['ops']},**review(blocks,req,catalog))

def request(state,req):
    if req.get('op')=='models':return models(req)
    catalog=getattr(state,'catalog',None) or Catalog()
    if req.get('op')=='adopt':
        blocks=compile_design(req.get('design'),req,catalog)
        low=tuple(map(min,zip(*blocks)))
        high=tuple(map(max,zip(*blocks)))
        return state.load_bytes(encode(blocks,low,high,catalog.resolve(req['version'])[0],'AI Studio'),'AI.litematic',req.get('revision'))
    if req.get('op')=='example':
        req.update(size=[17,13,15],face='south',style='wood')
        ops=[['box','moss_block',0,0,0,16,0,14],['box','stone_bricks',2,0,2,14,0,11],['walls','spruce_planks',3,1,3,13,5,10],['box','oak_planks',3,5,3,13,5,10],['roof','deepslate_tiles',2,5,1,14,10,12]]
        for x in [3,13]:
            for z in [3,10]:ops.append(['box','spruce_log',x,1,z,x,5,z])
        for x in [5,10]:ops.append(['box','glass',x,2,10,x+1,3,10])
        for i in range(4):ops.append(['walls','oak_planks',5+i,6+i,3,11-i,6+i,10])
        ops.extend([['box','air',8,1,10,8,3,10],['box','stone_bricks',7,0,10,9,0,14],['box','bookshelf',4,1,4,6,2,4],['box','ochre_froglight',8,4,7,8,4,7]])
        obj={'ops':ops}
        return dict(design=obj,**review(compile_design(obj,req,catalog),req,catalog))
    if req.get('op')=='generate':return generate(req,catalog)
    raise ValueError('未知设计操作')
