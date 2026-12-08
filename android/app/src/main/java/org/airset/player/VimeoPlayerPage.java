package org.airset.player;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.net.ssl.HttpsURLConnection;

/** Retrieve the same public player document as the visible embed, using Android TLS. */
public final class VimeoPlayerPage {
    private static final Pattern TRACK = Pattern.compile("https://vimeo\\.com/([1-9][0-9]{0,11})(?:/([A-Za-z0-9]{6,32}))?");
    private VimeoPlayerPage() {}

    public static String read(String watchUrl, String userAgent) throws IOException {
        Matcher track = TRACK.matcher(watchUrl);
        if (!track.matches()) throw new IOException("Invalid Vimeo recording");
        String player = "https://player.vimeo.com/video/" + track.group(1) + "?dnt=1";
        if (track.group(2) != null) player += "&h=" + track.group(2);
        HttpsURLConnection connection = (HttpsURLConnection) new URL(player).openConnection();
        try {
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(6000);
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setRequestProperty("Referer", AppContent.ORIGIN + "/");
            connection.setRequestProperty("User-Agent", userAgent);
            connection.setRequestProperty("Accept", "text/html");
            connection.setRequestProperty("Cookie", "");
            if (connection.getResponseCode() != 200) throw new IOException("Public player unavailable");
            try (InputStream body = connection.getInputStream();
                 ByteArrayOutputStream buffer = new ByteArrayOutputStream()) {
                byte[] bytes = new byte[8192];
                int count;
                while ((count = body.read(bytes)) != -1) {
                    if (buffer.size() + count > 2_000_000) throw new IOException("Player document too large");
                    buffer.write(bytes, 0, count);
                }
                return new String(buffer.toByteArray(), StandardCharsets.UTF_8);
            }
        } finally {
            connection.disconnect();
        }
    }
}
