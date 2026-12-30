package io.litematica.restorer;

import android.app.*;
import android.app.usage.*;
import android.content.*;
import android.content.pm.*;
import android.os.*;
import org.json.*;
import java.util.*;

final class Launchers {
    final Context app;
    static final String[] LABEL={"FCL","ZL2"};
    static final String[] BASE={"com.tungsten.fcl","com.movtery.zalithlauncher.v2"};
    Launchers(Context context){app=context.getApplicationContext();}
    boolean usage(){
        try{
            AppOpsManager m=app.getSystemService(AppOpsManager.class);
            return m.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS,android.os.Process.myUid(),app.getPackageName())==AppOpsManager.MODE_ALLOWED;
        }catch(Exception e){return false;}
    }
    String installed(int i){
        for(String p:new String[]{BASE[i],BASE[i]+".debug"}){
            try{app.getPackageManager().getPackageInfo(p,0);return p;}
            catch(Exception ignored){}
        }
        return BASE[i];
    }
    Intent launch(int i){
        if(i<0||i>1)return null;
        return app.getPackageManager().getLaunchIntentForPackage(installed(i));
    }
    String inspect(){
        try{
            JSONArray devices=new JSONArray();
            boolean granted=usage();
            long now=System.currentTimeMillis();
            String[] pkgs={installed(0),installed(1)};
            long[] seen={0,0}, game={0,0};
            if(granted){
                try{
                    UsageEvents events=app.getSystemService(UsageStatsManager.class).queryEvents(now-6*3600000L,now);
                    UsageEvents.Event e=new UsageEvents.Event();
                    while(events!=null && events.hasNextEvent() && events.getNextEvent(e)){
                        int j=pkgs[0].equals(e.getPackageName())?0:pkgs[1].equals(e.getPackageName())?1:-1;
                        if(j<0)continue;
                        String cls=e.getClassName();
                        if(e.getEventType()==UsageEvents.Event.MOVE_TO_FOREGROUND){
                            seen[j]=e.getTimeStamp();
                            if(cls!=null && cls.endsWith(j==0?".JVMActivity":".VMActivity"))game[j]=e.getTimeStamp();
                        } else if(e.getEventType()==19 && cls!=null && cls.endsWith(".GameService")) {
                            game[j]=e.getTimeStamp();
                        }
                    }
                }catch(Exception ignored){}
            }
            List<ActivityManager.RunningAppProcessInfo> processes=null;
            try{processes=app.getSystemService(ActivityManager.class).getRunningAppProcesses();}catch(Exception ignored){}
            for(int i=0;i<2;i++){
                String p=pkgs[i];
                JSONObject row=new JSONObject().put("name",LABEL[i]).put("pkg",p)
                    .put("game",game[i]).put("seen",seen[i]).put("installed",false);
                try{
                    PackageInfo info=app.getPackageManager().getPackageInfo(p,0);
                    row.put("installed",true).put("version",info.versionName);
                }catch(Exception ignored){}
                if(processes!=null)for(ActivityManager.RunningAppProcessInfo r:processes){
                    if(p.equals(r.processName))row.put("mainPid",r.pid);
                    if((p+":game").equals(r.processName))row.put("gamePid",r.pid);
                }
                devices.put(row);
            }
            return new JSONObject().put("usage",granted).put("devices",devices).toString();
        }catch(Exception e){return "{}";}
    }
}
