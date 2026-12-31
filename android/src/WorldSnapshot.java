package io.litematica.restorer;

import java.io.*;
import java.util.HashSet;
import java.util.regex.*;

/** Receive a bounded, single-use copy. Only Anvil files for this selection
 * can enter a freshly created private folder. The caller removes incomplete transfers. */
final class WorldSnapshot {
    private static final Pattern ENTRY=Pattern.compile("(region|entities)/([rc])\\.(-?[0-9]{1,8})\\.(-?[0-9]{1,8})\\.(mca|mcc)");
    static void receive(DataInputStream in,File dir,int ax,int az,int bx,int bz,
                        long limit,java.util.concurrent.atomic.AtomicBoolean cancelled)throws IOException{
        if(!dir.mkdirs()||!new File(dir,"region").mkdir()||!new File(dir,"entities").mkdir())
            throw new IOException("无法创建工作目录");
        byte[] buffer=new byte[65536];
        HashSet<String> seen=new HashSet<>();
        boolean terrain=false;
        while(true){
            String path=in.readUTF();
            if(path.isEmpty())break;
            Matcher m=ENTRY.matcher(path);
            if(!m.matches()||!seen.add(path)||seen.size()>1024)throw new IOException("选区文件异常");
            int x=Integer.parseInt(m.group(3)),z=Integer.parseInt(m.group(4));
            boolean region=m.group(2).equals("r");
            int scale=region?512:16;
            if(region!=m.group(5).equals("mca")||
                    x<Math.floorDiv(Math.min(ax,bx),scale)||x>Math.floorDiv(Math.max(ax,bx),scale)||
                    z<Math.floorDiv(Math.min(az,bz),scale)||z>Math.floorDiv(Math.max(az,bz),scale))
                throw new IOException("文件超出选区");
            if(region&&m.group(1).equals("region"))terrain=true;
            long left=in.readLong();
            if(left<0||left>limit)throw new IOException("选区副本过大或本机空间不足");
            limit-=left;
            try(FileOutputStream out=new FileOutputStream(new File(dir,path))){
                while(left>0){
                    if(cancelled.get())throw new InterruptedIOException();
                    int count=in.read(buffer,0,(int)Math.min(buffer.length,left));
                    if(count<=0)throw new EOFException();
                    out.write(buffer,0,count);left-=count;
                }
            }
        }
        if(!terrain)throw new IOException("此选区没有已保存的区块");
    }
}
