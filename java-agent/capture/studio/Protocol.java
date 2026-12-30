package studio;

import net.minecraft.nbt.*;
import net.minecraft.network.FriendlyByteBuf;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.minecraft.resources.Identifier;
import net.minecraft.world.level.ChunkPos;
import java.io.*;
import java.nio.ByteBuffer;

/** The two NBT formats on servux:litematics v2 are intentionally different. */
record Protocol(int kind, CompoundTag tag, ChunkPos chunk, byte[] fragment) implements CustomPacketPayload {
    static final Type<Protocol> ID = new Type<>(Identifier.fromNamespaceAndPath("servux","litematics"));
    static final StreamCodec<FriendlyByteBuf,Protocol> CODEC = CustomPacketPayload.codec(Protocol::encode,Protocol::decode);

    @Override public Type<Protocol> type(){return ID;}

    static Protocol register(){
        CompoundTag t=new CompoundTag();
        t.putInt("version",2);
        return new Protocol(2,t,null,null);
    }
    static Protocol bulk(ChunkPos c,int low,int high){
        CompoundTag t=new CompoundTag();
        t.putString("Task","BulkEntityRequest");
        t.putInt("minY",low);
        t.putInt("maxY",high);
        return new Protocol(7,t,c,null);
    }
    static byte[] zipped(CompoundTag data) throws IOException {
        var out=new ByteArrayOutputStream();
        NbtIo.writeCompressed(data,out);
        return out.toByteArray();
    }
    void encode(FriendlyByteBuf buf){
        buf.writeVarInt(kind);
        if(kind==2){buf.writeNbt(tag);return;}
        if(kind==7)buf.writeChunkPos(chunk);
        try {
            byte[] raw=zipped(tag);
            buf.writeInt(raw.length);
            buf.writeBytes(raw);
        } catch(IOException e){throw new UncheckedIOException(e);}
    }
    static Protocol decode(FriendlyByteBuf buf){
        int kind=buf.readVarInt();
        if(kind==1)return new Protocol(kind,buf.readNbt(),null,null);
        byte[] bytes=new byte[buf.readableBytes()];
        buf.readBytes(bytes);
        return new Protocol(kind,null,null,bytes);
    }

    static final class Parts {
        static final int MAX = 16<<20;
        int size=-1;
        final ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        CompoundTag add(byte[] input) throws IOException {
            int i=0;
            if(size<0){
                size=0;
                int v;
                do{
                    if(i>=input.length || i>=4)throw new IOException("Servux 分片头无效");
                    v=input[i]&255;
                    size|=(v&127)<<(7*i++);
                }while((v&128)!=0);
                if(size<=4 || size>MAX)throw new IOException("Servux 单区块数据超限");
            }
            if(bytes.size()+input.length-i>size)throw new IOException("Servux 分片长度不符");
            bytes.write(input,i,input.length-i);
            if(bytes.size()!=size)return null;
            byte[] all=bytes.toByteArray();
            if(ByteBuffer.wrap(all).getInt()!=size-4)throw new IOException("Servux 压缩数据不完整");
            return NbtIo.readCompressed(new ByteArrayInputStream(all,4,size-4),NbtAccounter.create(64L<<20));
        }
    }
}
