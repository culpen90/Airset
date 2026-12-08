"""Draw live track metadata from the Openmusic Database publisher's public demo API.

Endpoint and field definitions: https://github.com/OatsCG/Openmusic-Server-Specs
Database attribution: https://github.com/OatsCG/OMDB
"""

import json
import random
import re
import string
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .feeds import key_for


API = "https://server.openmusic.app"
USER_AGENT = "AirsetCatalog/1.1 (+https://github.com/culpen90/Airset)"
MAX_RESPONSE = 2_000_000
PUBLIC_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _get(path, **params):
    url = API + path + ("?" + urlencode(params) if params else "")
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=15) as response:
            data = response.read(MAX_RESPONSE + 1)
    except HTTPError as error:
        if error.code in (429, 503):
            # Preserve both forms of Retry-After for the scheduler.
            from .musicbrainz import retry_seconds
            error.delay = retry_seconds(error.headers.get("Retry-After"))
        raise
    if len(data) > MAX_RESPONSE:
        raise OSError("Openmusic metadata response exceeded its size limit")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise OSError("Invalid Openmusic metadata response")
    return result


def recording(track, album=None, genre="Music"):
    if not isinstance(track, dict):
        return None
    source_album = track.get("Album") or album
    if not isinstance(source_album, dict):
        return None
    album_id = source_album.get("AlbumID")
    track_id = track.get("TrackID")
    if not all(isinstance(value, str) and PUBLIC_ID.fullmatch(value) for value in (track_id, album_id)):
        return None
    title = track.get("Title")
    if not isinstance(title, str) or not title.strip() or title.strip().casefold() == "untitled":
        return None
    names = [entry["Name"].strip() for entry in source_album.get("Artists") or []
             if isinstance(entry, dict) and isinstance(entry.get("Name"), str) and entry["Name"].strip()]
    if not names or any(n.casefold() in {"various", "various artists", "unknown artist"} for n in names):
        return None
    length = track.get("Length")
    return {"artist": ", ".join(dict.fromkeys(names)), "title": title.strip(),
            "duration": length if type(length) is int and length > 0 else 0, "genre": genre,
            "openMusicId": track_id, "openMusicUrl": API + "/album?" + urlencode({"id": album_id}),
            "videos": []}


class RandomFeed:
    def __init__(self):
        self.albums = []
        self.buffers = {True: [], False: []}
        self.search_next = bool(random.getrandbits(1))

    def _album_tracks(self):
        if not self.albums:
            shelves = _get("/explore").get("Shelves")
            if not isinstance(shelves, list):
                raise OSError("Openmusic did not return album shelves")
            albums = {}
            for shelf in shelves:
                if not isinstance(shelf, dict):
                    continue
                name = shelf.get("Title", "")
                if not isinstance(name, str):
                    continue
                genre = name[7:].strip() if name.startswith("Top in:") else "Music"
                for item in shelf.get("Albums") or []:
                    album_id = item.get("AlbumID") if isinstance(item, dict) else None
                    if isinstance(album_id, str) and PUBLIC_ID.fullmatch(album_id):
                        albums[album_id] = genre or "Music"
            self.albums = list(albums.items())
            random.shuffle(self.albums)
        if not self.albums:
            return []
        album_id, genre = self.albums.pop()
        album = _get("/album", id=album_id)
        return [recording(row, album, genre) for row in album.get("Tracks") or []]

    def _search_tracks(self):
        # /quick searches the broader catalog. Random short queries vary the result pool
        # across batches without loading a database dump on the hosted worker.
        prefix = "".join(random.choices(string.ascii_lowercase, k=3))
        result = _get("/quick", q=prefix)
        if not isinstance(result.get("Tracks"), list):
            raise OSError("Openmusic did not return search results")
        return [recording(row) for row in result["Tracks"]]

    def draw(self, known):
        for _ in range(3):
            search = self.search_next
            self.search_next = not search
            buffer = self.buffers[search]
            if not buffer:
                rows = self._search_tracks() if search else self._album_tracks()
                buffer.extend(song for song in rows if song)
                random.shuffle(buffer)
            while buffer:
                song = buffer.pop()
                if key_for("openmusic", song) not in known:
                    return song
        return None
