package studio;

import fi.dy.masa.servux.network.packet.ServuxLitematicaPacket;
import fi.dy.masa.servux.util.data.tag.CompoundData;
import fi.dy.masa.servux.util.data.tag.util.DataByteBufUtils;
import io.netty.buffer.Unpooled;
import fi.dy.masa.servux.util.data.tag.converter.DataConverterNbt;
import net.minecraft.nbt.*;
import java.nio.file.Path;
import net.minecraft.network.FriendlyByteBuf;
import net.minecraft.world.level.ChunkPos;

/** Run against actual Minecraft and Servux binaries, without a game session. */
public class Interop {
    static FriendlyByteBuf buffer(){return new FriendlyByteBuf(Unpooled.buffer());}
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args) throws Exception {
        FriendlyByteBuf buf=buffer();
        Protocol.CODEC.encode(buf,Protocol.register());
        var a=ServuxLitematicaPacket.fromPacket(buf);
        check(a.getPacketType()==2 && a.getCompound().getIntOrDefault("version",0)==2);
        System.out.println("metadata request OK");
        var meta=new CompoundData();
        meta.putInt("version",2);
        ServuxLitematicaPacket.MetadataResponse(meta).toPacket(buf);
        check(Protocol.CODEC.decode(buf).tag().getIntOr("version",0)==2);
        System.out.println("metadata reply OK");
        Protocol.CODEC.encode(buf,Protocol.bulk(new ChunkPos(-1,4),-35,78));
        var b=ServuxLitematicaPacket.fromPacket(buf);
        check(b.getPacketType()==7 && b.getCompound().getIntOrDefault("minY",0)==-35 &&
            b.getCompound().getStringOrDefault("Task","").equals("BulkEntityRequest"));
        System.out.println("bulk request OK");
        Protocol.CODEC.encode(buf,new Protocol(8, Protocol.register().tag(),null,null));
        check(ServuxLitematicaPacket.fromPacket(buf).getPacketType()==8);
        System.out.println("unregister OK");
        CompoundData reply=new CompoundData();
        reply.putString("Task","BulkEntityReply");reply.putInt("chunkX",-1);reply.putInt("chunkZ",4);
        CompoundTag reference=null;
        if(args.length>0) {
            reference=NbtIo.readCompressed(Path.of(args[0]),NbtAccounter.create(32L<<20));
            reply=DataConverterNbt.fromVanillaCompound(reference);
        }
        var data=DataByteBufUtils.toByteBuf(reply,"");
        var parts=new Protocol.Parts();
        var f=buffer();
        f.writeVarInt(data.readableBytes());f.writeBytes(data,5);
        ServuxLitematicaPacket.ResponseS2CData(f).toPacket(buf);
        var m=Protocol.CODEC.decode(buf);
        check(m.kind()==11 && parts.add(m.fragment())==null);
        ServuxLitematicaPacket.ResponseS2CData(new FriendlyByteBuf(data)).toPacket(buf);
        var assembled=parts.add(Protocol.CODEC.decode(buf).fragment());
        check(assembled.getIntOr("chunkX",0)==-1 && assembled.getStringOr("Task","").equals("BulkEntityReply"));
        if(reference!=null)check(reference.equals(assembled));
        System.out.println("fragmented bulk reply OK");
    }
}
