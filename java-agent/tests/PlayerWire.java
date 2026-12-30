import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;
import net.minecraft.core.*;
import net.minecraft.core.registries.*;
import net.minecraft.network.*;
import net.minecraft.world.item.*;
import net.minecraft.world.level.block.*;
import net.minecraft.world.phys.*;
import net.minecraft.world.InteractionHand;
import net.minecraft.network.protocol.game.*;
import net.minecraft.network.codec.*;
import net.minecraft.resources.Identifier;
import java.util.*;
import io.netty.buffer.Unpooled;
public class PlayerWire {
 static <T> void check(String name,StreamCodec<? super RegistryFriendlyByteBuf,T> codec,T packet){
  var buf=new RegistryFriendlyByteBuf(Unpooled.buffer(),RegistryAccess.fromRegistryOfRegistries(BuiltInRegistries.REGISTRY));
  codec.encode(buf,packet);
  byte[] data=new byte[buf.readableBytes()];buf.readBytes(data);buf.release();
  System.out.println("WIRE "+name+" "+HexFormat.of().formatHex(data));
 }
 public static void main(String[] args) {
  SharedConstants.tryDetectVersion();
  Bootstrap.bootStrap();
  for(Block b:BuiltInRegistries.BLOCK){
   String key=BuiltInRegistries.BLOCK.getKey(b).getPath();
   if((b.getClass()==Block.class ||key.matches(".*_(wool|concrete|planks|terracotta)|stone|cobblestone|dirt|glass|bricks|deepslate_tiles|grass_block|obsidian|.*air")) && b.getStateDefinition().getProperties().isEmpty())
    System.out.println("REG "+key+" "+Block.getId(b.defaultBlockState())+" "+BuiltInRegistries.ITEM.getId(b.asItem()));
  }
  check("hit",ServerboundUseItemOnPacket.STREAM_CODEC,new ServerboundUseItemOnPacket(InteractionHand.MAIN_HAND,new BlockHitResult(new Vec3(.5,65,.5),Direction.UP,new BlockPos(0,64,0),false),7));
  Items.STONE.builtInRegistryHolder().bindComponents(net.minecraft.core.component.DataComponentMap.builder().set(net.minecraft.core.component.DataComponents.MAX_STACK_SIZE,64).build());
  var items=new ArrayList<ItemStack>();
  for(int i=0;i<46;i++)items.add(i==36?new ItemStack(Items.STONE,20):ItemStack.EMPTY);
  check("inventory",ClientboundContainerSetContentPacket.STREAM_CODEC,new ClientboundContainerSetContentPacket(0,1,items,ItemStack.EMPTY));
  check("block",ClientboundBlockUpdatePacket.STREAM_CODEC,new ClientboundBlockUpdatePacket(new BlockPos(0,65,0),Blocks.STONE.defaultBlockState()));
  check("teleport",ClientboundPlayerPositionPacket.STREAM_CODEC,new ClientboundPlayerPositionPacket(11,new net.minecraft.world.entity.PositionMoveRotation(new Vec3(0,64,5),Vec3.ZERO,10,20),Set.of()));
 }
}
