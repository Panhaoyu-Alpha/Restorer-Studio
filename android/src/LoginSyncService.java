package io.litematica.restorer;

import android.app.*;
import android.content.Context;
import android.content.Intent;
import android.os.IBinder;
import android.os.SystemClock;
import android.widget.Toast;
import com.chaquo.python.Python;
import io.litematica.restorer.studio.mobile.R;
import java.util.concurrent.*;

/**
 * Keep the existing profile transfer visible to Android while the user is in
 * the browser. The Python worker owns all network calls, timeouts and secrets.
 * This service only reads a local boolean and never starts or retries a job.
 */
public final class LoginSyncService extends Service {
    private static final String CHANNEL = "login_sync";
    private static final int ID = 71;
    // The direct provider caps codes at 20 min. Allow time for profile fetching.
    private static final long MAX_MS = TimeUnit.MINUTES.toMillis(22);
    private static volatile boolean inBrowser;
    private ScheduledExecutorService monitor;

    static void begin(Context context) {
        inBrowser = true;
        try {
            context.startForegroundService(new Intent(context, LoginSyncService.class));
        } catch (RuntimeException unavailable) {
            inBrowser = false;
            warn(context);
        }
    }

    static void returned() {
        // Avoid racing stopService against a queued startForegroundService.
        inBrowser = false;
    }

    private static void warn(Context context) {
        Toast.makeText(context, "系统限制后台登录，请分屏验证或尽快返回工作台", Toast.LENGTH_LONG).show();
    }

    private boolean pending() {
        try {
            return Python.isStarted() && Python.getInstance().getModule("mobile")
                    .callAttr("authorization_pending").toBoolean();
        } catch (RuntimeException unavailable) {
            return false;
        }
    }

    private Notification notification() {
        NotificationChannel channel = new NotificationChannel(
                CHANNEL, "登录验证", NotificationManager.IMPORTANCE_LOW);
        getSystemService(NotificationManager.class).createNotificationChannel(channel);
        Intent home = new Intent(this, MainActivity.class);
        PendingIntent open = PendingIntent.getActivity(this, 0, home, PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.login_sync)
                .setContentTitle("正在等待微软验证并同步角色")
                .setContentText("验证完成后，点此返回工作台查看进度或取消")
                .setContentIntent(open).setCategory(Notification.CATEGORY_PROGRESS)
                .setOngoing(true).setOnlyAlertOnce(true).build();
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (monitor != null) monitor.shutdownNow();
        try {
            startForeground(ID, notification());
        } catch (RuntimeException restricted) {
            warn(this);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        final long deadline = SystemClock.elapsedRealtime() + MAX_MS;
        monitor = Executors.newSingleThreadScheduledExecutor();
        monitor.scheduleWithFixedDelay(() -> {
            if (!inBrowser || SystemClock.elapsedRealtime() >= deadline || !pending()) {
                stopSelf(startId);
            }
        }, 0, 2, TimeUnit.SECONDS);
        return START_NOT_STICKY;
    }

    @Override public void onTimeout(int startId, int type) { stopSelf(); }
    @Override public IBinder onBind(Intent intent) { return null; }
    @Override public void onDestroy() {
        if (monitor != null) monitor.shutdownNow();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
