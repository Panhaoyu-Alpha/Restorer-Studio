package io.litematica.restorer;

import android.content.Context;
import android.system.Os;
import java.io.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.zip.*;

public final class Embedded {
    static File root,launcher,work;
    static String abi;
    static synchronized void setup(Context c) throws Exception {
        launcher=new File(c.getApplicationInfo().nativeLibraryDir,"librestorerexec.so");
        work=new File(c.getFilesDir(),"terminal");
        work.mkdirs();
        try(RandomAccessFile elf=new RandomAccessFile(launcher,"r")){
            elf.seek(18);
            switch(elf.readUnsignedByte()){
                case 183:abi="arm64-v8a";break;
                case 40:abi="armeabi-v7a";break;
                case 62:abi="x86_64";break;
                case 3:abi="x86";break;
                default:throw new IOException("未知 CPU 架构");
            }
        }
        File dest=new File(c.getFilesDir(),"jre503-"+abi);
        if(!new File(dest,"lib/modules").isFile()){
            File tmp=new File(c.getFilesDir(),"jre-install");
            clear(tmp);
            if(!tmp.mkdirs())throw new IOException("无法创建 Java 目录");
            byte[] data=new byte[65536];
            try(ZipInputStream in=new ZipInputStream(c.getAssets().open("jre/"+abi+".zip"))){
                ZipEntry e;
                while((e=in.getNextEntry())!=null){
                    File f=new File(tmp,e.getName());
                    if(!f.getCanonicalPath().startsWith(tmp.getCanonicalPath()+"/"))throw new IOException("路径异常");
                    f.getParentFile().mkdirs();
                    try(FileOutputStream out=new FileOutputStream(f)){
                        if(!f.setReadOnly())throw new IOException("无法保护运行库");
                        int n;while((n=in.read(data))!=-1)out.write(data,0,n);
                    }
                }
            }
            if(!new File(tmp,"lib/server/libjvm.so").isFile() || !new File(tmp,"lib/modules").isFile())throw new IOException("运行时不完整");
            if(!tmp.renameTo(dest))throw new IOException("无法部署运行时");
        }
        root=dest;
        File bin=new File(root,"bin");bin.mkdirs();
        File java=new File(bin,"java");
        if(!launcher.equals(java.getCanonicalFile())){
            java.delete();
            Os.symlink(launcher.toString(),java.toString());
        }
    }
    private static void clear(File f){
        if(!java.nio.file.Files.isSymbolicLink(f.toPath())){
            File[] entries=f.listFiles();
            if(entries!=null)for(File child:entries)clear(child);
        }
        f.delete();
    }
    public static String version(){
        return root==null?"Java 运行时尚未就绪":("x86".equals(abi)?"OpenJDK 21 兼容模式":"OpenJDK 25")+" · "+abi;
    }
    static Map<String,String> environment(File dir){
        Map<String,String> env=new HashMap<>();
        env.put("JAVA_HOME",root.toString());
        env.put("HOME",dir.toString());
        env.put("TMPDIR",dir.toString());
        env.put("LANG","en_US.UTF-8");
        env.put("PATH",root+"/bin:/system/bin");
        env.put("LD_LIBRARY_PATH",root+"/lib/server:"+root+"/lib");
        return env;
    }
    public static Embedded spawn(String[] args,String cwd)throws IOException{
        if(root==null)throw new IOException("内置运行时不可用，检查存储空间并重启");
        args=args.clone();
        args[0]=launcher.toString();
        ProcessBuilder b=new ProcessBuilder(args).directory(new File(cwd)).redirectErrorStream(true);
        b.environment().putAll(environment(new File(cwd)));
        b.environment().put("VP_RUN_DIR",cwd);
        return new Embedded(b.start());
    }
    private final Process process;
    private final BufferedReader reader;
    private Embedded(Process p){
        process=p;
        reader=new BufferedReader(new InputStreamReader(p.getInputStream(),java.nio.charset.StandardCharsets.UTF_8));
    }
    public String read()throws IOException{return reader.readLine();}
    public synchronized void write(String text)throws IOException{
        process.getOutputStream().write(text.getBytes("UTF-8"));
        process.getOutputStream().flush();
    }
    public boolean alive(){return process.isAlive();}
    public int exitValue(){return process.exitValue();}
    public void stop(){process.destroy();}
    public void kill(){process.destroyForcibly();}
    public boolean waitForMillis(long ms)throws InterruptedException{
        if(ms<0){process.waitFor();return true;}
        return process.waitFor(ms,TimeUnit.MILLISECONDS);
    }
    public void close()throws IOException{
        try{process.getOutputStream().close();}
        finally{reader.close();}
    }
}
