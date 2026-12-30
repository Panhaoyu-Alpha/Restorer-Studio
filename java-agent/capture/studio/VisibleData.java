package studio;

import java.io.IOException;
import java.util.*;
import net.minecraft.client.Minecraft;
import net.minecraft.core.BlockPos;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.*;
import net.minecraft.world.inventory.*;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.ChestBlock;
import net.minecraft.world.level.block.DoubleBlockCombiner.BlockType;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.*;

/** Only normal, user-opened menus. Never opens containers or issues server requests. */
final class VisibleData {
    record Snapshot(BlockState state,ListTag items,long time){}
    record MenuInfo(int[] position,int window,String block,int slots){}
    private final Map<BlockPos,Snapshot> inventory=new HashMap<>();
    private BlockPos aim, target;
    private long lastAim,opened;
    private AbstractContainerMenu menu;
    private long bytes;
    static final long TTL=600000;

    void observe(Minecraft mc){
        long now=System.currentTimeMillis();
        var m=mc.player.containerMenu;
        if(m==mc.player.inventoryMenu){
            menu=null;target=null;
            if(mc.hitResult instanceof BlockHitResult hit && hit.getType()==HitResult.Type.BLOCK){
                aim=hit.getBlockPos();lastAim=now;
            }
        }else if(menu!=m){
            menu=m;opened=now;
            target=now-lastAim<1800?aim:null;
            aim=null;
        }
    }
    private static String block(BlockState state){
        return BuiltInRegistries.BLOCK.getKey(state.getBlock()).getPath();
    }
    static int size(String name,AbstractContainerMenu m,boolean pair){
        if(name.equals("chest")||name.equals("trapped_chest")||name.equals("barrel")){
            int rows=pair?6:3;
            return m instanceof ChestMenu chest && chest.getRowCount()==rows?rows*9:0;
        }
        if(name.endsWith("shulker_box") && m instanceof ShulkerBoxMenu)return 27;
        if(name.equals("hopper") && m instanceof HopperMenu)return 5;
        if((name.equals("dispenser")||name.equals("dropper")) && m instanceof DispenserMenu)return 9;
        if(name.equals("brewing_stand") && m instanceof BrewingStandMenu)return 5;
        if(name.equals("furnace") && m instanceof FurnaceMenu ||
           name.equals("smoker") && m instanceof SmokerMenu ||
           name.equals("blast_furnace") && m instanceof BlastFurnaceMenu)return 3;
        return 0;
    }
    static BlockType side(BlockState s){
        return s.getBlock() instanceof ChestBlock?ChestBlock.getBlockType(s):BlockType.SINGLE;
    }
    MenuInfo info(Minecraft mc){
        if(target==null || menu==null || menu!=mc.player.containerMenu ||
           System.currentTimeMillis()-opened<500 || menu.getStateId()<=0 ||
           !menu.getCarried().isEmpty() || !target.closerToCenterThan(mc.player.position(),8))return null;
        var state=mc.level.getBlockState(target);
        int n=size(block(state),menu,side(state)!=BlockType.SINGLE);
        if(n==0 || menu.slots.size()<n)return null;
        return new MenuInfo(new int[]{target.getX(),target.getY(),target.getZ()},menu.containerId,block(state),n);
    }
    static ListTag encode(List<ItemStack> items,int start,int end,HolderLookup.Provider registry){
        ListTag tags=new ListTag();
        var ops=registry.createSerializationContext(NbtOps.INSTANCE);
        for(int i=start;i<end;i++){
            ItemStack stack=items.get(i);
            if(stack.isEmpty())continue;
            CompoundTag t=(CompoundTag)ItemStack.CODEC.encodeStart(ops,stack).getOrThrow();
            t.putByte("Slot",(byte)(i-start));
            tags.add(t);
        }
        return tags;
    }
    int remember(Minecraft mc,MenuInfo expected)throws IOException{
        MenuInfo cur=info(mc);
        if(cur==null || expected==null || cur.window()!=expected.window() ||
           !Arrays.equals(cur.position(),expected.position()) ||
           !cur.block().equals(expected.block()) || cur.slots()!=expected.slots())
            throw new IOException("窗口已变化，请重新瞄准容器、打开并确认位置");
        var state=mc.level.getBlockState(target);
        BlockPos[] positions={target};
        if(cur.slots()==54){
            var other=target.relative(ChestBlock.getConnectedDirection(state));
            var second=mc.level.getBlockState(other);
            if(second.getBlock()!=state.getBlock() || side(second)==side(state) ||
               side(second)==BlockType.SINGLE || !other.relative(ChestBlock.getConnectedDirection(second)).equals(target))
                throw new IOException("双箱连接状态已变化");
            positions=side(state)==BlockType.FIRST?new BlockPos[]{target,other}:new BlockPos[]{other,target};
        }
        List<ItemStack> stacks=new ArrayList<>();
        for(int i=0;i<cur.slots();i++){
            var slot=menu.getSlot(i);
            if(slot.container==mc.player.getInventory())throw new IOException("不能读取玩家物品栏");
            stacks.add(slot.getItem());
        }
        Map<BlockPos,Snapshot> updates=new HashMap<>();
        int count=0;
        long now=System.currentTimeMillis(),total=bytes;
        for(int i=0;i<positions.length;i++){
            ListTag items=encode(stacks,i*27,Math.min((i+1)*27,stacks.size()),mc.level.registryAccess());
            count+=items.size();
            Snapshot previous=inventory.get(positions[i]);
            total+=items.sizeInBytes()-(previous==null?0:previous.items().sizeInBytes());
            updates.put(positions[i],new Snapshot(mc.level.getBlockState(positions[i]),items,now));
        }
        if(total>32L*1024*1024 || inventory.size()+updates.size()>512)throw new IOException("缓存已满，先采集并清空记录");
        inventory.putAll(updates);bytes=total;
        return count;
    }
    void clear(){inventory.clear();bytes=0;}
    int count(){
        long now=System.currentTimeMillis();
        inventory.values().removeIf(s->{
            if(now-s.time()<=TTL)return false;
            bytes-=s.items().sizeInBytes();return true;
        });
        return inventory.size();
    }
    static boolean sameContainer(BlockState a,BlockState b){
        if(a.getBlock()!=b.getBlock() || side(a)!=side(b))return false;
        // Barrels close and furnaces change their lit state during a scan.
        return side(a)==BlockType.SINGLE || ChestBlock.getConnectedDirection(a)==ChestBlock.getConnectedDirection(b);
    }
    CompoundTag tile(Level level,BlockPos p,BlockEntity be){
        CompoundTag t=be.getUpdateTag(level.registryAccess()).copy();
        t.putString("id",BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(be.getType()).toString());
        t.putInt("x",p.getX());t.putInt("y",p.getY());t.putInt("z",p.getZ());
        t.remove("Items");
        Snapshot saved=inventory.get(p);
        if(saved!=null && System.currentTimeMillis()-saved.time()<=TTL && sameContainer(level.getBlockState(p),saved.state()))
            t.put("Items",saved.items().copy());
        return t;
    }
    static void limitEntity(CompoundTag tag){
        Set<String> included=Set.of("id","Pos","Rotation","UUID","CustomName","CustomNameVisible","Pose",
            "Invisible","ShowArms","NoBasePlate","Small","Marker","equipment","Item","item","Facing","facing",
            "variant","Passengers","block_state","transformation","text","block_pos","TileX","TileY","TileZ");
        for(String k:new HashSet<>(tag.keySet()))if(!included.contains(k))tag.remove(k);
        if(tag.get("Passengers") instanceof ListTag riders)
            for(Tag e:riders)if(e instanceof CompoundTag t)limitEntity(t);
    }
}
