package org.airset.player;

import android.content.Context;
import android.net.Uri;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebResourceResponse;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;
import android.content.pm.ApplicationInfo;
import android.util.Log;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URLConnection;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.Future;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

final class AppContent {
    static final String ORIGIN = "https://org.airset.player";
    static final String HOME = ORIGIN + "/index.html";
    private final Context context;
    private final String userAgent;

    // A second tap can start another recording while an unresponsive provider is timing out.
    private static final ThreadPoolExecutor resolver = new ThreadPoolExecutor(0, 2, 15,
            TimeUnit.SECONDS, new SynchronousQueue<>());

    private static final ThreadPoolExecutor search = new ThreadPoolExecutor(0, 1, 15,
            TimeUnit.SECONDS, new SynchronousQueue<>());

    AppContent(Context context) {
        this.context = context.getApplicationContext();
        this.userAgent = WebSettings.getDefaultUserAgent(context);
    }

    WebResourceResponse load(WebResourceRequest request) {
        Uri uri = request.getUrl();
        if (!"https".equals(uri.getScheme()) || !"org.airset.player".equals(uri.getAuthority())) {
            return null;
        }
        if ("/api/resolve".equals(uri.getPath()) || "/api/video".equals(uri.getPath())) {
            return query(request, false);
        }
        if ("/api/search".equals(uri.getPath())) {
            return query(request, true);
        }
        String path = uri.getPath();
        if (path == null || !path.startsWith("/") || path.contains("..") || path.contains("\\")) {
            return message(404, "Not found");
        }
        String asset = path.length() == 1 ? "index.html" : path.substring(1);
        if (asset.startsWith("chaquopy/")) return message(404, "Not found");
        try {
            InputStream stream = context.getAssets().open(asset);
            String type = URLConnection.guessContentTypeFromName(asset);
            if (asset.endsWith(".js") || asset.endsWith(".mjs")) type = "text/javascript";
            if (asset.endsWith(".css")) type = "text/css";
            if (asset.endsWith(".json")) type = "application/json";
            if (asset.endsWith(".svg")) type = "image/svg+xml";
            if (asset.endsWith(".woff2")) type = "font/woff2";
            Map<String, String> headers = new HashMap<>();
            headers.put("Referrer-Policy", "strict-origin-when-cross-origin");
            headers.put("Content-Security-Policy", "frame-ancestors 'none'; object-src 'none'");
            return new WebResourceResponse(type == null ? "application/octet-stream" : type, null,
                    200, "OK", headers, stream);
        } catch (IOException missing) {
            return message(404, "Not found");
        }
    }

    private WebResourceResponse query(WebResourceRequest request, boolean searching) {
        // Cross-origin frames cannot send this header without a CORS preflight, which we reject.
        boolean fromApp = request.getRequestHeaders().entrySet().stream().anyMatch(entry ->
                "X-Airset-Request".equalsIgnoreCase(entry.getKey()) && "local".equals(entry.getValue()));
        String input = request.getUrl().getQueryParameter(searching ? "q" : "url");
        if (!"GET".equals(request.getMethod()) || !fromApp || input == null || input.isEmpty() || input.length() > 160) {
            return message(403, "Invalid request");
        }
        Future<String> task;
        try {
            task = (searching ? search : resolver).submit(() -> {
                synchronized (Python.class) {
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(context));
                }
                var module = Python.getInstance().getModule("airset_audio");
                if (searching) return module.callAttr("search_youtube", input).toString();
                return module.callAttr("resolve", input, "/api/video".equals(request.getUrl().getPath()), userAgent).toString();
            });
        } catch (RejectedExecutionException busy) {
            return message(429, "Lookup busy");
        }
        try {
            String result = task.get(30, TimeUnit.SECONDS);
            return json(200, "OK", searching ? result : new JSONObject().put("url", result).toString());
        } catch (Exception failure) {
            task.cancel(true);
            if ((context.getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
                Log.d("Airset", "Provider lookup failed", failure);
            }
            return message(422, "Lookup unavailable");
        }
    }

    private static WebResourceResponse message(int status, String message) {
        return json(status, message, "{}");
    }

    private static WebResourceResponse json(int status, String phrase, String body) {
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store");
        headers.put("X-Content-Type-Options", "nosniff");
        return new WebResourceResponse("application/json", "UTF-8", status, phrase, headers,
                new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8)));
    }
}
