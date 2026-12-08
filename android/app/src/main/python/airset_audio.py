"""Find playable formats and music on the supported public video services."""
import json
import re
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from yt_dlp import YoutubeDL

PROVIDERS = (
    (re.compile(r"https://(?:www\.)?youtube\.com/watch\?v=[\w-]{11}", re.ASCII), "Youtube"),
    (re.compile(r"https://vimeo\.com/[1-9][0-9]{0,11}(?:/[A-Za-z0-9]{6,32})?"), "Vimeo"),
    (re.compile(r"https://(?:www\.)?dailymotion\.com/video/[a-zA-Z0-9]+"), "Dailymotion"),
)


AUDIO_FORMAT = (
    "bestaudio[protocol=https][ext=m4a]/bestaudio[protocol=https]/bestaudio[protocol=m3u8_native]/"
    "worst[ext=mp4][acodec!=none]/worst[acodec!=none]"
)
VIDEO_FORMAT = "best[height<=720][ext=mp4][acodec!=none]/best[height<=720][acodec!=none]/worst[acodec!=none]"


def vimeo_public_audio(watch_url, user_agent):
    from java import jclass
    page = jclass("org.airset.player.VimeoPlayerPage").read(watch_url, user_agent)
    marker = re.search(r"(?:window\.)?playerConfig\s*=\s*", page)
    if not marker:
        raise ValueError("No public recording")
    config, _ = json.JSONDecoder().raw_decode(page[marker.end():])
    files = config["request"]["files"]
    hls = files.get("hls") or {}
    cdn = hls.get("cdns", {}).get(hls.get("default_cdn"), {})
    master = cdn.get("url", "")
    if urlsplit(master).scheme == "https":
        # Prefer the separate audio rendition, when the public playlist advertises one.
        try:
            request = Request(master, headers={"User-Agent": user_agent, "Referer": "https://player.vimeo.com/"})
            with urlopen(request, timeout=5) as response:
                playlist = response.read(256_000).decode("utf-8")
            for line in playlist.splitlines():
                if line.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in line:
                    uri = re.search(r'(?:^|,)URI="([^"]+)"', line)
                    if uri:
                        rendition = urljoin(master, uri.group(1))
                        if urlsplit(rendition).scheme == "https":
                            return rendition
        except (OSError, ValueError):
            pass
        return master
    for fmt in sorted(files.get("progressive", []), key=lambda fmt: fmt.get("height") or 0):
        if urlsplit(fmt.get("url", "")).scheme == "https":
            return fmt["url"]
    raise ValueError("No stream in the public player")


def resolve(url, video=False, user_agent=None):
    extractor = next((name for pattern, name in PROVIDERS if pattern.fullmatch(url)), None)
    if not extractor or (video and extractor != "Dailymotion"):
        raise ValueError("Use a public recording link")
    # The public player page supplies the playback configuration for this recording.
    if extractor == "Vimeo":
        if user_agent:
            try:
                return vimeo_public_audio(url, user_agent)
            except Exception:
                # If the player page changes, try the maintained extractor.
                pass
        video_id, _, share_hash = urlsplit(url).path.strip("/").partition("/")
        url = "https://player.vimeo.com/video/" + video_id
        if share_hash:
            url += "?h=" + share_hash
    options = {
        "allowed_extractors": [extractor],
        "format": VIDEO_FORMAT if video else AUDIO_FORMAT,
        "cachedir": False,
        "noplaylist": True,
        "skip_download": True,
        "geo_bypass": False,
        "socket_timeout": 5,
        "retries": 0,
        "extractor_retries": 0,
        "quiet": True,
        "no_warnings": True,
    }
    if extractor == "Vimeo":
        options["http_headers"] = {"Referer": "https://org.airset.player/"}
        if user_agent:
            options["http_headers"]["User-Agent"] = user_agent
    with YoutubeDL(options) as client:
        result = client.extract_info(url, download=False, ie_key=extractor)
    stream = result.get("url", "")
    if result.get("acodec") == "none" or urlsplit(stream).scheme != "https":
        raise ValueError("No available stream")
    return stream


def search_youtube(query):
    if not isinstance(query, str) or not (1 <= len(query.strip()) <= 160):
        raise ValueError("Enter a shorter search")
    with YoutubeDL({
        "extract_flat": True,
        "skip_download": True,
        "cachedir": False,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 6,
        "extractor_retries": 0,
        "retries": 0,
    }) as client:
        result = client.extract_info("ytsearch8:" + query.strip(), download=False, ie_key="YoutubeSearch")
    tracks = []
    for entry in result.get("entries", []):
        identifier = entry.get("id", "")
        if not re.fullmatch(r"[\w-]{11}", identifier, re.ASCII):
            continue
        tracks.append({
            "provider": "youtube",
            "id": identifier,
            "title": entry.get("title") or "YouTube recording",
            "artist": entry.get("channel") or entry.get("uploader") or "YouTube",
            "duration": entry.get("duration") or 0,
            "artwork": "https://i.ytimg.com/vi/" + identifier + "/hqdefault.jpg",
        })
    return json.dumps(tracks)
