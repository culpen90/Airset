"""Discover and compare publicly playable videos for a Discogs recording."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from html.parser import HTMLParser
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen


LIMIT = 6
USER_AGENT = "AirsetCatalog/1.0 (+https://github.com/culpen90/Airset)"
WATCH = {
    "youtube": "https://www.youtube.com/watch?v=",
    "vimeo": "https://vimeo.com/",
    "dailymotion": "https://www.dailymotion.com/video/",
}
ID = {
    "youtube": re.compile(r"[A-Za-z0-9_-]{11}"),
    "vimeo": re.compile(r"[1-9][0-9]{0,11}"),
    "dailymotion": re.compile(r"x[a-z0-9]{2,13}"),
}


class LookupFailed(Exception):
    """A provider could not be searched or a matching upload could not be inspected."""


class UploadUnavailable(LookupFailed):
    """This upload explicitly cannot be played publicly."""


class RunnerLimited(LookupFailed):
    """The provider explicitly challenged or rate-limited this worker."""


_youtube_lock = threading.Lock()
_youtube_pause = (0, "")


def _extract_error(stderr, youtube):
    # Only return our own labels and a three-digit status. Provider output can
    # include signed URLs, headers, arbitrary titles, filesystem paths or tokens.
    message = stderr.decode("utf-8", "replace").casefold().replace("’", "'")
    # A warning from an optional subrequest can precede a different final
    # error. Only a terminal error should put the whole provider on cooldown.
    terminal = "\n".join(line for line in message.splitlines() if line.lstrip().startswith("error:")) or message
    if youtube and re.search(r"sign in to confirm (?:that )?you(?:'re| are) not a bot", terminal):
        return RunnerLimited("runner sign-in bot check; cooling down")
    status = re.search(r"\bhttp(?: error)?\s*[: ]\s*([1-5][0-9]{2})\b", terminal)
    if youtube and status and status[1] == "429":
        return RunnerLimited("runner rate limited (HTTP 429); cooling down")
    if re.search(r"private video|(?:video|recording) is private", terminal):
        return UploadUnavailable("private upload")
    if re.search(r"has been (?:removed|deleted|taken down)|(?:video|upload) (?:was deleted|does not exist)"
                 r"|account associated with this video has been terminated|no longer available due to a copyright claim", terminal):
        return UploadUnavailable("removed upload")
    if re.search(r"not (?:made this video )?available in your country|blocked (?:in|it in) your country", terminal):
        return UploadUnavailable("unavailable in worker region")
    if re.search(r"sign in to confirm your age|members.only (?:content|video)|only available to members"
                 r"|join this channel to get access|password.protected", message):
        return UploadUnavailable("restricted upload")
    if "no supported javascript runtime" in message:
        return LookupFailed("compatible JavaScript runtime missing")
    if re.search(r"challenge solv(?:er|ing).*?(?:failed|unavailable|missing)|"
                 r"(?:signature|nsig) extraction failed|no challenge solver scripts", message):
        return LookupFailed("JavaScript player challenge failed")
    if status:
        return LookupFailed("HTTP " + status[1])
    if re.search(r"timed out|connection reset|temporary failure in name resolution"
                 r"|unable to resolve|network is unreachable", message):
        return LookupFailed("network connection failed")
    if "po token" in message and re.search(r"format[s]?.*require|no video formats", message):
        return LookupFailed("provider requires an additional playback token")
    if re.search(r"requested format is not available|no video formats|only images are available", message):
        return LookupFailed("no playable formats returned")
    if re.search(r"not available|video (?:is )?unavailable", message):
        return LookupFailed("provider reports video unavailable (cause unspecified)")
    if re.search(r"unable to extract|unable to parse|invalid json", message):
        return LookupFailed("could not parse provider response")
    return LookupFailed("unclassified extractor error")


def _read(url, headers=None):
    request = Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urlopen(request, timeout=10) as response:
        data = response.read(3_000_001)
    if len(data) > 3_000_000:
        raise LookupFailed("search response exceeded limit")
    return data


def _extract(*args):
    global _youtube_pause
    youtube = args[-1].startswith((WATCH["youtube"], "ytsearch"))
    if not youtube:
        return _run_extract(args, False)
    # Serialize YouTube requests so one confirmed runner block also covers queued
    # uploads and subsequent songs. Other providers have independent inspection jobs.
    with _youtube_lock:
        until, reason = _youtube_pause
        if time.monotonic() < until:
            raise RunnerLimited(reason)
        try:
            return _run_extract(args, True)
        except RunnerLimited as error:
            _youtube_pause = (time.monotonic() + 90, str(error))
            raise


def _run_extract(args, youtube):
    # yt-dlp enables Deno by default. Let its version checks also consider Node
    # when the default runtime exists but is too old.
    runtime = ["--js-runtimes", "node"] if youtube and shutil.which("node") else []
    process = subprocess.run(
        ["yt-dlp", "--ignore-config", "--no-playlist", "--skip-download",
         "--socket-timeout", "8", "--retries", "0", "--extractor-retries", "0",
         "--dump-single-json", *runtime, *args],
        capture_output=True, timeout=35, check=False,
    )
    if process.returncode:
        raise _extract_error(process.stderr, youtube)
    result = json.loads(process.stdout)
    if not isinstance(result, dict):
        raise LookupFailed("stream extractor returned no metadata")
    return result


def _entry(provider, identifier, title, artist="", duration=0):
    if ID[provider].fullmatch(str(identifier)) and isinstance(title, str) and title.strip():
        return {"provider": provider, "id": str(identifier), "title": title,
                "artist": artist or "", "duration": duration or 0}
    return None


class _VimeoSearchPage(HTMLParser):
    """Read Vimeo watch links and their titles from Yahoo's public video index."""

    def __init__(self):
        super().__init__()
        self.results = []
        self.identifier = None
        self.saw_results = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            url = attrs.get("data-referenceurl") or ""
            self.saw_results |= bool(url)
            match = re.fullmatch(r"https?://(?:www\.)?vimeo\.com/([1-9][0-9]{0,11})/?", url)
            self.identifier = match[1] if match else None
        elif tag == "img" and self.identifier:
            title = re.sub(r"</?b>", "", attrs.get("alt") or attrs.get("title") or "", flags=re.I)
            self.results.append(_entry("vimeo", self.identifier, unescape(title)))
            self.identifier = None

    def handle_endtag(self, tag):
        if tag == "a":
            self.identifier = None


