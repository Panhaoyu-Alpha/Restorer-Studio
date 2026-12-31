package io.litematica.restorer;

import android.os.Binder;
import android.os.IBinder;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import android.os.RemoteException;
import java.io.*;
import java.util.concurrent.atomic.AtomicBoolean;

/** Non-exported Shizuku UserService. Only a launcher number, world ID and bounds
 * cross this interface. The separate root entry point uses exactly the same reader. */
public final class WorldService extends Binder {
    static final String NAME = "io.litematica.restorer.WorldService";
    static final int READ = IBinder.FIRST_CALL_TRANSACTION;
    static final int MAGIC = 0x52535731;
    private final AtomicBoolean busy = new AtomicBoolean();

    public WorldService(){attachInterface(null, NAME);}

    @Override protected boolean onTransact(int code, Parcel data, Parcel reply, int flags)
            throws RemoteException {
        if(code==16777115){System.exit(0);return true;}
        if(code!=READ)return super.onTransact(code,data,reply,flags);
        data.enforceInterface(NAME);
        final int user=Binder.getCallingUid()/100000;
        final int app=data.readInt();
        final String id=data.readString();
        final int ax=data.readInt(),az=data.readInt(),bx=data.readInt(),bz=data.readInt();
        final ParcelFileDescriptor sink=ParcelFileDescriptor.CREATOR.createFromParcel(data);
        if(!busy.compareAndSet(false,true)){
            try{sink.close();}catch(IOException ignored){}
            throw new IllegalStateException("busy");
        }
        new Thread(()->{
            try(OutputStream out=new ParcelFileDescriptor.AutoCloseOutputStream(sink)){
                stream(out,user,app,id,ax,az,bx,bz);
            }catch(Exception ignored){}finally{busy.set(false);}
        },"read-world").start();
        reply.writeNoException();
        return true;
    }

    private static void stream(OutputStream out,int user,int app,String id,
                               int ax,int az,int bx,int bz)throws IOException{
        if(user<0||user>9999||app<0||app>3||id==null||!id.matches("(?:[0-9a-f]{64})?"))
            throw new IOException("Invalid request");
        DataOutputStream dst=new DataOutputStream(new BufferedOutputStream(out,65536));
        dst.writeInt(MAGIC);
        WorldReader.serve(user,app,id,ax,az,bx,bz,dst);
        dst.writeInt(MAGIC);
        dst.flush();
    }

    // Only invoked by an explicit root read. No command or file name is accepted.
    public static void main(String[] args){
        try{
            if(android.os.Process.myUid()!=0)throw new IOException();
            DataInputStream input=new DataInputStream(System.in);
            stream(System.out,input.readInt(),input.readInt(),input.readUTF(),
                   input.readInt(),input.readInt(),input.readInt(),input.readInt());
        }catch(Exception e){System.exit(1);}
    }
}
