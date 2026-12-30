package studio;

import com.google.gson.Gson;
import net.minecraft.SharedConstants;
import net.minecraft.client.Minecraft;
import net.minecraft.core.BlockPos;
import net.minecraft.nbt.*;
import net.minecraft.util.ProblemReporter;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.*;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.storage.TagValueOutput;
import net.minecraft.world.phys.AABB;
import java.nio.file.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;

/** Only accepts bounded read requests. No arbitrary paths, commands or remote listener. */
public final class Capture {
    static final Gson JSON=new Gson();
    static final Path DIR=Path.of(System.getProperty("user.home"),".lr-studio","capture-v3",
             Long.toString(ProcessHandle.current().pid()));
    static final Path REQUEST=DIR.resolve("request.json");
    static final int VERSION=SharedConstants.getCurrentVersion().dataVersion().version();
    record Request(String id,String session,int[] low,int[] high,long expires,String mode) {}
    record Heartbeat(String session,String mode,String dimension,int[] player,int version,boolean busy,String game,boolean canQuery,
                     VisibleData.MenuInfo menu,int recorded){}
    record MenuAction(String id,String session,String action,VisibleData.MenuInfo menu,long expires){}
    VisibleData visible=new VisibleData();
    static final String GAME=SharedConstants.getCurrentVersion().id();

    void handleMenu(Minecraft mc) throws IOException {
        Path file=DIR.resolve("menu.json");
        if(!Files.isRegularFile(file))return;
        MenuAction a=JSON.fromJson(Files.readString(file),MenuAction.class);
        Files.delete(file);
        if(a==null || a.id==null || !a.id.matches("[a-f0-9]{32}"))return;
        Path reply=DIR.resolve(a.id).resolve("menu-result.json");
        if(!Files.isDirectory(reply.getParent(),LinkOption.NOFOLLOW_LINKS))return;
        try{
            if(active!=null || !session.equals(a.session) || System.currentTimeMillis()>a.expires)
                throw new IOException("会话已变更、请求超时或正在采集");
            int n=0;
            if("clear".equals(a.action))visible.clear();
            else if("record".equals(a.action))n=visible.remember(mc,a.menu);
            else throw new IOException("无效的容器操作");
            publish(reply,Map.of("slots",n,"recorded",visible.count()));
        }catch(Exception e){publish(reply,Map.of("error",String.valueOf(e.getMessage())));}
    }
    Level world;
    String session="";

    int tick;
    Job active;
    boolean registered;