def _search_vimeo(song):
    api_token = os.environ.get("VIMEO_ACCESS_TOKEN")
    if api_token:
        q = urlencode({"query": song["artist"] + " " + song["title"], "per_page": LIMIT,
                       "fields": "uri,name,user.name,duration,privacy.embed"})
        result = json.loads(_read("https://api.vimeo.com/videos?" + q,
                                  {"Authorization": "Bearer " + api_token}))
        return [_entry("vimeo", v["uri"].rsplit("/", 1)[-1], v["name"],
                       (v.get("user") or {}).get("name"), v.get("duration"))
                for v in result["data"] if (v.get("privacy") or {}).get("embed") in (None, "public")]
    q = 'site:vimeo.com "{}" "{}"'.format(song["artist"], song["title"])
    page = _read("https://search.yahoo.com/video/search?" + urlencode({"p": q})).decode()
    parser = _VimeoSearchPage()
    parser.feed(page)
    if not parser.saw_results and not re.search(r"no (?:video )?results (?:were )?found", page, re.I):
        raise LookupFailed("Vimeo video index unavailable")
    return parser.results[:LIMIT]


def _search(provider, song):
    query = song["artist"] + " " + song["title"]
    if provider == "youtube":
        rows = _extract("--flat-playlist", "--", f"ytsearch{LIMIT}:" + query)["entries"]
        return [_entry(provider, r.get("id"), r.get("title"), r.get("channel"), r.get("duration"))
                for r in rows if r and r.get("live_status") != "is_live"]
    if provider == "vimeo":
        return _search_vimeo(song)
    params = urlencode({"search": query, "channel": "music", "flags": "no_live",
                        "sort": "relevance", "limit": LIMIT,
                        "fields": "id,title,owner.screenname,duration,allow_embed"})
    rows = json.loads(_read("https://api.dailymotion.com/videos?" + params))["list"]
    return [_entry(provider, r.get("id"), r.get("title"), r.get("owner.screenname"),
                   r.get("duration")) for r in rows if r.get("allow_embed")]


def _hints(song):
    for video in song.get("videos") or []:
        if not isinstance(video, dict) or video.get("embed") is False:
            continue
        try:
            url = urlsplit(video.get("uri") or "")
            host = (url.hostname or "").removeprefix("www.")
        except (ValueError, TypeError):
            continue
        if url.scheme not in {"https", "http"}:
            continue
        path = url.path.strip("/").split("/")
        if host == "youtu.be":
            provider, identifier = "youtube", path[0]
        elif host == "youtube.com" and path == ["watch"]:
            provider, identifier = "youtube", parse_qs(url.query).get("v", [""])[0]
        elif host == "youtube.com" and path[0] == "embed" and len(path) == 2:
            provider, identifier = "youtube", path[-1]
        elif host == "vimeo.com":
            provider, identifier = "vimeo", path[-1]
        elif host == "dailymotion.com" and path[0] == "video":
            provider, identifier = "dailymotion", path[-1].split("_")[0]
        elif host == "dai.ly":
            provider, identifier = "dailymotion", path[0]
        else:
            continue
        yield _entry(provider, identifier, video.get("title"), duration=video.get("duration"))


