package io.litematica.restorer;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.content.*;
import android.content.res.ColorStateList;
import android.content.res.TypedArray;
import android.text.TextUtils;
import android.view.*;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;
import java.util.*;
import com.termux.terminal.*;
import com.termux.view.*;

public final class TermuxActivity extends Activity implements TerminalViewClient, TerminalSessionClient {
    private static final int SURFACE=0xff192124, INK=0xffe0e9e7;
    private TerminalView view;
    private TerminalSession session;
    int size;
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}

    private RippleDrawable pill(int color){
        GradientDrawable shape=new GradientDrawable();
        shape.setColor(color);shape.setCornerRadius(dp(28));
        return new RippleDrawable(ColorStateList.valueOf(0x32ffffff),shape,null);
    }
    private TextView label(String text,int sp,int color){
        TextView result=new TextView(this);
        result.setText(text);result.setTextSize(sp);result.setTextColor(color);
        result.setSingleLine();result.setEllipsize(TextUtils.TruncateAt.END);
        return result;
    }
    private View toolbar(){
        LinearLayout bar=new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackgroundColor(SURFACE);
        bar.setPaddingRelative(dp(4),dp(6),dp(12),dp(6));
        bar.setMinimumHeight(dp(64));

        // Keep the navigation target outside the terminal surface and its IME.
        LinearLayout up=new LinearLayout(this);
        up.setGravity(Gravity.CENTER_VERTICAL);up.setMinimumHeight(dp(48));
        up.setBackground(pill(SURFACE));up.setFocusable(true);
        up.setContentDescription("返回工作台");
        up.setOnClickListener(v->leaveTerminal());
        ImageView arrow=new ImageView(this);
        TypedArray icons=obtainStyledAttributes(new int[]{android.R.attr.homeAsUpIndicator});
        try{arrow.setImageDrawable(icons.getDrawable(0));}finally{icons.recycle();}
        arrow.setColorFilter(INK);arrow.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        arrow.setPadding(dp(12),dp(12),dp(12),dp(12));
        up.addView(arrow,dp(48),dp(48));
        LinearLayout labels=new LinearLayout(this);
        labels.setOrientation(LinearLayout.VERTICAL);
        TextView title=label("返回工作台",17,INK);
        title.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));
        labels.addView(title);
        labels.addView(label(Embedded.version(),12,0xffb6c9c5));
        up.addView(labels,new LinearLayout.LayoutParams(0,-2,1));
        bar.addView(up,new LinearLayout.LayoutParams(0,-2,1));

        Button test=new Button(this);
        test.setAllCaps(false);test.setText("检测 Java");test.setTextSize(14);
        test.setStateListAnimator(null);test.setBackground(pill(0xff304d46));
        test.setTextColor(0xffbcece0);test.setSingleLine();
        test.setMinHeight(dp(48));test.setMinWidth(dp(48));test.setMaxWidth(dp(118));
        test.setPadding(dp(14),0,dp(14),0);
        test.setOnClickListener(v->{
            if(session!=null && session.isRunning())session.write("\025java -version\r");
            view.requestFocus();
        });
        bar.addView(test,new LinearLayout.LayoutParams(-2,-2));
        return bar;
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        if(Embedded.root==null){finish();return;}
        getWindow().setStatusBarColor(SURFACE);
        getWindow().setNavigationBarColor(Color.BLACK);
        getWindow().getDecorView().setSystemUiVisibility(0);
        LinearLayout panel=new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackgroundColor(Color.BLACK);
        if(Build.VERSION.SDK_INT>=35)panel.setOnApplyWindowInsetsListener((v,i)->{
            Insets safe=i.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            v.setPadding(safe.left,safe.top,safe.right,safe.bottom);
            return WindowInsets.CONSUMED;
        });
        panel.addView(toolbar(),new LinearLayout.LayoutParams(-1,-2));
        view=new TerminalView(this,null);
        view.setFocusableInTouchMode(true);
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
    private void leaveTerminal(){
        // MainActivity is underneath us. Starting another would lose the open project.
        if(!isFinishing()&&!isDestroyed())finish();
    }
    @Override public boolean dispatchKeyEvent(KeyEvent event){
        // TerminalView consumes some system keys while its emulator initializes.
        // Let the IME handle Back first, keep Escape available for shell programs.
        if(event.getKeyCode()==KeyEvent.KEYCODE_BACK){
            if(event.getAction()==KeyEvent.ACTION_UP&&!event.isCanceled())leaveTerminal();
            return true;
        }
        return super.dispatchKeyEvent(event);
    }
    @Override public void onBackPressed(){leaveTerminal();}
    @Override public void onDestroy(){
        // Before the first terminal measurement the child PID is still zero.
        if(session!=null && session.getPid()>0)session.finishIfRunning();
        super.onDestroy();
    }
    public void onTextChanged(TerminalSession s){view.onScreenUpdated();}
    public void onSessionFinished(TerminalSession s){leaveTerminal();}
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