    private static Capture running;
    private final ScheduledExecutorService timer=Executors.newSingleThreadScheduledExecutor(r->{
        Thread t=new Thread(r,"Restorer-Capture");t.setDaemon(true);return t;
    });
    private final java.util.concurrent.atomic.AtomicBoolean pending=new java.util.concurrent.atomic.AtomicBoolean();
    // Called by the existing authenticated bridge on the game thread.
    public static synchronized String enable()throws IOException {
        Minecraft mc=Minecraft.getInstance();
        if(mc.level==null||mc.player==null)throw new IOException("请先进入世界");
        if(running==null){
            Files.createDirectories(DIR);
            if(Files.isSymbolicLink(DIR))throw new IOException("采集目录不能是符号链接");
            if(Files.getFileStore(DIR).supportsFileAttributeView("posix"))
                Files.setPosixFilePermissions(DIR,java.nio.file.attribute.PosixFilePermissions.fromString("rwx------"));
            Files.deleteIfExists(DIR.resolve("stop"));
            running=new Capture();
            Capture c=running;
            c.tick=9;
            c.poll(mc);
            c.timer.scheduleWithFixedDelay(()->{
                if(c.pending.compareAndSet(false,true))mc.execute(()->{
                    try{if(!c.timer.isShutdown())c.poll(mc);}
                    finally{c.pending.set(false);}
                });
            },100,100,TimeUnit.MILLISECONDS);
        }
        return "采集端已启动";
    }
    private synchronized void shutdown()throws IOException {
        timer.shutdownNow();
        fail(new IOException("采集端停止"));
        synchronized(Capture.class){running=null;}
        Files.deleteIfExists(DIR.resolve("status.json"));
        Files.deleteIfExists(DIR.resolve("stop"));
    }
    static void publish(Path file,Object data) throws IOException {
        Path tmp=file.resolveSibling(file.getFileName()+".tmp");
        Files.writeString(tmp,JSON.toJson(data));
        Files.move(tmp,file,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
    }
    void fail(Exception e){
        if(active!=null){
            active.finish();
            try{publish(active.dir.resolve("error.json"),Map.of("error",String.valueOf(e.getMessage())));}
            catch(IOException ignored){}
            active=null;
        }
    }
    void poll(Minecraft mc){
        try{
            tick++;
            if(tick%5==0 && Files.exists(DIR.resolve("stop"))){
                if(session.equals(Files.readString(DIR.resolve("stop")))){shutdown();return;}
                Files.deleteIfExists(DIR.resolve("stop"));
            }
            if(world!=mc.level){
                fail(new IOException("世界或维度已切换"));
                world=mc.level;
                visible=new VisibleData();
                registered=false;
                session=UUID.randomUUID().toString();
                Files.deleteIfExists(DIR.resolve("status.json"));
            }
            if(world==null || mc.player==null)return;
            if(active!=null && active.remote && mc.getConnection()==null)throw new IOException("连接已关闭");
            if(active!=null && active.remote && mc.getConnection()!=active.connection)
                throw new IOException("游戏连接已切换");
            if(mc.getSingleplayerServer()==null)visible.observe(mc);
            if(active!=null)active.advance(mc);
            if(tick%5!=0)return;
            boolean remote=mc.getSingleplayerServer()==null;
            if(remote)handleMenu(mc);
            String mode=remote?"multiplayer":"integrated";
            BlockPos p=mc.player.blockPosition();
            publish(DIR.resolve("status.json"),new Heartbeat(session,mode,world.dimension().identifier().toString(),
                new int[]{p.getX(),p.getY(),p.getZ()},VERSION,active!=null,GAME,
                mc.player.permissions().hasPermission(net.minecraft.server.permissions.Permissions.COMMANDS_GAMEMASTER),
                remote?visible.info(mc):null,visible.count()));
            if(active!=null || !Files.isRegularFile(REQUEST))return;
            Request r=JSON.fromJson(Files.readString(REQUEST),Request.class);
            Files.delete(REQUEST);
            if(r==null || r.id==null || !r.id.matches("[a-f0-9]{32}"))return;
            active=new Job(r,remote);
            if(!session.equals(r.session)||r.expires<System.currentTimeMillis())throw new IOException("采集请求过期，请刷新");
            if(!Files.isDirectory(active.dir,LinkOption.NOFOLLOW_LINKS))
                throw new IOException("任务已取消");
            if(!remote && !"integrated".equals(r.mode))throw new IOException("单人模式会话不匹配");
            if(remote && !"visible".equals(r.mode) && !"servux".equals(r.mode) && !"vanilla".equals(r.mode))
                throw new IOException("请选择可见数据、原版查询或 Servux");
            active.begin();
        }catch(Exception e){fail(e);}catch(LinkageError e){fail(new IOException("游戏接口版本不匹配："+e));}
    }

    final class Job {
        final Request r;
        final Path dir;
        final boolean remote;
        final Queue<ChunkPos> queue=new ArrayDeque<>();
        ChunkPos chunk;
        int done;
        long deadline;
        Protocol.Parts parts;
        CompletableFuture<CompoundTag> future;
        Job(Request req,boolean multi){
            r=req;remote=multi;dir=DIR.resolve(r.id);
        }
        final net.minecraft.client.multiplayer.ClientPacketListener connection=Minecraft.getInstance().getConnection();
        ServuxSession link;
        VanillaQueries vanilla;
        int queries;
        boolean viaVisible(){return remote && "visible".equals(r.mode);}
        boolean viaVanilla(){return remote && "vanilla".equals(r.mode);}
        void finish(){
            if(link!=null){link.close();link=null;}
            registered=false;
        }
        void begin()throws Exception{
            long count=1;
            for(int i=0;i<3;i++){
                int a=r.low[i],b=r.high[i];
                if(a>b||a< -30000000||b>30000000||(count*=1L+b-a)>250000)
                    throw new IOException("选区超过 25 万格或范围无效");
            }
            if(r.low[1]<world.getMinY()||r.high[1]>world.getMaxY())throw new IOException("超出当前维度高度");
            for(int x=r.low[0]>>4;x<=r.high[0]>>4;x++)
                for(int z=r.low[2]>>4;z<=r.high[2]>>4;z++){
                    if(queue.size()>=128)throw new IOException("单次最多 128 区块");
                    if(world.getChunkSource().getChunkNow(x,z)==null)throw new IOException("请靠近并加载区块 "+x+", "+z);
                    queue.add(new ChunkPos(x,z));
                }
            deadline=System.currentTimeMillis()+15000;
            if(viaVanilla()){
                if(!Minecraft.getInstance().player.permissions().hasPermission(
                      net.minecraft.server.permissions.Permissions.COMMANDS_GAMEMASTER))
                    throw new IOException("原版 NBT 查询需要游戏管理员权限，请使用获授权的账户或存档备份");
            }else if(remote && !viaVisible()){
                if(!GAME.equals("26.4.1"))throw new IOException("可选 Servux 通道仅适用于 26.4.1");
                Minecraft mc=Minecraft.getInstance();
                link=ServuxSession.open(mc.getConnection().getConnection(),msg->mc.execute(()->{
                    if(active!=this || mc.level!=world || mc.getConnection()==null || !Files.isDirectory(dir))return;
                    try{receive(msg);}catch(Exception e){fail(e);}
                }),error->mc.execute(()->{if(active==this)fail(new IOException(error));}));
            }
        }
        void receive(Protocol msg)throws Exception{
            if(msg.kind()==1 && !registered){
                if(msg.tag()==null || msg.tag().getIntOr("version",-1)!=2)throw new IOException("Servux 协议版本不符");
                registered=true;
            }else if(msg.kind()==11&&parts!=null){
                CompoundTag reply=parts.add(msg.fragment());
                if(reply==null)return;
                if(!"BulkEntityReply".equals(reply.getStringOr("Task","")) ||
                    reply.getIntOr("chunkX",Integer.MIN_VALUE)!=chunk.x()||
                    reply.getIntOr("chunkZ",Integer.MIN_VALUE)!=chunk.z())throw new IOException("收到非本次选区的回复");
                parts=null;
                CompoundTag result=sample(world,r,chunk,false);
                result.put("Reply",reply);
                store(result);
            }
        }
        void store(CompoundTag result) throws IOException {
            Path tmp=dir.resolve("part.tmp");
            NbtIo.writeCompressed(result,tmp);
            Files.move(tmp,dir.resolve(chunk.x()+"_"+chunk.z()+".nbt"),StandardCopyOption.ATOMIC_MOVE);
            chunk=null;
            done++;
            deadline=System.currentTimeMillis()+15000;
        }
        void advance(Minecraft mc)throws Exception{
            if(!Files.isDirectory(dir,LinkOption.NOFOLLOW_LINKS))throw new IOException("采集已取消");
            if(System.currentTimeMillis()>deadline){
                registered=false;
                throw new IOException(viaVanilla()?"原版 NBT 查询超时，请核对权限和实体状态，期间避免使用 F3+I":
                    remote?"Servux 超时，请核对 litematic_data、版本和玩家权限":"内置服务端超时，请解除暂停");
            }
            if(vanilla!=null){
                int before=vanilla.count;
                boolean ready=vanilla.advance(mc.getConnection().getDebugQueryHandler());
                if(before!=vanilla.count){
                    deadline=System.currentTimeMillis()+15000;
                    if(++queries%5==0)publish(dir.resolve("progress.json"),Map.of("queries",queries));
                }
                if(ready){store(vanilla.result);vanilla=null;}
                return;
            }
            if(future!=null&&future.isDone()){store(future.join());future=null;}
            if(chunk!=null || remote&&!viaVisible()&&!viaVanilla()&&!registered || tick%3!=0)return;
            if(queue.isEmpty()){
                finish();
                publish(dir.resolve("done.json"),Map.of("count",done,"session",session,"version",VERSION));
                active=null;
                return;
            }
            chunk=queue.remove();
            if(world.getChunkSource().getChunkNow(chunk.x(),chunk.z())==null)throw new IOException("区块已卸载");
            deadline=System.currentTimeMillis()+15000;
            if(viaVisible()){
                store(sample(world,r,chunk,false,visible));
            }else if(viaVanilla()){
                vanilla=new VanillaQueries(world,r,chunk);
            }else if(remote){
                parts=new Protocol.Parts();
                link.send(Protocol.bulk(chunk,r.low[1],r.high[1]));
            }else{
                var server=mc.getSingleplayerServer();
                var dimension=world.dimension();
                var current=chunk;
                future=CompletableFuture.supplyAsync(()->sample(server.getLevel(dimension),r,current,true),server);
            }
        }
    }

    static CompoundTag sample(Level level,Request r,ChunkPos chunk,boolean integrated){
        return sample(level,r,chunk,integrated,null);
    }
    static CompoundTag sample(Level level,Request r,ChunkPos chunk,boolean integrated,VisibleData partial){
        if(level==null||level.getChunkSource().getChunkNow(chunk.x(),chunk.z())==null)throw new IllegalStateException("服务端区块未加载");
        int x0=Math.max(r.low[0],chunk.getMinBlockX()),x1=Math.min(r.high[0],chunk.getMaxBlockX());
        int z0=Math.max(r.low[2],chunk.getMinBlockZ()),z1=Math.min(r.high[2],chunk.getMaxBlockZ());
        int y0=r.low[1],y1=r.high[1];
        int[] indices=new int[(x1-x0+1)*(z1-z0+1)*(y1-y0+1)];
        List<Integer> expected=new ArrayList<>();
        ListTag palette=new ListTag(),tiles=new ListTag(),entities=new ListTag();
        Map<BlockState,Integer> lookup=new HashMap<>();
        int i=0;
        for(int y=y0;y<=y1;y++)for(int z=z0;z<=z1;z++)for(int x=x0;x<=x1;x++){
            BlockPos p=new BlockPos(x,y,z);
            BlockState st=level.getBlockState(p);
            indices[i]=lookup.computeIfAbsent(st,b->{palette.add(NbtUtils.writeBlockState(b));return palette.size()-1;});
            if(st.hasBlockEntity()){
                expected.add(i);
                if(integrated||partial!=null){
                    var be=level.getBlockEntity(p);
                    if(be==null)throw new IllegalStateException("方块实体尚未就绪 "+p);
                    tiles.add(partial==null?be.saveWithFullMetadata(level.registryAccess()):partial.tile(level,p,be));
                }
            }
            i++;
        }
        CompoundTag out=new CompoundTag();
        out.put("Palette",palette);out.putIntArray("Indices",indices);
        out.putIntArray("Expected",expected.stream().mapToInt(n->n).toArray());
        if(integrated||partial!=null){
            AABB box=new AABB(x0,y0,z0,x1+1,y1+1,z1+1);
            for(Entity e:level.getEntities((Entity)null,box,e->!(e instanceof Player))){
                var value=TagValueOutput.createWithContext(ProblemReporter.DISCARDING,level.registryAccess());
                if(!e.save(value))continue;
                CompoundTag tag=value.buildResult();
                if(partial!=null)VisibleData.limitEntity(tag);
                tag.putInt("entityId",e.getId());
                entities.add(tag);
            }
            CompoundTag reply=new CompoundTag();
            reply.putString("Task","LocalReply");reply.putInt("chunkX",chunk.x());reply.putInt("chunkZ",chunk.z());
            reply.put("TileEntities",tiles);reply.put("Entities",entities);
            out.put("Reply",reply);
        }
        return out;
    }
}