def _words(value):
    value = unicodedata.normalize("NFKD", unescape(str(value or "")).casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    words = re.findall(r"[^\W_]+", value.replace("&", " and "), re.UNICODE)
    return " ".join((word.lstrip("0") or "0") if word.isascii() and word.isdigit() else word
                    for word in words)


def _phrase(value, phrase):
    return bool(phrase) and " " + phrase + " " in " " + value + " "


# Extra title words commonly used to label a single recording's video.
_LABELS = set("official music video clip promo hd hq uhd 4k 1080p 720p mv editado por "
              "videoclip vídeo remastered remaster high quality definition the in full "
              "explicit clean version directed by stereo hq vevo".split())


def _matches(song, title, channel="", track="", artist="", duration=0, preliminary=False):
    wanted = _words(song["title"])
    artist_name = _words(song["artist"])
    title_words, channel_words = _words(title), _words(channel)
    labels = " " + title_words + " "
    # Disambiguate short titles such as Love against Love Story and reject different mixes.
    if not _phrase(title_words, wanted) and _words(track) != wanted:
        return False
    if not (any(_phrase(value, artist_name) for value in (title_words, channel_words, _words(artist)))
            or channel_words.removesuffix("vevo").strip() == artist_name or (preliminary and not channel)):
        return False
    if channel_words.endswith(" topic"):
        return False
    labels = labels.replace(" " + wanted + " ", " ", 1)
    labels = labels.replace(" " + artist_name + " ", " ", 1)
    # MusicBrainz often keeps the studio title and puts the edition in a
    # separate disambiguation field. Require it in the upload's own metadata.
    edition = _words(song.get("recordingDisambiguation"))
    markers = [mark for mark in ("live", "remix", "instrumental", "acoustic", "karaoke", "demo",
                                 "radio edit", "extended mix")
               if _phrase(edition, mark) and not _phrase(wanted, mark)]
    if markers:
        version_words = set((title_words + " " + _words(track)).split())
        significant = set(edition.split()) - {"the", "a", "in", "on", "at", "version", "recording"}
        if not significant.issubset(version_words):
            return False
        labels = " " + " ".join(word for word in labels.split() if word not in edition.split()) + " "
    if re.search(r"\b(?:audio|lyric[s]?|karaoke|reaction|tutorial|cover|remix|mix|live|"
                 r"instrumental|acoustic|visuali[sz]er|mashup|sped up|slowed|album|teaser|trailer)\b", labels):
        return False
    extras = {w for w in labels.split() if w not in _LABELS and not re.fullmatch(r"(?:19|20)\d\d", w)}
    if extras and _words(track) != wanted:
        return False
    length, expected = _number(duration), _number(song.get("duration"))
    return not (length and expected and (length < expected * 0.72 or length > expected * 2 + 60))


def _number(value):
    try:
        n = float(value)
        return n if n > 0 and math.isfinite(n) else 0
    except (ValueError, TypeError):
        return 0


def _audio_kbps(fmt):
    if fmt.get("vcodec") == "none":
        return _number(fmt.get("abr")) or _number(fmt.get("tbr"))
    return _number(fmt.get("abr"))


def _url(fmt):
    return (fmt.get("url") or "").startswith("https://") and not fmt.get("has_drm")


def _header_args(fmt):
    headers = "".join(f"{k}: {v}\r\n" for k, v in (fmt.get("http_headers") or {}).items()
                      if re.fullmatch(r"[\w-]+", k) and isinstance(v, str) and not re.search(r"[\r\n\0]", v))
    return ["-headers", headers] if headers else []


def _probe_audio(fmt):
    # Combined HLS variants frequently omit the audio rate. Count audio packet bytes only.
    args = ["ffprobe", "-v", "error", "-rw_timeout", "8000000", "-select_streams", "a:0",
            "-read_intervals", "%+6", "-show_entries", "stream=bit_rate:packet=size,duration_time",
            "-of", "json"]
    run = subprocess.run([*args, *_header_args(fmt), "-i", fmt["url"]], capture_output=True, timeout=18)
    if run.returncode:
        raise LookupFailed("could not measure audio bitrate")
    data = json.loads(run.stdout)
    for stream in data.get("streams", []):
        kbps = _number(stream.get("bit_rate")) / 1000
        if kbps:
            return kbps
    packets = [p for p in data.get("packets", []) if _number(p.get("duration_time"))]
    seconds = sum(_number(p.get("duration_time")) for p in packets)
    if seconds:
        return sum(_number(p.get("size")) for p in packets) * 8 / (seconds * 1000)
    raise LookupFailed("audio bitrate unavailable")


def _has_moving_picture(provider, identifier, video_formats, duration):
    args = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "1"]
    input_data = None
    if provider == "youtube":
        # These three automatic frame thumbnails sample the video at 25%, 50%, and 75%.
        # Unlike the upload's custom cover, they can distinguish a still image from a film.
        input_data = b"".join(_read(f"https://i.ytimg.com/vi/{identifier}/{n}.jpg") for n in (1, 2, 3))
        args += ["-f", "image2pipe", "-c:v", "mjpeg", "-i", "pipe:0"]
        filter_chain = "scale=32:24,format=gray"
    else:
        sample = min(video_formats, key=lambda f: abs(_number(f.get("height")) - 240))
        args += ["-rw_timeout", "8000000", *_header_args(sample), "-skip_frame", "nokey",
                 "-ss", str(duration * 0.1), "-i", sample["url"]]
        filter_chain = f"fps=6/{max(1, int(duration * 0.75))},scale=32:24,format=gray"
    args += ["-map", "0:v:0", "-an", "-vf", filter_chain, "-frames:v", "6", "-f", "rawvideo", "-"]
    p = subprocess.run(args, input=input_data, capture_output=True, timeout=35)
    if p.returncode or len(p.stdout) < 3 * 768:
        raise LookupFailed("video frame sampling unavailable")
    frames = [p.stdout[n:n + 768] for n in range(0, len(p.stdout), 768)]
    # Allow for JPEG and encoding noise in a static album cover.
    return any(sum(abs(a - b) for a, b in zip(first, second)) / 768 >= 2.5
               for first, second in zip(frames, frames[1:]))


