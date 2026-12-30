package studio;

import io.netty.buffer.ByteBuf;
import io.netty.channel.*;
import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.util.function.Consumer;
import net.minecraft.network.Connection;
import net.minecraft.network.FriendlyByteBuf;
import net.minecraft.network.ProtocolInfo;
import net.minecraft.network.protocol.PacketType;
import net.minecraft.network.protocol.common.CommonPacketTypes;
import net.minecraft.network.protocol.game.GameProtocols;
import net.minecraft.resources.Identifier;

/**
 * One temporary application-layer subscription to the Servux play channel.
 * The game's pipeline keeps ownership of every incoming buffer. Neither connection
 * setup nor the vanilla protocol codecs are changed.
 */
final class ServuxSession extends ChannelInboundHandlerAdapter implements AutoCloseable {
    private static final String NAME="restorer-servux-v2";
    private final Channel channel;
    private final int inbound,outbound;
    private final Consumer<Protocol> sink;
    private final Consumer<String> error;
    private volatile boolean closed;

    static int id(ProtocolInfo.DetailsProvider protocol,PacketType<?> type){
        int[] found={-1};
        protocol.details().listPackets((p,i)->{if(type.equals(p))found[0]=i;});
        if(found[0]<0)throw new IllegalStateException("游戏不支持自定义载荷");
        return found[0];
    }
    static ServuxSession open(Connection connection,Consumer<Protocol> sink,Consumer<String> error) throws Exception{
        Field field=Connection.class.getDeclaredField("channel");
        if(!field.trySetAccessible())throw new IOException("当前运行环境不开放游戏连接");
        Channel channel=(Channel)field.get(connection);
        if(channel==null||!channel.isActive())throw new IOException("游戏连接已断开");
        return new ServuxSession(channel,
            id(GameProtocols.CLIENTBOUND_TEMPLATE,CommonPacketTypes.CLIENTBOUND_CUSTOM_PAYLOAD),
            id(GameProtocols.SERVERBOUND_TEMPLATE,CommonPacketTypes.SERVERBOUND_CUSTOM_PAYLOAD),sink,error);
    }
    ServuxSession(Channel channel,int in,int out,Consumer<Protocol> sink,Consumer<String> error) throws IOException {
        this.channel=channel;this.inbound=in;this.outbound=out;this.sink=sink;this.error=error;
        ChannelPipeline pipeline=channel.pipeline();
        if(pipeline.get(NAME)!=null||pipeline.get("encoder")==null||pipeline.get("decoder")==null)
            throw new IOException("不是可用的原版游戏连接，不能开始 Servux 采集");
        pipeline.addBefore("decoder",NAME,this);
        try {
            advertise(true);
            send(Protocol.register());
        }catch(RuntimeException e){close();throw e;}
    }
    private void advertise(boolean register){
        write(Identifier.fromNamespaceAndPath("minecraft",register?"register":"unregister"),
          b->b.writeBytes(Protocol.ID.id().toString().getBytes(StandardCharsets.UTF_8)));
    }
    private void write(Identifier name,Consumer<FriendlyByteBuf> payload){
        ChannelHandlerContext ctx=channel.pipeline().context("encoder");
        if(ctx==null||!channel.isActive())throw new IllegalStateException("游戏连接已失效");
        FriendlyByteBuf buf=new FriendlyByteBuf(channel.alloc().buffer());
        boolean submitted=false;
        try {
            buf.writeVarInt(outbound);
            buf.writeIdentifier(name);
            payload.accept(buf);
            ChannelFuture result=ctx.writeAndFlush(buf);
            submitted=true;
            result.addListener(f->{if(!f.isSuccess()&&!closed)error.accept("Servux 请求发送失败");});
        } finally {if(!submitted)buf.release();}
    }
    void send(Protocol packet){
        if(closed || (packet.kind()!=2 && packet.kind()!=7 && packet.kind()!=8))
            throw new IllegalStateException("无效的 Servux 采集请求");
        write(Protocol.ID.id(),packet::encode);
    }
    @Override public void channelRead(ChannelHandlerContext ctx,Object message){
        if(!closed && message instanceof ByteBuf data && data.isReadable()){
            try {
                FriendlyByteBuf peek=new FriendlyByteBuf(data.duplicate());
                if(peek.readVarInt()==inbound && Protocol.ID.id().equals(peek.readIdentifier())){
                    if(peek.readableBytes()>1048608)throw new IOException("分片过大");
                    Protocol p=Protocol.decode(peek);
                    if(p.kind()==1||p.kind()==11)sink.accept(p);
                }
            }catch(Exception e){error.accept("Servux 回包无法解析");}
        }
        ctx.fireChannelRead(message);
    }
    @Override public void close(){
        if(closed)return;
        try {
            if(channel.isActive()){
                send(new Protocol(8,Protocol.register().tag(),null,null));
                advertise(false);
            }
        }catch(RuntimeException ignored){} finally{
            closed=true;
            if(channel.pipeline().context(this)!=null)channel.pipeline().remove(this);
        }
    }
}
