"""Rotate live metadata sources and reconcile their identifiers before provider work."""
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import random
import re
import time
import unicodedata
from urllib.error import HTTPError

from .database import encode, write
from . import discogs


def words(value):
    value = unicodedata.normalize("NFKC", value or "").casefold().replace("&", " and ")
    return " ".join(re.findall(r"[^\W_]+", value))


def origin(song):
    if song.get("musicbrainzUrl"):
        return "musicbrainz"
    if song.get("openMusicUrl"):
        return "openmusic"
    return "discogs"


def key_for(source, song):
    if song.get("songKey"):
        return song["songKey"]
    identifier = song.get("musicbrainzId") or song.get("openMusicId") or song.get("openMusicUrl")
    if not identifier:
        raise ValueError("Song is missing its source identifier")
    return hashlib.sha256((source + "/" + str(identifier)).encode()).hexdigest()


def describe(row):
    return row.get("song") or row.get("proposal") or row


class Seen:
    def __init__(self, records):
        self.by_name = {}
        self.ids = set()
        for row in records.values():
            self.add(describe(row))

    def add(self, song):
        self.ids.add(song.get("songKey"))
        if song.get("musicbrainzId"):
            self.ids.add("mb:" + song["musicbrainzId"])
        if song.get("isrc") and song.get("artist"):
            self.ids.add(("isrc", song["isrc"], words(song["artist"]), words(song.get("title"))))
        name = words(song.get("artist")), words(song.get("title"))
        self.by_name.setdefault(name, []).append(song)

    def contains(self, song):
        if song["songKey"] in self.ids or ("mb:" + song.get("musicbrainzId", "")) in self.ids:
            return True
        name = words(song["artist"]), words(song["title"])
        if song.get("isrc") and ("isrc", song["isrc"], *name) in self.ids:
            return True
        for old in self.by_name.get(name, []):
            if origin(old) == origin(song) and origin(song) != "openmusic":
                continue  # Distinct native IDs can identify different performers or recordings.
            if song.get("isrc") and old.get("isrc") and song["isrc"] != old["isrc"]:
                continue
            a, b = song.get("trackSeconds", song.get("duration")), old.get("trackSeconds")
            if a and b and abs(a - b) > max(8, 0.05 * max(a, b)):
                continue
            if words(old.get("recordingDisambiguation")) != words(song.get("recordingDisambiguation")):
                continue
            return True
        return False


class Sources:
    def __init__(self, db, adapters=None, *, sources=None):
        if adapters is None:
            from . import musicbrainz, openmusic
            adapters = {"discogs": discogs.RandomFeed(), "musicbrainz": musicbrainz.RandomFeed(),
                        "openmusic": openmusic.RandomFeed()}
        if sources:
            adapters = {name: adapter for name, adapter in adapters.items() if name in sources}
        self.adapters = adapters
        names = list(adapters)
        random.shuffle(names)
        self.order = deque(names)
        self.path = db.root / "feed.json"
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {}
        if "retryAfter" in self.state:  # A cooldown saved by the original Discogs-only worker.
            self.state = {"discogs": self.state}
        self.seen = Seen(db.records)
        self.db = db

    def draw(self):
        # A repeated draw from one source should not consume a batch or hide the other sources.
        for _ in range(len(self.order) * 3):
            name = self.order[0]
            self.order.rotate(-1)
            state = self.state.setdefault(name, {})
            if state.get("retryAfter", 0) > time.time():
                continue
            try:
                song = self.adapters[name].draw(self.db.records)
            except (HTTPError, OSError, TimeoutError, ValueError, discogs.FeedRateLimit) as err:
                delay = getattr(err, "delay", 300)
                if isinstance(err, HTTPError):
                    retry = (err.headers or {}).get("Retry-After", "")
                    if retry.isdigit():
                        delay = max(delay, int(retry))
                state["retryAfter"] = int(time.time()) + delay
                state["lastError"] = ("HTTP " + str(err.code)) if isinstance(err, HTTPError) else type(err).__name__
                write(self.path, encode(self.state) + "\n")
                print(f"{name}: {state['lastError']}, cooling down for {delay}s.", flush=True)
                continue
            if not song:
                continue
            song["songKey"] = key_for(name, song)
            if self.seen.contains(song) or song["songKey"] in self.db.records:
                continue
            self.seen.add(song)
            timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self.state[name] = {"lastSampledAt": timestamp}
            write(self.path, encode(self.state) + "\n")
            song["metadataReadAt"] = timestamp
            song["metadataSource"] = name
            song["trackSeconds"] = song["duration"]
            return song
        return None
