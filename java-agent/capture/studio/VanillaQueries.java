package studio;

import net.minecraft.client.DebugQueryHandler;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.*;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.*;
import net.minecraft.world.phys.AABB;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.Queue;
import java.util.concurrent.CompletableFuture;

/** Original client debug queries use one callback slot. Always wait for its reply. */
final class VanillaQueries {
    record Target(BlockPos pos, Entity entity, String type) {}
    private final Queue<Target> queue = new ArrayDeque<>();
    private final ListTag tiles = new ListTag(), entities = new ListTag();
    private final Level level;
    final CompoundTag result;
    private Target current;
    private CompletableFuture<CompoundTag> pending;
    int count;

    VanillaQueries(Level level, Capture.Request r, ChunkPos chunk) throws IOException {
        this.level = level;
        result = Capture.sample(level, r, chunk, false);
        int x0=Math.max(r.low()[0],chunk.getMinBlockX()), x1=Math.min(r.high()[0],chunk.getMaxBlockX());
        int z0=Math.max(r.low()[2],chunk.getMinBlockZ()), z1=Math.min(r.high()[2],chunk.getMaxBlockZ());
        int dx=x1-x0+1, dz=z1-z0+1;
        for(int i:result.getIntArray("Expected").orElseThrow()){
            BlockPos pos = new BlockPos(x0+i%dx, r.low()[1]+i/(dx*dz), z0+i/dx%dz);
            var tile=level.getBlockEntity(pos);
            if(tile==null)throw new IOException("方块实体未就绪 "+pos);
            queue.add(new Target(pos,null,BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(tile.getType()).toString()));
        }
        AABB area = new AABB(x0,r.low()[1],z0,x1+1,r.high()[1]+1,z1+1);
        for(Entity e:level.getEntities((Entity)null,area,e->!(e instanceof Player))){
            if(area.contains(e.position()) && !e.isPassenger() && e.getType().canSerialize())
                queue.add(new Target(null,e,BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString()));
        }
        CompoundTag reply=new CompoundTag();
        reply.putString("Task","LocalReply");
        reply.putInt("chunkX",chunk.x());reply.putInt("chunkZ",chunk.z());
        reply.put("TileEntities",tiles);reply.put("Entities",entities);
        result.put("Reply",reply);
    }
    boolean advance(DebugQueryHandler handler)throws IOException {
        if(pending!=null){
            if(!pending.isDone())return false;
            CompoundTag tag=pending.join();
            pending=null;
            if(tag==null)throw new IOException("原版服务器未返回 NBT，采集已终止");
            tag.putString("id",current.type());
            if(current.pos()!=null){
                BlockPos pos=current.pos();
                var tile=level.getBlockEntity(pos);
                if(tile==null||!current.type().equals(BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(tile.getType()).toString()))
                    throw new IOException("采集期间方块已改变 "+pos);
                tag.putInt("x",pos.getX());tag.putInt("y",pos.getY());tag.putInt("z",pos.getZ());
                tiles.add(tag);
            }else{
                if(current.entity().isRemoved()||!tag.contains("Pos"))throw new IOException("实体已离开或数据缺失");
                tag.putInt("entityId",current.entity().getId());
                entities.add(tag);
            }
            count++;
        }
        if(queue.isEmpty())return true;
        current=queue.remove();
        pending=new CompletableFuture<>();
        if(current.pos()!=null)handler.queryBlockEntityTag(current.pos(),pending::complete);
        else {
            if(current.entity().isRemoved())throw new IOException("实体已卸载，请重新取样");
            handler.queryEntityTag(current.entity().getId(),pending::complete);
        }
        return false;
    }
}
