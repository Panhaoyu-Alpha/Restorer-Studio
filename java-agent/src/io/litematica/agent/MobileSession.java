package io.litematica.agent;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.security.MessageDigest;

/** Companion for a user-exported, per-launcher agent. No process enumeration or attach. */
final class MobileSession {
    final int port;
    final String key, launcher;
    final Path root;
    final long pid=ProcessHandle.current().pid();

    MobileSession() throws Exception {
        Properties data=new Properties();
        try(InputStream s=MobileSession.class.getResourceAsStream("/lr-mobile.properties")){
            if(s==null)throw new IOException("Missing Android pairing");
            data.load(s);
        }
        launcher=data.getProperty("launcher","");
        port=Integer.parseInt(data.getProperty("port"));
        key=data.getProperty("key","");
        if(!Set.of("FCL","ZL2").contains(launcher)||!key.matches("[0-9a-f]{64}")||port<1024||port>65535)
            throw new IOException("Invalid pairing");
        root=Path.of(System.getProperty("user.home"),".lr-studio","capture-v3",Long.toString(pid));
    }
    String sign(String value)throws Exception{
        Mac mac=Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.US_ASCII),"HmacSHA256"));
        return HexFormat.of().formatHex(mac.doFinal(value.getBytes(StandardCharsets.US_ASCII)));
    }
    static void send(BufferedWriter out,String s)throws IOException{
        out.write(s);out.write('\n');out.flush();
    }
    boolean authenticate(String first,BufferedReader reader,BufferedWriter out)throws Exception{
        if(first==null||!first.matches("MOBILE\\t[0-9a-f]{32}"))return false;
        String nonce=UUID.randomUUID().toString().replace("-","");
        String msg=first.substring(7)+":"+nonce;
        send(out,"PROOF\t"+nonce+"\t"+sign("server:"+msg));
        String reply=RestorerAgent.BridgeInstance.readLineCapped(reader);
        if(reply==null)return false;
        return MessageDigest.isEqual(("AUTH\t"+sign("client:"+msg)).getBytes(StandardCharsets.UTF_8),
            reply.getBytes(StandardCharsets.UTF_8));
    }
    String version(){
        try{
            var m=Class.forName("net.minecraft.SharedConstants").getMethod("getCurrentVersion");
            String v=(String)m.getReturnType().getMethod("id").invoke(m.invoke(null));
            if(v.matches("[a-zA-Z0-9._-]{1,50}"))return v;
        }catch(Exception|LinkageError ignored){}
        return "Minecraft";
    }
    static boolean regular(Path path){return Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS);}
    static void transfer(Path file, BufferedWriter out)throws IOException{
        if(!regular(file)){send(out,"NONE");return;}
        try(InputStream in=Files.newInputStream(file)){
            long size=Files.size(file);
            if(size>67108864)throw new IOException("large file");
            send(out,"DATA\t"+size);
            for(long i=0;i<size;i+=24576)
                send(out,Base64.getEncoder().encodeToString(in.readNBytes((int)Math.min(size-i,24576))));
        }
    }
    static void put(Path file,String payload)throws IOException{
        Path tmp=Files.createTempFile(file.getParent(),"lr-",".tmp");
        try{
            Files.write(tmp,Base64.getDecoder().decode(payload));
            Files.move(tmp,file,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
        }finally{Files.deleteIfExists(tmp);}
    }
    void handle(String[] p,BufferedWriter out)throws Exception{
        if(p.length<2)throw new IOException();
        String op=p[1];
        if(op.equals("ID")){send(out,"ID\t"+pid+"\t"+version()+"\t"+launcher);return;}
        if(!Files.isDirectory(root,LinkOption.NOFOLLOW_LINKS)){send(out,"NONE");return;}
        if(op.equals("STATUS")){
            Path f=root.resolve("status.json");
            if(regular(f)&&Math.abs(System.currentTimeMillis()-Files.getLastModifiedTime(f).toMillis())<8000)
                transfer(f,out);
            else send(out,"NONE");
            return;
        }
        if(op.equals("STOP")){put(root.resolve("stop"),p[2]);send(out,"OK");return;}
        String[] a=p[2].split(":",2);
        if(!a[0].matches("[a-f0-9]{32}"))throw new IOException();
        Path dir=root.resolve(a[0]);
        if(op.equals("JOB")||op.equals("MENU")){
            Files.createDirectory(dir);
            put(root.resolve(op.equals("JOB")?"request.json":"menu.json"),a[1]);
            send(out,"OK");return;
        }
        if(!Files.isDirectory(dir,LinkOption.NOFOLLOW_LINKS)){send(out,"NONE");return;}
        if(op.equals("END")){
            try(var files=Files.list(dir)){
                for(Path item:files.toList())if(regular(item))Files.deleteIfExists(item);
            }
            Files.deleteIfExists(dir);send(out,"OK");return;
        }
        if(op.equals("LIST")){
            try(var files=Files.list(dir)){
                String list=String.join(",",files.map(f->f.getFileName().toString())
                    .filter(MobileSession::allowed).limit(140).sorted().toList());
                send(out,"FILES\t"+list);
            }
            return;
        }
        if(op.equals("READ")&&allowed(a[1])){transfer(dir.resolve(a[1]),out);return;}
        throw new IOException();
    }
    static boolean allowed(String file){
        return file.matches("((done|error|menu-result|progress)[.]json|-?[0-9]{1,8}_-?[0-9]{1,8}[.]nbt)");
    }
}
