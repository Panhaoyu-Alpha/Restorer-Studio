package io.litematica.restorer;

import android.app.*;
import android.content.*;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.os.*;
import android.provider.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import com.chaquo.python.*;
import com.chaquo.python.android.AndroidPlatform;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import org.json.JSONObject;

public final class MainActivity extends Activity {
    static final int OPEN=41,SAVE=42,TREE=43,WORLD_SAVE=44;
    final ExecutorService worker=Executors.newSingleThreadExecutor();
    WebView web;
    TextView notice;
    FrameLayout root;
    File home,pending;
    Launchers devices;
    String origin, localToken, worldJob;
    boolean ready;
    volatile boolean agentReady;
    ValueCallback<Uri[]> picker;
    final Phone phone=new Phone();

    boolean darkAtStart(){
        File preferences=new File(home,"appearance.json");
        if(preferences.isFile() && preferences.length()<1024){
            try{
                String text=new String(java.nio.file.Files.readAllBytes(preferences.toPath()),java.nio.charset.StandardCharsets.UTF_8);
                String mode=new JSONObject(text).optString("mode");
                if("dark".equals(mode))return true;
                if("light".equals(mode))return false;
            }catch(Exception ignored){}
        }
        return phone.night();
    }
    @Override protected void onCreate(Bundle state){
        super.onCreate(state);
        home=new File(getFilesDir(),"studio");
        devices=new Launchers(this);
        root=new FrameLayout(this);
        if(Build.VERSION.SDK_INT>=35)root.setOnApplyWindowInsetsListener((v,x)->{
            v.setPadding(x.getSystemWindowInsetLeft(),x.getSystemWindowInsetTop(),x.getSystemWindowInsetRight(),x.getSystemWindowInsetBottom());return x;});
        notice=new TextView(this); notice.setGravity(Gravity.CENTER);
        notice.setTextSize(18);notice.setTextColor(Color.rgb(23,105,78));
        if(darkAtStart()){
            phone.bars(true,"#151B20");
            notice.setTextColor(Color.rgb(224,234,230));
        }
        notice.setPadding(32,32,32,32);
        notice.setText(getApplicationInfo().loadLabel(getPackageManager())+"  1.0.0\n\n正在启动本地工作台…");
        root.addView(notice);setContentView(root);
        worker.execute(()->{
            try{
                File dir=new File(home,"static");dir.mkdirs();
                for(String name:getAssets().list("studio/static"))copy(getAssets().open("studio/static/"+name),new FileOutputStream(new File(dir,name)),20000000L);
                // Pair exports are optional. A failed extraction must not hide the workbench.
                try{installAgent();agentReady=true;}
                catch(IOException ex){android.util.Log.w("Restorer","Pairing JAR unavailable",ex);}
                try{Embedded.setup(getApplicationContext());}catch(Exception ignored){Embedded.root=null;}
                if(!Python.isStarted())Python.start(new AndroidPlatform(getApplicationContext()));
                String[] boot=Python.getInstance().getModule("mobile").callAttr("start",home.getAbsolutePath()).toString().split("[|]");
                runOnUiThread(()->{if(!isDestroyed())show(boot[0],boot[1]);});
            } catch(Throwable e){runOnUiThread(()->notice.setText("工作台启动失败\n"+e));}
        });
    }
    void installAgent()throws IOException{
        File tmp=File.createTempFile("agent-", ".tmp",home);
        try{
            try(InputStream in=getAssets().open("studio/restorer-agent.jar")){
                copy(in,new FileOutputStream(tmp),5000000L);
            }
            try(java.util.zip.ZipFile jar=new java.util.zip.ZipFile(tmp)){
                for(String entry:new String[]{"META-INF/MANIFEST.MF","io/litematica/agent/RestorerAgent.class",
                                             "studio/Capture.class","studio/early/Capture.class"}){
                    if(jar.getEntry(entry)==null)throw new IOException("缺少配对组件 "+entry);
                }
            }
            if(!tmp.renameTo(new File(home,"restorer-agent.jar")))throw new IOException("无法更新配对组件");
        }finally{tmp.delete();}
    }
    static long copy(InputStream source,OutputStream target,long max)throws IOException{
        try(InputStream in=source;OutputStream out=target){
            if(in==null||out==null)throw new IOException("文件无法打开");
            byte[] buf=new byte[65536];long total=0;
            for(int n;(n=in.read(buf))!=-1;){total+=n;if(total>max)throw new IOException("文件超过容量限制");out.write(buf,0,n);}
            return total;
        }
    }
    void show(String url,String token){
        origin=url;localToken=token;
        web=new WebView(this);
        if(darkAtStart())web.setBackgroundColor(Color.rgb(21,27,32));
        WebSettings s=web.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setSupportMultipleWindows(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.addJavascriptInterface(phone,"StudioPhone");
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){
                return !r.getUrl().toString().startsWith(origin);
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
                if(r.getUrl().toString().startsWith(origin))return null;
                return new WebResourceResponse("text/plain","utf-8",new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onPageFinished(WebView v,String u){ready=true;}
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView v,ValueCallback<Uri[]> cb,FileChooserParams params){
                if(picker!=null)picker.onReceiveValue(null);picker=cb;
                try{startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE),OPEN);}
                catch(Exception e){picker=null;cb.onReceiveValue(null);message("系统没有可用的文件选择器");}
                return true;
            }
        });
        root.removeAllViews();root.addView(web);
        web.loadUrl(url,Collections.singletonMap("X-Restorer-Token",token));
    }
    void message(String s){runOnUiThread(()->Toast.makeText(this,s,Toast.LENGTH_LONG).show());}
    void js(String text){runOnUiThread(()->{if(web!=null&&!isDestroyed())web.evaluateJavascript(text,null);});}
    @Override protected void onResume(){
        super.onResume();
        if(ready)js("window.phoneRefresh && phoneRefresh()");
    }
    @Override public void onBackPressed(){
        if(web==null || !ready){super.onBackPressed();return;}
        web.evaluateJavascript("window.handleStudioBack?.() || false",result->{
            if(!"true".equals(result) && web!=null && !isDestroyed()){
                if(web.canGoBack())web.goBack();else moveTaskToBack(true);
            }
        });
    }
    @Override protected void onDestroy(){
        phone.abort();
        if(web!=null){web.removeJavascriptInterface("StudioPhone");root.removeView(web);web.destroy();web=null;}
        worker.shutdown();super.onDestroy();
    }
    void saveAs(File f,String name){
        runOnUiThread(()->{
            if(pending!=null){message("请先完成上一次保存");return;}
            pending=f;
            try{startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE,name),SAVE);}
            catch(Exception ex){pending=null;message("无法打开保存窗口");}
        });
    }
    @Override protected void onActivityResult(int req,int code,Intent data){
        super.onActivityResult(req,code,data);
        Uri uri=code==RESULT_OK && data!=null?data.getData():null;
        if(uri!=null&&!"content".equals(uri.getScheme()))uri=null;
        final Uri u=uri;
        if(req==WORLD_SAVE && worldJob!=null){
            final String job=worldJob;worldJob=null;
            if(u==null)return;
            message("正在流式保存世界，请保持应用运行");
            worker.execute(()->{
                java.net.HttpURLConnection conn=null;
                try{
                    conn=(java.net.HttpURLConnection)new java.net.URL(origin+"api/site/download?job="+job).openConnection();
                    conn.setInstanceFollowRedirects(false);
                    conn.setConnectTimeout(8000);conn.setReadTimeout(60000);
                    conn.setRequestProperty("X-Restorer-Token",localToken);
                    if(conn.getResponseCode()!=200)throw new IOException("存档已过期");
                    long size=conn.getContentLengthLong();
                    if(size<=0||size>(1536L<<20))throw new IOException("文件长度异常");
                    if(copy(conn.getInputStream(),getContentResolver().openOutputStream(u,"wt"),size)!=size)throw new IOException("保存不完整");
                    message("存档已保存");
                }catch(Exception e){message("保存失败："+e.getMessage());}
                finally{if(conn!=null)conn.disconnect();}
            });
        } else if(req==OPEN && picker!=null){
            picker.onReceiveValue(u==null?null:new Uri[]{u});picker=null;
        } else if(req==SAVE && pending!=null){
            File f=pending;pending=null;
            worker.execute(()->{
                try{
                    if(u==null)return;
                    copy(new FileInputStream(f),getContentResolver().openOutputStream(u,"wt"),300L<<20);
                    message("已保存到选定位置");
                }catch(Exception e){message("保存失败："+e.getMessage());}
                finally{if(f.getParentFile().equals(getCacheDir()))f.delete();}
            });
        } else if(req==TREE && u!=null){
            message("正在导入维度备份…");
            worker.execute(()->{
                try{importWorld(u);js("window.worldReady && worldReady()");}
                catch(Exception e){message("导入失败："+e.getMessage());}
            });
        }
    }
    static void erase(File f){File[] list=f.listFiles();if(list!=null)for(File a:list)erase(a);f.delete();}
    Map<String,String> children(Uri tree,String id)throws IOException{
        Map<String,String> result=new HashMap<>();
        Uri u=DocumentsContract.buildChildDocumentsUriUsingTree(tree,id);
        try(Cursor c=getContentResolver().query(u,new String[]{"_display_name","document_id"},null,null,null)){
            if(c==null)throw new IOException("文件夹不可读");
            while(c.moveToNext())result.put(c.getString(0),c.getString(1));
        }
        return result;
    }
    void importWorld(Uri u)throws Exception{
        File dest=new File(home,"world"), old=new File(home,"world-old");
        if(!dest.exists() && old.exists() && !old.renameTo(dest))throw new IOException("无法恢复上次导入的维度副本");
        File temp=new File(home,"incoming");erase(temp);
        if(!temp.mkdirs())throw new IOException("无法创建导入目录");
        try{
            Map<String,String> dirs=children(u,DocumentsContract.getTreeDocumentId(u));
            long remaining=Math.min(1024L<<20,Math.max(0L,home.getUsableSpace()-(64L<<20)));
            for(String name:new String[]{"region","entities"}){
                if(!dirs.containsKey(name))throw new IOException("请选择同时包含 region 和 entities 的维度文件夹");
                File part=new File(temp,name);part.mkdir();
                for(Map.Entry<String,String> entry:children(u,dirs.get(name)).entrySet()){
                    String n=entry.getKey();
                    if(n==null||!n.matches("[rc][.]-?[0-9]+[.]-?[0-9]+[.]mc[ac]"))continue;
                    Uri src=DocumentsContract.buildDocumentUriUsingTree(u,entry.getValue());
                    try(InputStream in=getContentResolver().openInputStream(src)){
                        remaining-=copy(in,new FileOutputStream(new File(part,n)),remaining);
                    }
                }
            }
            String[] regions=new File(temp,"region").list((dir,name)->name.matches("r[.]-?[0-9]+[.]-?[0-9]+[.]mca"));
            if(regions==null||regions.length==0)throw new IOException("region 中没有可读的 MCA 区域文件");
            erase(old);
            if(dest.exists()&&!dest.renameTo(old))throw new IOException("无法保留原维度副本");
            if(!temp.renameTo(dest)){
                if(old.exists()&&!old.renameTo(dest))throw new IOException("导入失败，原副本已保存在 world-old");
                throw new IOException("无法保存维度副本");
            }
            erase(old);
        }finally{erase(temp);}
    }
    final class Phone {
        @JavascriptInterface public boolean night(){
            return (getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                    == android.content.res.Configuration.UI_MODE_NIGHT_YES;
        }
        @JavascriptInterface public void bars(final boolean dark,final String hex){
            if(hex==null || !hex.matches("#[a-fA-F0-9]{6}"))return;
            runOnUiThread(()->{
                if(isDestroyed())return;
                int color=Color.parseColor(hex);
                root.setBackgroundColor(color);
                if(web!=null)web.setBackgroundColor(color);
                Window w=getWindow();
                w.setStatusBarColor(color);
                w.setNavigationBarColor(color);
                View view=w.getDecorView();
                int mask=View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
                int flags=view.getSystemUiVisibility();
                view.setSystemUiVisibility(dark ? flags & ~mask : flags | mask);
            });
        }
        @JavascriptInterface public String runtime(){return Embedded.version();}
        @JavascriptInterface public void terminal(){
            runOnUiThread(()->{
                if(Embedded.root!=null)startActivity(new Intent(MainActivity.this,TermuxActivity.class));
                else Toast.makeText(MainActivity.this,"检查可用空间后重启 Restorer",Toast.LENGTH_LONG).show();
            });
        }
        OutputStream download;File tmp;long bytes;
        @JavascriptInterface public void refresh(){
            worker.execute(()->js("window.showLaunchers && showLaunchers("+devices.inspect()+")"));
        }
        @JavascriptInterface public void launch(int i){runOnUiThread(()->{
            try{Intent intent=devices.launch(i);if(intent==null)throw new Exception();startActivity(intent);}
            catch(Exception e){message("未找到启动器入口");}
        });}
        @JavascriptInterface public void access(){runOnUiThread(()->{
            try{startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS,Uri.parse("package:"+getPackageName())));}
            catch(Exception e){try{startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS));}catch(Exception ignored){message("请手动打开使用情况访问权限");}}
        });}
        // Android's loopback port changes on each cold start, so origin-scoped
        // Web Storage cannot reliably preserve these non-secret settings.
        private boolean allowedPreference(String key){
            return "studio.v1".equals(key)||"jarFCL".equals(key)||"jarZL2".equals(key)
                ||"restorerPublicAppId".equals(key);
        }
        @JavascriptInterface public String getPreference(String key){
            if(!allowedPreference(key))return null;
            return getSharedPreferences("studio-settings",MODE_PRIVATE).getString(key,null);
        }
        @JavascriptInterface public void setPreference(String key,String value){
            if(!allowedPreference(key)||value==null||value.length()>2048)return;
            getSharedPreferences("studio-settings",MODE_PRIVATE).edit().putString(key,value).apply();
        }
        @JavascriptInterface public boolean agentAvailable(){return agentReady;}
        @JavascriptInterface public void agent(int i){
            if(!agentReady){message("配对组件不可用，请检查存储空间或覆盖安装完整 APK");return;}
            if(i<0||i>1)return;
            worker.execute(()->{
                try{
                    File file=new File(Python.getInstance().getModule("mobile").callAttr("export_agent",Launchers.LABEL[i]).toString());
                    saveAs(file,file.getName());
                }catch(Exception ex){message("导出失败："+ex.getMessage());}
            });
        }
        @JavascriptInterface public void verifyMicrosoft(String route,String code){
            if(code==null || !code.matches("[A-Z0-9-]{6,16}"))return;
            final String url;
            if("link".equals(route))url="https://www.microsoft.com/link?otc="+code;
            else if("live".equals(route))url="https://login.live.com/oauth20_remoteconnect.srf?otc="+code;
            else if("device".equals(route))url="https://www.microsoft.com/devicelogin";
            else return;
            runOnUiThread(()->{
                try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE));}
                catch(Exception e){message("无法打开浏览器，请手动访问页面显示的微软地址");}
            });
        }
        @JavascriptInterface public boolean copyDeviceCode(String code){
            if(code==null||!code.matches("[A-Z0-9-]{6,16}"))return false;
            try{
                ClipData clip=ClipData.newPlainText("Microsoft",code);
                PersistableBundle extras=new PersistableBundle();
                extras.putBoolean("android.content.extra.IS_SENSITIVE",true);
                clip.getDescription().setExtras(extras);
                getSystemService(ClipboardManager.class).setPrimaryClip(clip);
                return true;
            }catch(Exception ex){return false;}
        }
        @JavascriptInterface public void saveWorld(String job){
            if(job==null||!job.matches("[a-f0-9]{32}"))return;
            runOnUiThread(()->{
                if(worldJob!=null)return;
                worldJob=job;
                try{startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/zip").putExtra(Intent.EXTRA_TITLE,"Restorer-world-1.0.0.zip"),WORLD_SAVE);}
                catch(Exception e){worldJob=null;message("无法打开保存窗口");}
            });
        }
        @JavascriptInterface public void world(){runOnUiThread(()->{
            try{startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE),TREE);}
            catch(Exception ex){message("无法打开目录选择器");}
        });}
        @JavascriptInterface public void clipboard(String arg){
            if(!arg.startsWith("-javaagent:")||arg.length()>1000||arg.contains("\n"))return;
            runOnUiThread(()->{getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("JVM",arg));message("已复制 JVM 参数");});
        }
        synchronized void abort(){
            try{if(download!=null)download.close();}catch(IOException ignored){}
            download=null;if(tmp!=null)tmp.delete();tmp=null;
        }
        @JavascriptInterface public synchronized boolean chunk(String data,boolean first){
            try{
                if(first){abort();tmp=File.createTempFile("out-",".bin",getCacheDir());download=new FileOutputStream(tmp);bytes=0;}
                if(data.length()>200000)return false;
                byte[] buf=android.util.Base64.decode(data,android.util.Base64.DEFAULT);
                if((bytes+=buf.length)>(300L<<20))throw new IOException();
                download.write(buf);return true;
            }catch(Exception ex){abort();return false;}
        }
        @JavascriptInterface public synchronized void finishFile(String name){
            try{
                download.close();download=null;
                if(!"RestorerVia.py".equals(name) && !"Restorer.cs".equals(name) && !name.matches(".+[.](nbt|litematic|mcfunction|csv|json|txt|zip)"))throw new IOException();
                saveAs(tmp,new File(name).getName());tmp=null;
            }catch(Exception ex){abort();message("无法导出该文件");}
        }
    }
}