def _audio_formats(data):
    return [f for f in data.get("formats") or [] if _url(f) and f.get("acodec") not in ("none", None)
            and not re.search(r"description|commentary|dubbed", str(f.get("format_note")), re.I)]


def _inspect(song, entry):
    provider, identifier = entry["provider"], entry["id"]
    watch_url = WATCH[provider] + identifier
    # Vimeo's public embeds may expose the playable rendition even when its web API
    # requests an account. Airset uses the same embed at playback time.
    lookup_url = "https://player.vimeo.com/video/" + identifier if provider == "vimeo" else watch_url
    data = _extract("--", lookup_url)
    if (not data or str(data.get("id")) != identifier or data.get("is_live")
            or data.get("playable_in_embed") is False):
        return None
    title = data.get("title") or ""
    channel = data.get("channel") or data.get("uploader") or entry.get("artist")
    duration = _number(data.get("duration"))
    if not duration or not _matches(song, title, channel, data.get("track"), data.get("artist"), duration):
        return None
    formats = [f for f in data.get("formats") or [] if _url(f)]
    video = [f for f in formats if f.get("vcodec") != "none" and _number(f.get("height"))]
    audio = _audio_formats(data)
    if not video or not audio:
        raise LookupFailed("no measurable audio/video formats")
    if not _has_moving_picture(provider, identifier, video, duration):
        return None
    # With separate streams use the best available rate. Among multiplexed variants with
    # unknown audio rates inspect the highest-resolution one actually used for video.
    best_audio = max(audio, key=lambda f: (_audio_kbps(f), _number(f.get("height")), _number(f.get("tbr"))))
    bitrate = _audio_kbps(best_audio) or _probe_audio(best_audio)
    resolution = max(min(_number(f.get("height")), _number(f.get("width")) or _number(f.get("height")))
                     for f in video)
    # Normalize in kb/s and pixels, then use an equally weighted harmonic mean. A low
    # audio score limits a 4K video just as a low video score limits a high-bitrate track.
    audio_score = min(1, math.log1p(bitrate / 32) / math.log1p(320 / 32))
    video_score = min(1, math.log1p(resolution / 240) / math.log1p(2160 / 240))
    score = 2 * audio_score * video_score / (audio_score + video_score)
    return {**entry, "title": title, "duration": duration, "watchUrl": watch_url,
            "artwork": data.get("thumbnail") or "", "audioScore": audio_score,
            "videoScore": video_score, "qualityScore": score, "audioKbps": round(bitrate, 1),
            "videoHeight": resolution, "audioUrl": best_audio["url"],
            "httpHeaders": best_audio.get("http_headers") or {}, "chapters": data.get("chapters") or []}


