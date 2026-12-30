import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.level.block.Block;
import net.minecraft.network.ProtocolInfo;
import net.minecraft.network.protocol.game.GameProtocols;
import net.minecraft.network.protocol.configuration.ConfigurationProtocols;
import net.minecraft.network.protocol.login.LoginProtocols;
public class ProtocolList{
 public static void main(String[] args) {
  net.minecraft.SharedConstants.tryDetectVersion();
  net.minecraft.server.Bootstrap.bootStrap();
  for(Block b: BuiltInRegistries.BLOCK) {
    String k=BuiltInRegistries.BLOCK.getKey(b).getPath();
    if ((b.getClass()==Block.class || k.matches(".*_(wool|concrete|planks|terracotta)|stone|cobblestone|dirt|glass|bricks|deepslate_tiles|grass_block|obsidian|.*air")) && b.getStateDefinition().getProperties().isEmpty())
       System.out.println("REG "+k+" "+Block.getId(b.defaultBlockState())+" "+BuiltInRegistries.ITEM.getId(b.asItem()));
  }
  for(ProtocolInfo.DetailsProvider template:new ProtocolInfo.DetailsProvider[]{LoginProtocols.CLIENTBOUND_TEMPLATE,LoginProtocols.SERVERBOUND_TEMPLATE, ConfigurationProtocols.CLIENTBOUND_TEMPLATE,ConfigurationProtocols.SERVERBOUND_TEMPLATE,GameProtocols.CLIENTBOUND_TEMPLATE,GameProtocols.SERVERBOUND_TEMPLATE}){
   var d=template.details();
   d.listPackets((type,i)-> System.out.println("PKT "+d.id()+" "+d.flow()+" "+type.id().getPath()+" "+i));
  }
 }
}
