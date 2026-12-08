"""Draw tracks from the public release dump, one random release then one track."""
import hashlib
import json
import random
import re
import unicodedata
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROWS = "https://datasets-server.huggingface.co/rows"
DATASET = {"dataset": "tompipe/discogs", "config": "releases_full", "split": "train"}


def read_rows(offset, length):
    url = ROWS + "?" + urlencode(dict(DATASET, offset=offset, length=length))
    request = Request(url, headers={"User-Agent": "AirsetCatalog/1.1 (+https://github.com/culpen90/Airset)"})
    with urlopen(request, timeout=20) as response:
        return json.load(response)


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

    def draw(self, known):
        if self.count is None:
            self.count = read_rows(0, 0)["num_rows_total"]
        for _ in range(12):
            page = read_rows(random.randrange(self.count), 1)
            for row in page["rows"]:
                if row.get("truncated_cells"):
                    continue
                choices = [song for song in tracks(row["row"]) if song["songKey"] not in known]
                if choices:
                    return random.choice(choices)
        return None
