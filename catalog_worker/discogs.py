"""Draw tracks from the public release dump, one random release then one track."""
from email.utils import parsedate_to_datetime
import hashlib
import json
import random
import re
import unicodedata
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROWS = "https://datasets-server.huggingface.co/rows"
DATASET = {"dataset": "tompipe/discogs", "config": "releases_full", "split": "train"}


def read_rows(offset, length):
    url = ROWS + "?" + urlencode(dict(DATASET, offset=offset, length=length))
    request = Request(url, headers={"User-Agent": "AirsetCatalog/1.1 (+https://github.com/culpen90/Airset)"})
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code != 429:
            raise
        # Both delta seconds and an HTTP date are valid Retry-After values.
        retry = error.headers.get("Retry-After", "")
        try:
            wait = int(retry)
        except ValueError:
            try:
                wait = int(parsedate_to_datetime(retry).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError):
                wait = 300
        raise FeedRateLimit(max(1, wait)) from error


class FeedRateLimit(Exception):
    def __init__(self, delay):
        self.delay = delay
        super().__init__(f"Discogs dump mirror requested a {delay}s cooldown.")


def seconds(value):
    if not re.fullmatch(r"\d{1,3}(?::[0-5]\d){1,2}", value or ""):
        return 0
    total = 0
    for field in value.split(":"):
        total = total * 60 + int(field)
    return total


def tracks(release):
    artists = release.get("artists") or []
    children = {t["parent_idx"] for t in release["tracks"] if t.get("parent_idx") is not None}
    for track in release["tracks"]:
        if not track.get("position") or track["track_idx"] in children:
            continue
        credits = track.get("artists") or artists
        if not credits or any(a["name"] in {"Various", "Unknown Artist"} for a in credits):
            continue
        title = (track.get("title") or "").strip()
        if not title or title.casefold() == "untitled":
            continue
        artist = " ".join(part for a in credits for part in
                          (re.sub(r" \(\d+\)$", "", a["name"]), a.get("join")) if part).strip()
        # Discogs artist IDs survive spelling changes across editions. Retain mix/version titles.
        identity = [sorted(str(a.get("artist_id") or a["name"]) for a in credits),
                    " ".join(unicodedata.normalize("NFKC", title).casefold().split())]
        song_key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        yield {"songKey": song_key, "artist": artist, "title": title,
               "duration": seconds(track.get("duration")), "genre": next(iter(release.get("genres") or []), "Music"),
               "discogsUrl": f"https://www.discogs.com/release/{int(release['id'])}",
               "videos": [{"uri": v["src"], "title": v.get("title") or "", "embed": v.get("embed", True)}
                          for v in release.get("videos") or [] if v.get("src") and v.get("embed") is not False]}


class RandomFeed:
    def __init__(self):
        self.count = None
        self.buffer = []

    def draw(self, known):
        if self.count is None:
            self.count = read_rows(0, 0)["num_rows_total"]
        # One HTTP request fills several draws. Shuffle the releases within each
        # randomly located page and take at most one song per release.
        for _ in range(6):
            while self.buffer:
                row = self.buffer.pop()
                if row.get("truncated_cells"):
                    continue
                choices = [song for song in tracks(row["row"]) if song["songKey"] not in known]
                if choices:
                    return random.choice(choices)
            length = min(8, self.count)
            if not length:
                return None
            offset = random.randrange(self.count - length + 1)
            self.buffer = list(read_rows(offset, length)["rows"])
            random.shuffle(self.buffer)
        return None
