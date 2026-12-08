"""Draw recordings from random MBID prefixes in the MusicBrainz recording index."""

from datetime import timezone
from email.utils import parsedate_to_datetime
import json
import random
import re
from time import monotonic, sleep, time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

API = "https://musicbrainz.org/ws/2/recording"
USER_AGENT = "AirsetCatalog/1.1 (+https://github.com/culpen90/Airset)"
MBID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


class RateLimit(OSError):
    def __init__(self, delay):
        self.delay = delay
        super().__init__(f"MusicBrainz requested a {delay}s cooldown.")


def retry_seconds(header):
    try:
        return max(1, int(header))
    except (TypeError, ValueError):
        try:
            date = parsedate_to_datetime(header)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(1, int(date.timestamp() - time()) + 1)
        except (TypeError, ValueError, OverflowError):
            return 300


def related_urls(relations, artist, title):
    videos = {}
    discogs = None
    for rel in relations:
        if rel.get("ended") or rel.get("target-type") != "url":
            continue
        try:
            url = urlsplit((rel.get("url") or {}).get("resource") or "")
            if url.scheme not in {"https", "http"} or url.username or url.password or url.port:
                continue
            host = (url.hostname or "").removeprefix("www.")
        except ValueError:
            continue
        path = url.path.rstrip("/")
        video = None
        if host == "discogs.com":
            match = re.fullmatch(r"/release/([1-9]\d*)(?:-[^/]*)?", path)
            if match:
                discogs = "https://www.discogs.com/release/" + match[1]
        elif host in {"youtube.com", "music.youtube.com", "youtu.be"}:
            video_id = ""
            if host == "youtu.be":
                video_id = path[1:]
            elif path == "/watch":
                video_id = parse_qs(url.query).get("v", [""])[0]
            if re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
                video = "https://www.youtube.com/watch?v=" + video_id
        elif host == "vimeo.com" and re.fullmatch(r"/[1-9]\d{0,11}", path):
            video = "https://vimeo.com" + path
        elif host in {"dailymotion.com", "dai.ly"}:
            match = re.fullmatch(r"/(?:video/)?(x[0-9a-z]{2,13})(?:_[^/]*)?", path)
            if match:
                video = "https://www.dailymotion.com/video/" + match[1]
        if video:
            videos[video] = {"uri": video, "title": f"{artist} — {title}"}
    return list(videos.values()), discogs


def recording(row):
    if not isinstance(row, dict) or not MBID.fullmatch(row.get("id") or ""):
        return None
    title = (row.get("title") or "").strip()
    if not title or title.casefold() in {"untitled", "[untitled]", "[unknown]"}:
        return None
    names, ids = [], []
    for credit in row.get("artist-credit") or []:
        artist = credit.get("artist") or {}
        name = (credit.get("name") or artist.get("name") or "").strip()
        if not name or name.casefold() in {"various artists", "[unknown]", "[anonymous]"}:
            return None
        names.extend([name, credit.get("joinphrase") or ""])
        if MBID.fullmatch(artist.get("id") or ""):
            ids.append(artist["id"])
    artist = "".join(names).strip()
    if not artist:
        return None

    result = {"artist": artist, "title": title, "musicbrainzId": row["id"],
              "musicbrainzUrl": "https://musicbrainz.org/recording/" + row["id"],
              "musicbrainzArtistIds": ids, "recordingDisambiguation": row.get("disambiguation") or ""}
    length = row.get("length")
    result["duration"] = length / 1000 if isinstance(length, (int, float)) and length > 0 else 0
    genres = sorted(row.get("genres") or [], key=lambda g: -(g.get("count") or 0))
    result["genre"] = next((g["name"] for g in genres if g.get("name")), "Music")
    isrcs = sorted({v for raw in row.get("isrcs") or [] if isinstance(raw, str)
                    if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", v := raw.replace("-", "").upper())})
    if isrcs:
        result["isrc"], result["isrcs"] = isrcs[0], isrcs
    result["videos"], discogs = related_urls(row.get("relations") or [], artist, title)
    if discogs:
        result["discogsUrl"] = discogs
    return result


class RandomFeed:
    def __init__(self):
        self.buffer = []
        self.next_request = 0
        self.cooldown_until = 0
        self.seen = set()

    def request(self, path, **params):
        now = monotonic()
        if now < self.cooldown_until:
            raise RateLimit(int(self.cooldown_until - now) + 1)
        if now < self.next_request:
            sleep(self.next_request - now)
        # At most one request per second from the single catalog worker, including lookups.
        self.next_request = monotonic() + 1.1
        req = Request(API + path + "?" + urlencode(dict(params, fmt="json")),
                      headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urlopen(req, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            if exc.code in {429, 503}:
                delay = retry_seconds(exc.headers.get("Retry-After"))
                self.cooldown_until = monotonic() + delay
                raise RateLimit(delay) from exc
            raise

    def draw(self, known):
        # Each 20-bit bucket generally holds a few dozen recordings. A single search
        # fills several future draws across release dates, languages and genres.
        if not self.buffer:
            prefix = f"{random.getrandbits(20):05x}"
            rows = self.request("", query=f"rid:{prefix}*", limit=100).get("recordings", [])
            self.buffer = [r for r in rows if isinstance(r, dict)
                           and (r.get("id") or "").startswith(prefix)]
            random.shuffle(self.buffer)
        while self.buffer:
            row = self.buffer.pop()
            song = recording(row)
            if not song or song["musicbrainzId"] in known or song["musicbrainzId"] in self.seen:
                continue
            try:
                detail = self.request("/" + song["musicbrainzId"], inc="artist-credits isrcs genres url-rels")
            except HTTPError as error:
                if error.code in {404, 410}:  # The search index can lag deleted recordings.
                    continue
                raise
            except (URLError, TimeoutError):
                # The search row already contains the recording identity and credits.
                detail = {}
            song = recording({**row, **detail})
            if song and song["musicbrainzId"] not in self.seen and song["musicbrainzId"] not in known:
                self.seen.update((row["id"], song["musicbrainzId"]))
                return song
        return None
