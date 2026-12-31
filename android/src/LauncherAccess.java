package io.litematica.restorer;

import android.app.AlertDialog;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.*;
import org.json.*;
import java.io.*;
import java.util.UUID;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import rikka.shizuku.Shizuku;

/** One user-selected launcher at a time. No privileged method accepts a path,
 * credentials, a shell command, a process ID or arbitrary launch parameters. */
final class LauncherAccess {
    private final MainActivity host;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final int permissionCode=8301;
    private Shizuku.OnRequestPermissionResultListener permission;
    private AlertDialog prompt;
    private Job prompting;
    private Job current;
    private int selected=-1;
    private boolean root;
    private final java.util.Set<String> worlds=new java.util.HashSet<>();

    LauncherAccess(MainActivity host){this.host=host;}
    private boolean live(){return !host.isFinishing()&&!host.isDestroyed();}
    private void reply(int request, JSONObject value){
        if(live())host.js("window.launcherReply?.("+request+","+value.toString()+")");
    }
    private void fail(int request, String message){
        try{reply(request,new JSONObject().put("error",message));}catch(JSONException ignored){}
    }
    private void removeListener(){
        if(permission!=null){
            try{Shizuku.removeRequestPermissionResultListener(permission);}catch(Exception|LinkageError ignored){}
            permission=null;
        }
    }
    void close(){
        if(prompt!=null)prompt.dismiss();
        removeListener();
        if(current!=null)current.stop();
        io.shutdownNow();
    }
    void cancel(int request){
        if(prompting!=null&&prompting.request==request){
            prompting.cancelled.set(true);
            if(prompt!=null)prompt.dismiss();
        }
        if(permission!=null&&waitingRequest==request)removeListener();
        if(current!=null&&current.request==request)current.stop();
    }
    void inactive(int request){fail(request,"请返回采集页后重试");}
    void list(int request,int launcher,boolean asRoot){
        if(!live()||launcher<0||launcher>1)return;
        if(current!=null||permission!=null||prompt!=null){fail(request,"请先完成上次读取");return;}
        int app=launcher+(host.devices.installed(launcher).endsWith(".debug")?2:0);
        selected=-1;worlds.clear();
        Job job=new Job(request,app,asRoot,"",0,0,0,0);
        if(asRoot){
            prompting=job;
            prompt=new AlertDialog.Builder(host)
                .setTitle("用 Root 读取 "+Launchers.LABEL[launcher]+" 存档")
                .setMessage("仅查找此启动器的本地世界，采集时复制选区所需的已保存区块。不修改存档或游戏进程。")
                .setPositiveButton("允许读取",(d,w)->begin(job))
                .setNegativeButton("取消",(d,w)->fail(request,"已取消 Root 读取"))
                .setOnCancelListener(d->fail(request,"已取消 Root 读取"))
                .setOnDismissListener(d->{prompt=null;prompting=null;}).show();
            return;
        }
        try{
            if(!Shizuku.pingBinder()||Shizuku.isPreV11()){
                fail(request,"请先启动 Shizuku，或直接选择存档目录。");return;
            }
            if(Shizuku.checkSelfPermission()==PackageManager.PERMISSION_GRANTED){begin(job);return;}
            if(Shizuku.shouldShowRequestPermissionRationale()){
                fail(request,"请在 Shizuku 中允许本应用，或改用存档目录。");return;
            }
            permission=(code,grant)->{
                if(code!=permissionCode)return;
                main.post(()->{
                    if(permission==null||waitingRequest!=job.request)return;
                    removeListener();
                    if(grant==PackageManager.PERMISSION_GRANTED)begin(job);
                    else fail(request,"未授权。可使用下方的存档目录入口。");
                });
            };
            Shizuku.addRequestPermissionResultListener(permission);
            Shizuku.requestPermission(permissionCode);
            main.postDelayed(()->{
                if(permission!=null&&job.request==waitingRequest){
                    removeListener();fail(request,"Shizuku 未响应，请检查服务状态。");
                }
            },45000);
            waitingRequest=request;
        }catch(Exception|LinkageError unavailable){
            removeListener();fail(request,"Shizuku 服务不可用，请检查是否已启动。");
        }
    }
    private int waitingRequest;
    void copy(int request,int launcher,String id,int ax,int az,int bx,int bz){
        if(!live())return;
        if(current!=null||selected<0||launcher!=(selected&1)||!worlds.contains(id)){
            fail(request,"世界选择已失效，请重新读取启动器。");return;
        }
        if((Math.abs((ax>>4)-(bx>>4))+1L)*(Math.abs((az>>4)-(bz>>4))+1L)>128){
            fail(request,"请将选区缩小到 128 个区块以内");return;
        }
        begin(new Job(request,selected,root,id,ax,az,bx,bz));
    }
    private void begin(Job job){
        if(!live()||job.cancelled.get())return;
        if(current!=null){fail(job.request,"已有读取任务");return;}
        current=job;
        io.execute(job);
    }

