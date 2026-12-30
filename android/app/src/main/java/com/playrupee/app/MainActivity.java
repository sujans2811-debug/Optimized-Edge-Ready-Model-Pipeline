package com.playrupee.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.view.Gravity;
import android.view.View;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Starts llama-server and Playrupee's Python server inside the app, waits until the
 * page answers, then shows it full screen. The first time, it asks for the model file.
 */
public class MainActivity extends Activity {
    private static final String PAGE = "http://127.0.0.1:8000/";
    private static final int PICK_MODEL = 1;
    private static final int INK = 0xFF14284B, PAPER = 0xFFDFE8E3, SHEET = 0xFFF4F8F5;

    // The servers live as long as the app's process, not as long as this screen.
    private static volatile boolean running;
    private static volatile String failure;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private View panel;
    private TextView title, body;
    private ProgressBar bar;
    private Button first, second;
    private WebView web;
    private long loadingSince;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().setStatusBarColor(PAPER);
        getWindow().setNavigationBarColor(SHEET);
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
        buildPanel();
        File model = currentModel();
        if (model == null) askForModel(null);
        else launch(model);
    }

    @Override
    protected void onDestroy() {
        io.shutdownNow();
        if (web != null) web.destroy();
        super.onDestroy();
    }

    // ---------- choosing and copying the model

    private File modelDir() {
        File d = new File(getFilesDir(), "models");
        d.mkdirs();
        return d;
    }

    private File currentModel() {
        File[] found = modelDir().listFiles((d, n) -> n.endsWith(".gguf"));
        return found != null && found.length > 0 ? found[0] : null;
    }

    private void askForModel(String problem) {
        show("Choose the model file",
                (problem == null ? "" : problem + "\n\n")
                        + "Playrupee reads your messages with the fine-tuned model, edge_pipeline-Q4_K_M.gguf. "
                        + "Pick it from your phone, for example from Download/GTA.\n\n"
                        + "It is copied into the app once (about 1 GB). After that you can delete the original.",
                null, "Choose model file", this::pick, null, null);
    }

    private void pick() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        try {
            startActivityForResult(i, PICK_MODEL);
        } catch (ActivityNotFoundException e) {
            body.setText("This phone has no file picker, so the model can't be chosen.");
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == PICK_MODEL && result == RESULT_OK && data != null && data.getData() != null) {
            copyModel(data.getData());
        }
    }

    private void copyModel(Uri uri) {
        show("Copying the model", "Keep Playrupee open until this finishes.", 0, null, null, null, null);
        io.execute(() -> {
            String name = "model.gguf";
            long size = -1;
            try (Cursor c = getContentResolver().query(uri, null, null, null, null)) {
                if (c != null && c.moveToFirst()) {
                    int n = c.getColumnIndex(OpenableColumns.DISPLAY_NAME), s = c.getColumnIndex(OpenableColumns.SIZE);
                    if (n >= 0 && !c.isNull(n)) name = c.getString(n);
                    if (s >= 0 && !c.isNull(s)) size = c.getLong(s);
                }
            } catch (RuntimeException ignored) {
                // The picker gave no name or size. The copy still works.
            }
            name = name.replaceAll("[^A-Za-z0-9._-]", "_");
            if (!name.toLowerCase(Locale.ROOT).endsWith(".gguf")) {
                post(() -> askForModel("That file isn't a .gguf model. Choose edge_pipeline-Q4_K_M.gguf."));
                return;
            }
            if (size > 0 && getFilesDir().getUsableSpace() < size + (64L << 20)) {
                long mb = (size >> 20) + 64;
                post(() -> askForModel("There isn't enough free space. The model needs about " + mb + " MB."));
                return;
            }
            File dir = modelDir(), part = new File(dir, name + ".part");
            try (InputStream in = getContentResolver().openInputStream(uri);
                 OutputStream out = new FileOutputStream(part)) {
                if (in == null) throw new IOException("the file could not be opened");
                byte[] buf = new byte[1 << 20];
                long done = 0;
                int n, shown = -1;
                boolean checked = false;
                while ((n = in.read(buf)) > 0) {
                    if (!checked) {
                        if (n < 4 || buf[0] != 'G' || buf[1] != 'G' || buf[2] != 'U' || buf[3] != 'F') {
                            throw new IOException("NOT_GGUF");
                        }
                        checked = true;
                    }
                    out.write(buf, 0, n);
                    done += n;
                    if (size > 0 && (int) (done * 1000 / size) != shown) {
                        shown = (int) (done * 1000 / size);
                        final int p = shown;
                        final String text = (done >> 20) + " of " + (size >> 20) + " MB. Keep Playrupee open.";
                        post(() -> { bar.setProgress(p); body.setText(text); });
                    }
                }
            } catch (IOException e) {
                part.delete();
                String why = "NOT_GGUF".equals(e.getMessage())
                        ? "That file isn't a GGUF model. Choose edge_pipeline-Q4_K_M.gguf."
                        : "Copying stopped: " + e.getMessage() + ". Try again.";
                post(() -> askForModel(why));
                return;
            }
            File[] old = dir.listFiles();
            if (old != null) for (File f : old) if (!f.equals(part)) f.delete();
            File model = new File(dir, name);
            if (!part.renameTo(model)) {
                post(() -> askForModel("The copied model could not be saved. Try again."));
                return;
            }
            post(() -> launch(model));
        });
    }

    // ---------- starting the servers

    private void launch(File model) {
        if (model == null) {
            askForModel(null);
            return;
        }
        loadingSince = System.currentTimeMillis();
        show("Loading the model", "This takes about 20 seconds.", -1, null, null, null, null);
        if (!running) {
            File app;
            try {
                app = unpackApp();
            } catch (IOException e) {
                failed("The app's files could not be unpacked: " + e.getMessage());
                return;
            }
            running = true;
            failure = null;
            String llama = getApplicationInfo().nativeLibraryDir + "/libllama_server.so";
            String db = new File(getFilesDir(), "playrupee.db").getPath();
            Thread t = new Thread(() -> {
                String why;
                try {
                    why = Python.getInstance().getModule("launcher")
                            .callAttr("run", app.getPath(), model.getPath(), llama, db).toString();
                } catch (Throwable e) {
                    why = String.valueOf(e.getMessage());
                }
                failure = why;
                running = false;
            }, "playrupee");
            t.setDaemon(true);
            t.start();
        }
        waitForPage();
    }

    private void waitForPage() {
        if (isDestroyed()) return;
        io.execute(() -> {
            boolean up = pageAnswers();
            post(() -> {
                if (up) showPage();
                else if (!running && failure != null) failed(failure);
                else {
                    long s = (System.currentTimeMillis() - loadingSince) / 1000;
                    body.setText("This takes about 20 seconds. " + s + " s so far.");
                    ui.postDelayed(this::waitForPage, 700);
                }
            });
        });
    }

    private static boolean pageAnswers() {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(PAGE + "api/setup").openConnection();
            c.setConnectTimeout(1000);
            c.setReadTimeout(3000);
            return c.getResponseCode() == 200;
        } catch (IOException e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private void failed(String why) {
        String log = tail(new File(getFilesDir(), "pyapp/llama-server.log"), 12);
        show("Playrupee could not start",
                why + (log.isEmpty() ? "" : "\n\nLast lines from the model server:\n" + log),
                null, "Try again", () -> launch(currentModel()), "Choose another model file", this::pick);
    }

    /** Copies the Playrupee files out of the APK once per installed version. */
    private File unpackApp() throws IOException {
        File dir = new File(getFilesDir(), "pyapp"), mark = new File(dir, ".installed");
        String stamp;
        try {
            stamp = String.valueOf(getPackageManager().getPackageInfo(getPackageName(), 0).lastUpdateTime);
        } catch (Exception e) {
            stamp = "unknown";
        }
        if (stamp.equals(read(mark))) return dir;
        delete(dir);
        copyAsset("pyapp", dir);
        try (OutputStream out = new FileOutputStream(mark)) {
            out.write(stamp.getBytes(StandardCharsets.UTF_8));
        }
        return dir;
    }

    private void copyAsset(String path, File to) throws IOException {
        String[] kids = getAssets().list(path);
        if (kids == null || kids.length == 0) {
            try (InputStream in = getAssets().open(path); OutputStream out = new FileOutputStream(to)) {
                byte[] buf = new byte[1 << 16];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            }
        } else {
            if (!to.isDirectory() && !to.mkdirs()) throw new IOException("could not create " + to);
            for (String k : kids) copyAsset(path + "/" + k, new File(to, k));
        }
    }

    // ---------- the page

    private void showPage() {
        if (web == null) {
            web = new WebView(this);
            web.setBackgroundColor(PAPER);
            WebSettings s = web.getSettings();
            s.setJavaScriptEnabled(true);
            s.setDomStorageEnabled(true);
            web.setWebViewClient(new WebViewClient() {
                @Override
                public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                    return !request.getUrl().toString().startsWith(PAGE);  // stay on Playrupee
                }
            });
            web.loadUrl(PAGE);
        }
        setContentView(web);
    }

    // ---------- the plain screens shown before the page

    private void buildPanel() {
        int pad = dp(28);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(pad, pad, pad, pad);
        title = text(28, true);
        body = text(17, false);
        body.setTextIsSelectable(true);
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(1000);
        bar.setProgressTintList(ColorStateList.valueOf(INK));
        bar.setIndeterminateTintList(ColorStateList.valueOf(INK));
        first = new Button(this);
        first.setBackgroundTintList(ColorStateList.valueOf(INK));
        first.setTextColor(Color.WHITE);
        second = new Button(this, null, android.R.attr.borderlessButtonStyle);
        second.setTextColor(INK);
        for (Button b : new Button[]{first, second}) {
            b.setAllCaps(false);
            b.setTextSize(17);
        }
        TextView name = text(20, true);
        name.setText("Playrupee");
        box.addView(name, gap(0, 0, 36));
        box.addView(title, gap(0, 0, 12));
        box.addView(body, gap(0, 0, 20));
        box.addView(bar, gap(0, 0, 20));
        box.addView(first, gap(LinearLayout.LayoutParams.WRAP_CONTENT, 0, 4));
        box.addView(second, gap(LinearLayout.LayoutParams.WRAP_CONTENT, 0, 0));
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(PAPER);
        scroll.addView(box);
        panel = scroll;
    }

    private void show(String head, String text, Integer progress,
                      String one, Runnable doOne, String two, Runnable doTwo) {
        title.setText(head);
        body.setText(text);
        if (progress == null) bar.setVisibility(View.GONE);
        else {
            bar.setVisibility(View.VISIBLE);
            bar.setIndeterminate(progress < 0);
            if (progress >= 0) bar.setProgress(progress);
        }
        setButton(first, one, doOne);
        setButton(second, two, doTwo);
        if (panel.getParent() == null) setContentView(panel);
    }

    private static void setButton(Button b, String label, Runnable action) {
        b.setVisibility(label == null ? View.GONE : View.VISIBLE);
        b.setText(label);
        b.setOnClickListener(label == null ? null : v -> action.run());
    }

    private TextView text(int sp, boolean bold) {
        TextView t = new TextView(this);
        t.setTextSize(sp);
        t.setTextColor(INK);
        t.setLineSpacing(0, 1.18f);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private LinearLayout.LayoutParams gap(int width, int top, int bottomDp) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(
                width == 0 ? LinearLayout.LayoutParams.MATCH_PARENT : width, LinearLayout.LayoutParams.WRAP_CONTENT);
        p.setMargins(0, dp(top), 0, dp(bottomDp));
        return p;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private void post(Runnable r) {
        ui.post(() -> {
            if (!isDestroyed()) r.run();
        });
    }

    // ---------- small file helpers

    private static String read(File f) {
        if (!f.isFile()) return null;
        try (InputStream in = new FileInputStream(f)) {
            byte[] b = new byte[(int) Math.min(f.length(), 4096)];
            int n = in.read(b);
            return n <= 0 ? "" : new String(b, 0, n, StandardCharsets.UTF_8);
        } catch (IOException e) {
            return null;
        }
    }

    private static void delete(File f) {
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) delete(k);
        f.delete();
    }

    private static String tail(File f, int lines) {
        if (!f.isFile()) return "";
        ArrayDeque<String> last = new ArrayDeque<>();
        try (BufferedReader r = new BufferedReader(new FileReader(f))) {
            String line;
            while ((line = r.readLine()) != null) {
                last.add(line);
                if (last.size() > lines) last.poll();
            }
        } catch (IOException e) {
            return "";
        }
        return String.join("\n", last);
    }
}
