package studio;

import io.netty.channel.embedded.EmbeddedChannel;
import io.netty.channel.*;
import io.netty.buffer.Unpooled;
import net.minecraft.network.FriendlyByteBuf;
import net.minecraft.network.protocol.common.CommonPacketTypes;
import net.minecraft.network.protocol.game.GameProtocols;
import net.minecraft.nbt.CompoundTag;
import java.util.ArrayList;
import java.nio.charset.StandardCharsets;

public class SessionCheck {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    static FriendlyByteBuf take(EmbeddedChannel ch,int id,String name){
        FriendlyByteBuf buf=ch.readOutbound();
        check(buf.readVarInt()==id && buf.readIdentifier().toString().equals(name));
        return buf;
    }
    public static void main(String[] args)throws Exception {
        net.minecraft.SharedConstants.tryDetectVersion();
        net.minecraft.server.Bootstrap.bootStrap();
        int in=ServuxSession.id(GameProtocols.CLIENTBOUND_TEMPLATE,CommonPacketTypes.CLIENTBOUND_CUSTOM_PAYLOAD);
        int out=ServuxSession.id(GameProtocols.SERVERBOUND_TEMPLATE,CommonPacketTypes.SERVERBOUND_CUSTOM_PAYLOAD);
        var got=new ArrayList<Protocol>();
        var ch=new EmbeddedChannel();
        ch.pipeline().addLast("decoder",new ChannelInboundHandlerAdapter()).addLast("encoder",new ChannelOutboundHandlerAdapter());
        var session=new ServuxSession(ch,in,out,got::add,e->{throw new AssertionError(e);});
        var adv=take(ch,out,"minecraft:register");
        check(adv.toString(StandardCharsets.UTF_8).equals("servux:litematics"));
        adv.release();
        var meta=take(ch,out,"servux:litematics");
        check(meta.readVarInt()==2 && meta.readNbt().getIntOr("version",0)==2);
        meta.release();
        CompoundTag tag=new CompoundTag();tag.putInt("version",2);
        for(int i=0;i<3;i++){
            if(i==2)session.close();
            var data=new FriendlyByteBuf(Unpooled.buffer());
            data.writeVarInt(in);
            data.writeUtf(i==0?"minecraft:brand":"servux:litematics");
            data.writeVarInt(1);data.writeNbt(tag);
            ch.writeInbound(data);
            check(ch.readInbound()==data && data.readerIndex()==0 && got.size()==Math.min(i,1));
            data.release();
        }
        check(ch.pipeline().context(session)==null);
        var bye=take(ch,out,"servux:litematics");
        check(bye.readVarInt()==8);bye.release();
        take(ch,out,"minecraft:unregister").release();
        ch.finishAndReleaseAll();
        System.out.println("26.4.1 packet ids "+in+"/"+out+" and subscription lifecycle OK");
    }
}