    static void reap(File dir,String key){
        if(!key.matches("[0-9a-f]{32}"))return;
        new Thread(()->{
            File file=new File(dir,key), expired=new File(dir,"expired-"+key);
            if(file.renameTo(expired))MainActivity.erase(expired);
        },"remove-world-read").start();
    }
    private final class Job implements Runnable,ServiceConnection {
        final int request,app,ax,az,bx,bz;
        final String id;
        final boolean asRoot;
        final AtomicBoolean cancelled=new AtomicBoolean();
        final CountDownLatch ready=new CountDownLatch(1);
        volatile IBinder remote;
        volatile java.lang.Process process;
        volatile Shizuku.UserServiceArgs args;
        volatile InputStream input;
        final Runnable watchdog=this::stop;
        Job(int request,int app,boolean asRoot,String id,int ax,int az,int bx,int bz){
            this.request=request;this.app=app;this.asRoot=asRoot;this.id=id;
            this.ax=ax;this.az=az;this.bx=bx;this.bz=bz;
        }
        @Override public void onServiceConnected(ComponentName name,IBinder binder){
            remote=binder;ready.countDown();
        }
        @Override public void onServiceDisconnected(ComponentName name){remote=null;ready.countDown();}
        private synchronized void unbind(){
            Shizuku.UserServiceArgs a=args;
            args=null;
            if(a!=null)try{Shizuku.unbindUserService(a,this,true);}catch(Exception|LinkageError ignored){}
        }
        void stop(){
            if(!cancelled.compareAndSet(false,true))return;
            ready.countDown();
            // A process pipe can still be blocked in read(). Never wait for it
            // or a synchronous service shutdown on Android's main thread.
            new Thread(()->{
                try{if(process!=null)process.destroyForcibly();}catch(RuntimeException ignored){}
                unbind();
                try{if(input!=null)input.close();}catch(IOException ignored){}
            },"cancel-world-read").start();
        }
        private InputStream shizuku()throws Exception{
            main.post(()->{
                if(!live()||cancelled.get()){ready.countDown();return;}
                try{
                    if(!Shizuku.pingBinder()||Shizuku.checkSelfPermission()!=PackageManager.PERMISSION_GRANTED)
                        throw new SecurityException();
                    args=new Shizuku.UserServiceArgs(new ComponentName(host,WorldService.class))
                        .processNameSuffix("world_reader").daemon(false).debuggable(false).version(1301);
                    Shizuku.bindUserService(args,this);
                }catch(Exception|LinkageError unavailable){ready.countDown();}
            });
            if(!ready.await(20,TimeUnit.SECONDS)||remote==null||cancelled.get())throw new IOException();
            ParcelFileDescriptor[] pipe=ParcelFileDescriptor.createPipe();
            Parcel requestData=Parcel.obtain(),response=Parcel.obtain();
            try{
                requestData.writeInterfaceToken(WorldService.NAME);
                requestData.writeInt(app);requestData.writeString(id);
                requestData.writeInt(ax);requestData.writeInt(az);requestData.writeInt(bx);requestData.writeInt(bz);
                pipe[1].writeToParcel(requestData,0);
                if(!remote.transact(WorldService.READ,requestData,response,0))throw new IOException();
                response.readException();
                return new ParcelFileDescriptor.AutoCloseInputStream(pipe[0]);
            }catch(Exception e){
                pipe[0].close();throw e;
            }finally{requestData.recycle();response.recycle();pipe[1].close();}
        }
        private InputStream superuser()throws IOException{
            // Only the OS-provided, installed package path appears in the fixed
            // command. All parameters go through a typed binary stream.
            String apk=host.getApplicationInfo().sourceDir;
            if(apk==null||!apk.matches("/[A-Za-z0-9._~+/=-]+[.]apk"))throw new IOException();
            process=new ProcessBuilder("su","-c","CLASSPATH='"+apk+
                "' /system/bin/app_process /system/bin io.litematica.restorer.WorldService")
                .redirectError(ProcessBuilder.Redirect.to(new File("/dev/null"))).start();
            try(DataOutputStream out=new DataOutputStream(process.getOutputStream())){
                out.writeInt(android.os.Process.myUid()/100000);out.writeInt(app);out.writeUTF(id);
                out.writeInt(ax);out.writeInt(az);out.writeInt(bx);out.writeInt(bz);
            }
            return process.getInputStream();
        }
        private JSONObject transfer()throws Exception{
            if(cancelled.get())throw new InterruptedIOException();
            input=asRoot?superuser():shizuku();
            File partial=null;
            try(DataInputStream in=new DataInputStream(new BufferedInputStream(input,65536))){
                if(cancelled.get()||in.readInt()!=WorldService.MAGIC)throw new IOException();
                JSONObject result=new JSONObject();
                if(id.isEmpty()){
                    int pid=in.readInt(),n=in.readInt();
                    if(n<0||n>256)throw new IOException();
                    JSONArray rows=new JSONArray();
                    for(int i=0;i<n;i++){
                        String key=in.readUTF(),name=in.readUTF();
                        if(!key.matches("[0-9a-f]{64}"))throw new IOException();
                        rows.put(new JSONObject().put("id",key).put("label",name).put("active",in.readBoolean()));
                    }
                    result.put("pid",pid).put("worlds",rows);
                }else{
                    String key=UUID.randomUUID().toString().replace("-","");
                    File base=new File(host.home,"snapshots");
                    partial=new File(base,"pending-"+key);
                    long cap=Math.min(1L<<30,host.home.getUsableSpace()-(64L<<20));
                    WorldSnapshot.receive(in,partial,ax,az,bx,bz,cap,cancelled);
                    result.put("snapshot",key);
                }
                if(in.readInt()!=WorldService.MAGIC||cancelled.get())throw new IOException();
                if(partial!=null){
                    File dest=new File(partial.getParentFile(),result.getString("snapshot"));
                    if(!partial.renameTo(dest))throw new IOException();
                    partial=null;
                }
                return result;
            }finally{if(partial!=null)MainActivity.erase(partial);}
        }
        @Override public void run(){
            main.postDelayed(watchdog,id.isEmpty()?60000:180000);
            JSONObject result=null;
            try{result=transfer();}
            catch(Exception|LinkageError ignored){}
            finally{
                main.removeCallbacks(watchdog);
                try{if(process!=null)process.destroy();}catch(RuntimeException ignored){}
                unbind();
                final JSONObject value=result;
                main.post(()->{
                    if(current==this)current=null;
                    if(value!=null&&value.has("snapshot")){
                        // The HTTP handler claims a snapshot by renaming it. Reap
                        // unclaimed snapshots after cancellation or a WebView reload.
                        File dir=new File(host.home,"snapshots");
                        String key=value.optString("snapshot");
                        main.postDelayed(()->reap(dir,key),live()&&host.ready&&!cancelled.get()?120000:0);
                    }
                    if(!live())return;
                    if(cancelled.get())fail(request,"读取已取消或超时");
                    else if(value==null)fail(request,id.isEmpty()?
                        (asRoot?"Root":"Shizuku")+" 未能读取存档。请检查授权、启动器目录，或用系统文件选择器。":
                        "选区未能完整读取。请确认区块已保存、空间充足，必要时退出世界后重试。");
                    else{
                        if(id.isEmpty()){
                            selected=app;root=asRoot;
                            JSONArray rows=value.optJSONArray("worlds");
                            for(int i=0;i<rows.length();i++)worlds.add(rows.optJSONObject(i).optString("id"));
                        }
                        reply(request,value);
                    }
                });
            }
        }
    }
}