def _reference_match(song, title, channel, duration):
    channel = _words(channel)
    topic = channel.endswith(" topic")
    credited = channel.removesuffix(" topic").removesuffix("vevo").strip()
    if credited != _words(song["artist"]):
        return False
    words = _words(title)
    if not topic and not _phrase(words, "official audio"):
        return False
    name = words.replace("official audio", "").strip()
    if not _matches(song, name, credited, duration=duration):
        return False
    expected, actual = _number(song.get("duration")), _number(duration)
    return actual > 0 and (not expected or abs(actual - expected) <= max(5, expected * 0.06))


def _reference(song, entries):
    for entry in entries:
        if not entry or entry["provider"] != "youtube" or not _reference_match(
                song, entry["title"], entry["artist"], entry["duration"]):
            continue
        try:
            source = _extract("--", WATCH["youtube"] + entry["id"])
        except UploadUnavailable:
            continue
        if str(source.get("id")) == entry["id"] and _reference_match(
                song, source.get("title"), source.get("channel"), source.get("duration")):
            audio = _audio_formats(source)
            if audio:
                stream = max(audio, key=_audio_kbps)
                return {"referenceAudioUrl": stream["url"], "referenceHeaders": stream.get("http_headers") or {}}
    return {}


LOOKUP_ERRORS = (LookupFailed, OSError, ValueError, KeyError, subprocess.TimeoutExpired)


def _inspect_provider(song, provider, entries):
    candidates = []
    errors, unavailable = Counter(), Counter()
    for entry in entries:
        try:
            item = _inspect(song, entry)
            if item:
                candidates.append(item)
        except UploadUnavailable as error:
            unavailable[f"{provider}: {_reason(error)}"] += 1
        except RunnerLimited as error:
            errors[f"{provider}: {_reason(error)}"] += 1
            break
        except LOOKUP_ERRORS as error:
            errors[f"{provider} inspection: {_reason(error)}"] += 1
    return candidates, errors, unavailable


def _summarize(counts):
    return [label if count == 1 else f"{label} ({count} attempts)" for label, count in counts.items()]


def discover(song):
    """Return (quality-ranked candidates, incomplete lookups). Never persist audioUrl/headers."""
    errors = Counter()
    unavailable = Counter()
    sources = list(_hints(song))
    with ThreadPoolExecutor(max_workers=3) as pool:
        searches = {provider: pool.submit(_search, provider, song) for provider in WATCH}
        for provider, future in searches.items():
            try:
                sources.extend(future.result())
            except RunnerLimited as error:
                errors[f"{provider}: {_reason(error)}"] = 1
            except LOOKUP_ERRORS as error:
                errors[f"{provider} search: {_reason(error)}"] += 1

        entries = {}
        for entry in sources:
            if not entry or not _matches(song, entry["title"], entry["artist"], duration=entry["duration"], preliminary=True):
                continue
            key = (entry["provider"], entry["id"])
            # A release can attach many user-added videos. Bound each service's work.
            if key in entries or sum(provider == key[0] for provider, _ in entries) < LIMIT * 2:
                entries[key] = entry
        inspections = [pool.submit(_inspect_provider, song, provider,
                                   [e for e in entries.values() if e["provider"] == provider]) for provider in WATCH]
        ranked = []
        for future in inspections:
            candidates, incomplete, skipped = future.result()
            ranked.extend(candidates)
            # A cooldown may be observed during both search and inspection.
            errors |= incomplete
            unavailable.update(skipped)
    if unavailable:
        print("Skipped uploads:", ", ".join(_summarize(unavailable)), flush=True)
    if ranked:
        try:
            reference = _reference(song, sources)
        except LOOKUP_ERRORS:
            reference = {}
        for candidate in ranked:
            candidate.update(reference)
    ranked.sort(key=lambda c: (-c["qualityScore"], c["provider"], c["id"]))
    return ranked, _summarize(errors)


def _reason(error):
    if isinstance(error, LookupFailed):
        return str(error)
    if hasattr(error, "code"):
        return "HTTP " + str(error.code)
    if isinstance(error, FileNotFoundError):
        return "missing worker executable"
    if isinstance(error, subprocess.TimeoutExpired):
        return "provider lookup timed out"
    return type(error).__name__
