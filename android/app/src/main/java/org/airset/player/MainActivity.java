package org.airset.player;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Message;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import android.window.OnBackInvokedDispatcher;

import org.json.JSONObject;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class MainActivity extends Activity {
    private static final int PAPER = Color.rgb(248, 247, 244);
    private static final int LIGHT_BARS = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
            | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
    private static final Pattern SHARE_URL = Pattern.compile("https?://[^\\s<>]+");
    private static final String NATIVE_BRIDGE =
            "(() => {const resolveTrack = async (path, watchUrl) => {" +
            " const r = await fetch('/api/' + path + '?url=' + encodeURIComponent(watchUrl)," +
            " {headers:{'X-Airset-Request':'local'}, cache:'no-store'});" +
            " if(!r.ok) throw Error('A separate audio stream is unavailable');" +
            " return (await r.json()).url; };" +
            "window.airsetResolveAudio = url => resolveTrack('resolve', url);" +
            "window.airsetResolveVideo = url => resolveTrack('video', url);" +
            "window.airsetSearchYouTube = async function(query) {" +
            " const r = await fetch('/api/search?q=' + encodeURIComponent(query)," +
            " {headers:{'X-Airset-Request':'local'}, cache:'no-store'});" +
            " if(!r.ok) throw Error('Search unavailable'); return r.json(); }; })();";

    private FrameLayout root;
    private WebView library;
    private AppContent content;
    private LinearLayout providerPanel;
    private WebView provider;
    private View fullScreen;
    private WebChromeClient.CustomViewCallback fullScreenCallback;
    private String pendingLink;
    private boolean ready;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setVolumeControlStream(android.media.AudioManager.STREAM_MUSIC);
        root = new FrameLayout(this);
        root.setBackgroundColor(PAPER);
        setContentView(root);
        configureInsets();

        content = new AppContent(this);
        library = new WebView(this);
        configureWebView(library);
        library.setBackgroundColor(PAPER);
        library.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return content.load(request);
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (!request.isForMainFrame()) return !isWebUrl(uri);
                if (AppContent.HOME.equals(uri.toString())) return false;
                if (request.hasGesture()) openProviderLink(uri);
                return true;
            }
            @Override public void onPageFinished(WebView view, String url) {
                if (AppContent.HOME.equals(url)) {
                    library.evaluateJavascript(NATIVE_BRIDGE, ignored -> {
                        ready = true;
                        deliverShare();
                    });
                }
            }
        });
        root.addView(library);
        if (state != null) pendingLink = state.getString("pendingLink");
        else acceptShare(getIntent());
        library.loadUrl(AppContent.HOME);
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }
    }

    private void configureInsets() {
        getWindow().getDecorView().setSystemUiVisibility(LIGHT_BARS);
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                Insets padding = insets.getInsets(WindowInsets.Type.systemBars()
                        | WindowInsets.Type.ime() | WindowInsets.Type.displayCutout());
                view.setPadding(padding.left, padding.top, padding.right, padding.bottom);
                return WindowInsets.CONSUMED;
            });
        } else {
            getWindow().setStatusBarColor(PAPER);
            getWindow().setNavigationBarColor(PAPER);
        }
    }

    private void configureWebView(WebView view) {
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setSupportMultipleWindows(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptThirdPartyCookies(view, true);
        view.setWebChromeClient(new Chrome());
    }

    private static boolean isWebUrl(Uri uri) {
        return ("https".equals(uri.getScheme()) || "about".equals(uri.getScheme()));
    }

    private static boolean isHost(Uri uri, String domain) {
        String host = uri.getHost();
        return "https".equals(uri.getScheme()) && uri.getUserInfo() == null && uri.getPort() == -1
                && host != null && (host.equals(domain) || host.endsWith("." + domain));
    }

    private static boolean isProvider(Uri uri) {
        return isHost(uri, "youtube.com") || isHost(uri, "youtu.be")
                || isHost(uri, "youtube-nocookie.com") || isHost(uri, "vimeo.com")
                || isHost(uri, "dailymotion.com") || isHost(uri, "dai.ly") || isHost(uri, "dailymotion.co");
    }

    private void openProviderLink(Uri uri) {
        if (!isProvider(uri)) {
            if (isCreditSite(uri)) openExternal(uri);
            return;
        }
        // Vimeo search opens recordings in a new window. Keep the selected result in
        // the same sheet so its Add to Airset action stays available.
        if (provider != null && provider.getUrl() != null && isHost(uri, "vimeo.com")
                && isHost(Uri.parse(provider.getUrl()), "vimeo.com")) {
            provider.loadUrl(uri.toString());
            return;
        }
        String path = uri.getPath();
        if (providerPanel == null && path != null && (isHost(uri, "vimeo.com") || (isHost(uri, "dailymotion.com")
                && path.startsWith("/video/")) || isHost(uri, "dai.ly"))) {
            showProvider(uri);
        } else {
            openExternal(uri);
        }
    }

    private static boolean isCreditSite(Uri uri) {
        return isHost(uri, "creativecommons.org") || isHost(uri, "archive.org")
                || isHost(uri, "incompetech.com") || isHost(uri, "npr.org")
                || isHost(uri, "freemusicarchive.org") || isHost(uri, "chriszabriskie.com");
    }

    private void openExternal(Uri uri) {
        if (!isProvider(uri) && !isCreditSite(uri)) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException ignored) {
            Toast.makeText(this, "Install a browser to open this link.", Toast.LENGTH_SHORT).show();
        }
    }

    private void showProvider(Uri uri) {
        providerPanel = new LinearLayout(this);
        providerPanel.setOrientation(LinearLayout.VERTICAL);
        providerPanel.setBackgroundColor(PAPER);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        Button done = new Button(this, null, android.R.attr.borderlessButtonStyle);
        done.setText("Done");
        done.setTextColor(Color.rgb(27, 67, 60));
        done.setOnClickListener(v -> closeProvider());
        bar.addView(done);
        TextView title = new TextView(this);
        boolean vimeo = isHost(uri, "vimeo.com");
        title.setText(vimeo ? "Vimeo" : "Dailymotion");
        title.setGravity(Gravity.CENTER);
        title.setTextColor(Color.BLACK);
        title.setTextSize(16);
        bar.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        Button external = new Button(this, null, android.R.attr.borderlessButtonStyle);
        external.setText("Browser");
        external.setTextColor(Color.rgb(27, 67, 60));
        external.setOnClickListener(v -> openExternal(provider.getUrl() == null ? uri : Uri.parse(provider.getUrl())));
        bar.addView(external);
        providerPanel.addView(bar);
        Button add = new Button(this, null, android.R.attr.borderlessButtonStyle);
        add.setText("Add to Airset");
        add.setTextColor(Color.rgb(27, 67, 60));
        add.setOnClickListener(v -> {
            pendingLink = provider.getUrl();
            deliverShare();
        });
        add.setVisibility(View.GONE);
        providerPanel.addView(add);
        provider = new WebView(this);
        configureWebView(provider);
        provider.setWebViewClient(new WebViewClient() {
            @Override public void doUpdateVisitedHistory(WebView view, String url, boolean reload) {
                Uri page = Uri.parse(url);
                boolean recording = vimeo && isHost(page, "vimeo.com") && page.getPath() != null
                        && page.getPath().matches("(?:/channels/[^/]+)?/[0-9]+(?:/[a-zA-Z0-9]+)?/?");
                add.setVisibility(recording ? View.VISIBLE : View.GONE);
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                if (!request.isForMainFrame()) return !isWebUrl(target);
                if ((vimeo && isHost(target, "vimeo.com"))
                        || (!vimeo && (isHost(target, "dailymotion.com") || isHost(target, "dai.ly")))) return false;
                if (request.hasGesture()) openExternal(target);
                return true;
            }
        });
        providerPanel.addView(provider, new LinearLayout.LayoutParams(-1, 0, 1));
        root.addView(providerPanel);
        library.setVisibility(View.INVISIBLE);
        provider.loadUrl(uri.toString());
    }

    private void closeProvider() {
        if (providerPanel == null) return;
        if (fullScreen != null) exitFullScreen();
        root.removeView(providerPanel);
        providerPanel.removeView(provider);
        provider.stopLoading();
        provider.destroy();
        provider = null;
        providerPanel = null;
        library.setVisibility(View.VISIBLE);
    }

    private final class Chrome extends WebChromeClient {
        @Override public boolean onCreateWindow(WebView view, boolean dialog, boolean gesture, Message result) {
            if (!gesture) return false;
            WebView popup = new WebView(MainActivity.this);
            popup.setWebViewClient(new WebViewClient() {
                @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                    if (request.isForMainFrame()) {
                        openProviderLink(request.getUrl());
                        view.post(view::destroy);
                    }
                    return true;
                }
            });
            ((WebView.WebViewTransport) result.obj).setWebView(popup);
            result.sendToTarget();
            return true;
        }
        @Override public void onShowCustomView(View view, CustomViewCallback callback) {
            if (fullScreen != null) {
                callback.onCustomViewHidden();
                return;
            }
            fullScreen = view;
            fullScreenCallback = callback;
            root.addView(view, new FrameLayout.LayoutParams(-1, -1));
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
        @Override public void onHideCustomView() { exitFullScreen(); }
    }

    private void exitFullScreen() {
        if (fullScreen == null) return;
        root.removeView(fullScreen);
        fullScreen = null;
        getWindow().getDecorView().setSystemUiVisibility(LIGHT_BARS);
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        fullScreenCallback.onCustomViewHidden();
        fullScreenCallback = null;
        root.requestApplyInsets();
    }

    private void handleBack() {
        if (fullScreen != null) exitFullScreen();
        else if (provider != null) closeProvider();
        else library.evaluateJavascript("Boolean(window.airsetBack && window.airsetBack())", handled -> {
            if (!"true".equals(handled)) finish();
        });
    }

    @Override public void onBackPressed() { handleBack(); }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        acceptShare(intent);
        deliverShare();
    }

    private void acceptShare(Intent intent) {
        if (!Intent.ACTION_SEND.equals(intent.getAction())) return;
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text == null) return;
        Matcher matcher = SHARE_URL.matcher(text);
        while (matcher.find()) {
            String value = matcher.group();
            if (isProvider(Uri.parse(value))) {
                pendingLink = value;
                return;
            }
        }
        Toast.makeText(this, "Share a YouTube, Vimeo, or Dailymotion video link.", Toast.LENGTH_SHORT).show();
    }

    private void deliverShare() {
        if (!ready || pendingLink == null) return;
        closeProvider();
        library.evaluateJavascript("window.airsetImportLink?.(" + JSONObject.quote(pendingLink) + ")", null);
        pendingLink = null;
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putString("pendingLink", pendingLink);
    }

    @Override protected void onPause() {
        super.onPause();
        library.onPause();
        if (provider != null) provider.onPause();
    }

    @Override protected void onResume() {
        super.onResume();
        library.onResume();
        if (provider != null) provider.onResume();
    }

    @Override protected void onDestroy() {
        closeProvider();
        if (fullScreen != null) exitFullScreen();
        root.removeView(library);
        library.destroy();
        super.onDestroy();
    }
}
