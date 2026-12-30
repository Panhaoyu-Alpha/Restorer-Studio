package io.litematica.restorer;

import android.app.Activity;
import android.os.Bundle;
import android.graphics.*;
import android.content.*;
import android.view.*;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;
import java.util.*;
import com.termux.terminal.*;
import com.termux.view.*;

public final class TermuxActivity extends Activity implements TerminalViewClient, TerminalSessionClient {
    private TerminalView view;
    private TerminalSession session;
    int size;
    public void onCreate(Bundle state){
        super.onCreate(state);
        if(Embedded.root==null){finish();return;}
        LinearLayout panel=new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackgroundColor(Color.BLACK);
        panel.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(0,i.getSystemWindowInsetTop(),0,i.getSystemWindowInsetBottom());return i;});
        Button test=new Button(this);test.setText(Embedded.version()+"  ·  检测 Java");
        test.setOnClickListener(v->{if(session!=null && session.isRunning())session.write("\025java -version\r");});
        panel.addView(test);
        view=new TerminalView(this,null);
        view.setTerminalViewClient(this);
        size=Math.max(14,(int)(14*getResources().getDisplayMetrics().scaledDensity));
        view.setTextSize(size);view.setTypeface(Typeface.MONOSPACE);
        panel.addView(view,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(panel);
        Map<String,String> vars=Embedded.environment(Embedded.work);
        vars.put("TERM","xterm-256color");vars.put("PS1","Restorer $ ");
        ArrayList<String> env=new ArrayList<>();
        for(Map.Entry<String,String> e:vars.entrySet())env.add(e.getKey()+"="+e.getValue());
        session=new TerminalSession("/system/bin/sh",Embedded.work.toString(),new String[]{"sh","-i"},env.toArray(new String[0]),3000,this);
        view.attachSession(session);view.requestFocus();
    }
    public void onDestroy(){if(session!=null)session.finishIfRunning();super.onDestroy();}
    public void onTextChanged(TerminalSession s){view.onScreenUpdated();}
    public void onSessionFinished(TerminalSession s){finish();}
    public void onTitleChanged(TerminalSession s){}
    public void onColorsChanged(TerminalSession s){view.invalidate();}
    public void onBell(TerminalSession s){}
    public void onTerminalCursorStateChange(boolean b){}
    public void setTerminalShellPid(TerminalSession s,int pid){}
    public Integer getTerminalCursorStyle(){return 0;}
    public void onCopyTextToClipboard(TerminalSession s,String text){
        getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Termux",text));
    }
    public void onPasteTextFromClipboard(TerminalSession s){
        ClipData c=getSystemService(ClipboardManager.class).getPrimaryClip();
        if(s!=null && c!=null && c.getItemCount()>0 && s.getEmulator()!=null)s.getEmulator().paste(c.getItemAt(0).coerceToText(this).toString());
    }
    public void onSingleTapUp(MotionEvent e){view.requestFocus();getSystemService(InputMethodManager.class).showSoftInput(view,0);}
    public float onScale(float f){
        if(f>.9f&&f<1.1f)return f;
        size=Math.min(100,Math.max(12,size+(f>1?2:-2)));view.setTextSize(size);return 1;
    }
    public boolean shouldBackButtonBeMappedToEscape(){return false;}
    public boolean shouldEnforceCharBasedInput(){return false;}
    public boolean shouldUseCtrlSpaceWorkaround(){return false;}
    public boolean isTerminalViewSelected(){return true;}
    public void copyModeChanged(boolean b){}
    public boolean onKeyDown(int k,KeyEvent e,TerminalSession s){return false;}
    public boolean onKeyUp(int k,KeyEvent e){return false;}
    public boolean onLongPress(MotionEvent e){return false;}
    public boolean readControlKey(){return false;}
    public boolean readAltKey(){return false;}
    public boolean readShiftKey(){return false;}
    public boolean readFnKey(){return false;}
    public boolean onCodePoint(int k,boolean b,TerminalSession s){return false;}
    public void onEmulatorSet(){}
    public void logError(String t,String m){}
    public void logWarn(String t,String m){}
    public void logInfo(String t,String m){}
    public void logDebug(String t,String m){}
    public void logVerbose(String t,String m){}
    public void logStackTraceWithMessage(String t,String m,Exception e){}
    public void logStackTrace(String t,Exception e){}
}
