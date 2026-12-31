package io.litematica.restorer;

import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.drawable.ColorDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Looper;
import android.provider.DocumentsContract;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebView;
import android.widget.Button;
import java.io.File;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.AbstractExecutorService;
import java.util.concurrent.TimeUnit;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.Shadows;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import org.robolectric.annotation.LooperMode;
import org.robolectric.shadows.ShadowWebView;
import static org.junit.Assert.*;

/** Launch production Activity classes with the signed package's resources.
 * android/check.py tests the real Python asset separately. Do not start JNI here.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = {26, 30, 35})
@GraphicsMode(GraphicsMode.Mode.LEGACY)
@LooperMode(LooperMode.Mode.PAUSED)
public class LaunchTest {
    @Test public void cancelReadPrompt() throws Exception {
        ActivityController<MainActivity> ctrl = Robolectric.buildActivity(MainActivity.class);
        MainActivity activity = ctrl.get();
        Field worker = MainActivity.class.getDeclaredField("worker");
        worker.setAccessible(true);
        worker.set(activity, new PausedWorker());
        ctrl.create().start().resume().visible();
        render();
        try {
            Field field = LauncherAccess.class.getDeclaredField("prompt");
            field.setAccessible(true);
            for (int i = 0; i < 2; i++) {
                int request = 812 + i;
                activity.access.list(request, i, true);
                render();
                android.app.AlertDialog prompt = (android.app.AlertDialog) field.get(activity.access);
                assertTrue(prompt.isShowing());
                activity.phone.cancelRead(request - 1);
                render();
                assertTrue(prompt.isShowing());
                activity.phone.cancelRead(request);
                render();
                assertFalse(prompt.isShowing());
                assertNull(field.get(activity.access));
            }
        } finally {
            ctrl.pause().stop().destroy();
        }
    }

    @Test public void launcherDocuments() {
        String external = "com.android.externalstorage.documents";
        String downloads = "com.android.providers.downloads.documents";
        String root = Environment.getExternalStorageDirectory().getAbsolutePath();
        for (String base : Launchers.BASE) for (String pkg : new String[]{base,base+".debug"}) {
            String other = base.equals(Launchers.BASE[0]) ? Launchers.BASE[1] : Launchers.BASE[0];
            String provider = pkg + ".document.provider";
            String docs = pkg + "/android_data/files/.minecraft";
            String jar = "/我的版本/Restorer-Agent_2.jar";
            String files = "Android/data/" + pkg + "/files/.minecraft";
            assertEquals(DocumentsContract.buildDocumentUri(provider, docs),
                         LauncherDocuments.initial(pkg, false));
            assertEquals(DocumentsContract.buildDocumentUri(provider, docs + "/saves"),
                         LauncherDocuments.initial(pkg, true));
            Uri selected = DocumentsContract.buildDocumentUri(provider, docs + jar);
            assertEquals(root + "/" + files + jar, LauncherDocuments.jarPath(selected, pkg));
            assertNull(LauncherDocuments.jarPath(selected, other));
            assertNull(LauncherDocuments.jarPath(selected.buildUpon().fragment("extra").build(), pkg));
            assertNull(LauncherDocuments.jarPath(selected.buildUpon().appendPath("bad.jar").build(), pkg));
            assertNull(LauncherDocuments.jarPath(DocumentsContract.buildDocumentUri(
                    other + ".document.provider", docs + jar), pkg));
            assertNull(LauncherDocuments.jarPath(DocumentsContract.buildDocumentUri(
                    provider, pkg + "/data/files/a.jar"), pkg));
            Uri primary = DocumentsContract.buildDocumentUri(external, "primary:" + files + jar);
            assertEquals(root + "/" + files + jar, LauncherDocuments.jarPath(primary,pkg));
            assertNull(LauncherDocuments.jarPath(primary, other));
            assertEquals(root + "/Download/Studio.JAR", LauncherDocuments.jarPath(
                    DocumentsContract.buildDocumentUri(external,"primary:Download/Studio.JAR"),pkg));
            assertEquals(root + "/Download/Studio.jar", LauncherDocuments.jarPath(
                    DocumentsContract.buildDocumentUri(downloads,"raw:" + root + "/Download/Studio.jar"),pkg));
            assertNull(LauncherDocuments.jarPath(DocumentsContract.buildDocumentUri(downloads,"msf:777"),pkg));
            assertNull(LauncherDocuments.jarPath(DocumentsContract.buildDocumentUri(
                    downloads,"raw:" + root + "/Documents/fake.jar"),pkg));
            assertNull(LauncherDocuments.jarPath(DocumentsContract.buildDocumentUri(
                    external, "other:Download/Studio.jar"),pkg));
            for (String invalid : new String[]{"a.jar (1)","a b.jar","a=b.jar","q\".jar","q'.jar",
                    "../test.jar","./test.jar","a//test.jar","a\\test.jar","x.jar.zip","x.jar/","x%2Fa.jar",
                    "a\n.jar","中文　目录/test.jar","a;b.jar","x.jar#arg","a.jar?arg",".jar"}) {
                assertNull(invalid, LauncherDocuments.jarPath(DocumentsContract.buildDocumentUri(
                        provider, docs + "/" + invalid),pkg));
            }
        }
        assertNull(LauncherDocuments.initial("com.example",false));
        assertNull(LauncherDocuments.jarPath(null,Launchers.BASE[0]));
        assertNull(LauncherDocuments.jarPath(Uri.parse("file:///sdcard/a.jar"),Launchers.BASE[0]));
    }

    @Test @Config(qualifiers = "w320dp-h560dp")
    public void terminalExit() throws Exception {
        File oldRoot = Embedded.root, oldWork = Embedded.work;
        String oldAbi = Embedded.abi;
        try {
            Embedded.root = Embedded.work = new File(System.getProperty("java.io.tmpdir"));
            Embedded.abi = "arm64-v8a";
            for (int action = 0; action < 3; action++) {
                ActivityController<TermuxActivity> ctrl = Robolectric.buildActivity(TermuxActivity.class);
                TermuxActivity activity = ctrl.create().get();
                // Keep the real controls, focus and key handling. Detach only
                // the PTY before the first layout can spawn a native process.
                Field terminal = TermuxActivity.class.getDeclaredField("view");
                terminal.setAccessible(true);
                com.termux.view.TerminalView view = (com.termux.view.TerminalView) terminal.get(activity);
                assertNotNull(view.getCurrentSession());
                assertTrue(view.attachSession(null));
                ctrl.start().resume().visible();
                render();
                View content = activity.findViewById(android.R.id.content);
                ArrayList<View> matches = new ArrayList<>();
                content.findViewsWithText(matches, "返回工作台", View.FIND_VIEWS_WITH_CONTENT_DESCRIPTION);
                assertEquals(1, matches.size());
                View up = matches.get(0);
                assertTrue(up.isShown() && up.isClickable());
                android.widget.ImageView arrow = (android.widget.ImageView)
                        ((android.view.ViewGroup) up).getChildAt(0);
                assertNotNull("Missing toolbar navigation icon", arrow.getDrawable());
                Rect visible = new Rect();
                assertTrue(up.getLocalVisibleRect(visible));
                int touch = Math.round(48 * activity.getResources().getDisplayMetrics().density);
                assertTrue(visible.height() >= touch && visible.width() >= touch);
                matches.clear();
                content.findViewsWithText(matches, "检测 Java", View.FIND_VIEWS_WITH_TEXT);
                assertEquals(1, matches.size());
                assertTrue(matches.get(0).performClick());
                assertFalse(activity.isFinishing());
                if (action == 0) {
                    assertTrue(up.performClick());
                } else if (action == 1) {
                    KeyEvent canceled = new KeyEvent(0, 0, KeyEvent.ACTION_UP, KeyEvent.KEYCODE_BACK,
                            0, 0, 0, 0, KeyEvent.FLAG_CANCELED);
                    assertTrue(activity.dispatchKeyEvent(canceled));
                    assertFalse(activity.isFinishing());
                    assertTrue(activity.dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_BACK)));
                    assertFalse(activity.isFinishing());
                    assertTrue(activity.dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_BACK)));
                } else {
                    activity.onBackPressed();
                }
                assertTrue(activity.isFinishing());
                assertNull(Shadows.shadowOf(activity).getNextStartedActivity());
                ctrl.pause().stop().destroy();
            }
        } finally {
            Embedded.root = oldRoot; Embedded.work = oldWork; Embedded.abi = oldAbi;
        }
    }

    static final class PausedWorker extends AbstractExecutorService {
        private final List<Runnable> jobs = new ArrayList<>();
        private boolean stopped;
        public void execute(Runnable task) { jobs.add(task); }
        public void shutdown() { stopped = true; }
        public List<Runnable> shutdownNow() { shutdown(); return jobs; }
        public boolean isShutdown() { return stopped; }
        public boolean isTerminated() { return stopped; }
        public boolean awaitTermination(long timeout, TimeUnit unit) { return stopped; }
    }

    static void render() {
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(48));
    }

    private static ShadowWebView checkPage(MainActivity activity, String address) {
        assertNotNull(activity.web);
        assertTrue(activity.web.isAttachedToWindow());
        ShadowWebView page = Shadows.shadowOf(activity.web);
        assertEquals(address, page.getLastLoadedUrl());
        assertEquals("synthetic", page.getLastAdditionalHttpHeaders().get("X-Restorer-Token"));
        assertSame(activity.phone, page.getJavascriptInterface("StudioPhone"));
        return page;
    }

    private static void reconnect(MainActivity activity, String address, PausedWorker worker) {
        WebView active = activity.web;
        ShadowWebView previous = checkPage(activity, address);
        // didCrash=true exercises offline(active, false), with no automatic retry.
        assertTrue(previous.getWebViewClient().onRenderProcessGone(active, new RenderProcessGoneDetail() {
            @Override public boolean didCrash() { return true; }
            @Override public int rendererPriorityAtExit() { return WebView.RENDERER_PRIORITY_BOUND; }
        }));
        render();
        assertTrue(previous.wasDestroyCalled());
        assertNull(activity.web);

        ArrayList<View> matches = new ArrayList<>();
        activity.root.findViewsWithText(matches, "重新连接", View.FIND_VIEWS_WITH_TEXT);
        matches.removeIf(node -> !(node instanceof Button));
        assertEquals("Expected one reconnect action", 1, matches.size());
        Button retry = (Button) matches.get(0);
        assertEquals("重新连接", retry.getText().toString());
        assertTrue(retry.isShown() && retry.isEnabled() && retry.isClickable());
        assertTrue("Retry button collapsed", retry.getWidth() > 0 && retry.getHeight() > 0);
        // performClick alone can pass for an offscreen button. Require a real
        // visible hit area, allowing a scroll parent to reveal it first.
        retry.requestRectangleOnScreen(new Rect(0, 0, retry.getWidth(), retry.getHeight()), true);
        render();
        Rect visible = new Rect();
        assertTrue("Retry button is outside the window", retry.getLocalVisibleRect(visible));
        assertTrue("Retry button center is clipped", visible.contains(retry.getWidth() / 2, retry.getHeight() / 2));
        assertTrue(retry.performClick());
        render();
        assertFalse(retry.isAttachedToWindow());
        assertNotSame(active, activity.web);
        checkPage(activity, address);
        assertEquals("Reconnect must not restart the backend", 1, worker.jobs.size());
    }

    private void launch(boolean systemDark, String override) throws Exception {
        Bundle state = null;
        for (int pass = 0; pass < 2; pass++) {
            ActivityController<MainActivity> ctrl = Robolectric.buildActivity(MainActivity.class);
            MainActivity activity = ctrl.get();
            PausedWorker paused = new PausedWorker();
            Field worker = MainActivity.class.getDeclaredField("worker");
            worker.setAccessible(true);
            worker.set(activity, paused);

            File settings = new File(activity.getFilesDir(), "studio/appearance.json");
            settings.getParentFile().mkdirs();
            if (override == null) Files.deleteIfExists(settings.toPath());
            else Files.write(settings.toPath(), ("{\"mode\":\"" + override + "\"}").getBytes(StandardCharsets.UTF_8));

            assertEquals(systemDark, activity.phone.night());
            String label = activity.getApplicationInfo().loadLabel(activity.getPackageManager()).toString();
            assertEquals("Restorer Studio", label);
            assertEquals("io.litematica.restorer.studio.mobile", activity.getPackageName());
            if (state == null) ctrl.create().start().resume().visible();
            else ctrl.create(state).start().restoreInstanceState(state).resume().visible();
            render();
            assertTrue(activity.root.isAttachedToWindow());
            assertEquals(1, paused.jobs.size());
            assertEquals(label, activity.notice.getText().toString().split("\\n")[0]);
            assertEquals(override == null ? systemDark : "dark".equals(override), activity.darkAtStart());

            for (boolean dark : new boolean[]{true, false}) {
                String color = dark ? "#151B20" : "#F2F5EF";
                activity.phone.bars(dark, color);
                render();
                assertEquals(Color.parseColor(color), ((ColorDrawable) activity.root.getBackground()).getColor());
                int appearance = Build.VERSION.SDK_INT >= 30
                        ? activity.root.getWindowInsetsController().getSystemBarsAppearance()
                        : activity.getWindow().getDecorView().getSystemUiVisibility();
                int mask = Build.VERSION.SDK_INT >= 30 ? 24 : 8208;
                assertEquals(dark ? 0 : mask, appearance & mask);
            }

            String address = "http://127.0.0.1:12123/";
            activity.show(address, "synthetic");
            render();
            reconnect(activity, address, paused);
            ShadowWebView view = Shadows.shadowOf(activity.web);

            state = new Bundle();
            ctrl.pause().saveInstanceState(state).stop().destroy();
            render();
            assertTrue(view.wasDestroyCalled());
            assertTrue(paused.isShutdown());
        }
    }

    @Test public void localLoginRoundTrip() throws Exception {
        // AndroidKeyStore itself requires a device. Exercise the exact record
        // format and authenticated cipher on the host with a disposable key.
        javax.crypto.KeyGenerator gen = javax.crypto.KeyGenerator.getInstance("AES");
        gen.init(256);
        javax.crypto.SecretKey key = gen.generateKey();
        byte[] sample = "non-secret test profile".getBytes(StandardCharsets.UTF_8);
        byte[] encrypted = LoginVault.transformBytes(sample, true, key);
        assertArrayEquals(sample, LoginVault.transformBytes(encrypted, false, key));
        assertFalse(java.util.Arrays.equals(encrypted, LoginVault.transformBytes(sample, true, key)));
        encrypted[encrypted.length - 1] ^= 1;
        try {
            LoginVault.transformBytes(encrypted, false, key);
            fail("Corrupt profile was accepted");
        } catch (java.security.GeneralSecurityException expected) { }
    }

    @Test @Config(qualifiers = "night") public void dark() throws Exception { launch(true, null); }
    @Test @Config(qualifiers = "notnight") public void light() throws Exception { launch(false, null); }
    @Test @Config(qualifiers = "notnight") public void savedDark() throws Exception { launch(false, "dark"); }
    @Test @Config(qualifiers = "night") public void savedLight() throws Exception { launch(true, "light"); }
}
