import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from catalog_worker.musicbrainz import RandomFeed, RateLimit, recording

FIRST = "4a12f860-40af-4195-a8a4-1db9658fbc91"
SECOND = "4a12f860-40af-4195-a8a4-1db9658fbc92"
CREDIT = {"artist": {"id": "6e725ae1-2b81-40a3-9bc8-87bc97481093", "name": "A"}}


def row(identifier=FIRST):
    return {"id": identifier, "title": "Once Again", "artist-credit": [CREDIT], "length": 152540}


class MusicBrainzTests(unittest.TestCase):
    def test_recording_credits_version_and_durable_links(self):
        def rel(url):
            return {"target-type": "url", "url": {"resource": url}}
        song = recording(dict(row(), **{
            "artist-credit": [{**CREDIT, "name": "An Alias", "joinphrase": " feat. "}, {"name": "B"}],
            "disambiguation": "live, 2005", "genres": [{"name": "jazz", "count": 3}, {"name": "pop", "count": 1}],
            "isrcs": ["invalid", "us-aaa-20-12345", "USAAA2012345"],
            "relations": [rel("https://music.youtube.com/watch?v=9oKl99PEbHw&list=expire"),
                          rel("https://www.discogs.com/release/123-Release?token=x"),
                          rel("https://vimeo.com.evil.test/123"), rel("https://example.test/song.mp4")],
        }))
        self.assertEqual(song["artist"], "An Alias feat. B")
        self.assertEqual(song["duration"], 152.54)
        self.assertEqual(song["recordingDisambiguation"], "live, 2005")
        self.assertEqual(song["musicbrainzArtistIds"], [CREDIT["artist"]["id"]])
        self.assertEqual(song["isrcs"], ["USAAA2012345"])
        self.assertEqual(song["genre"], "jazz")
        self.assertEqual(song["musicbrainzUrl"], "https://musicbrainz.org/recording/" + FIRST)
        self.assertEqual(song["discogsUrl"], "https://www.discogs.com/release/123")
        self.assertEqual([v["uri"] for v in song["videos"]], ["https://www.youtube.com/watch?v=9oKl99PEbHw"])

    def test_uuid_bucket_filters_invalid_and_seen_recordings(self):
        feed = RandomFeed()
        # Duplicated rows should be considered only once even when the caller
        # groups its history by a cross-source key.
        first_page = {"recordings": [row(SECOND), row(FIRST), row(FIRST), row("bad ID")]}
        with patch("catalog_worker.musicbrainz.random.getrandbits", return_value=0x4a12f), \
             patch("catalog_worker.musicbrainz.random.shuffle"), \
             patch.object(feed, "request", side_effect=[first_page, row(SECOND)]) as api:
            self.assertEqual(feed.draw({FIRST})["musicbrainzId"], SECOND)
            self.assertEqual(api.call_count, 2)
            self.assertEqual(api.call_args_list[0].kwargs["query"], "rid:4a12f*")

    def test_rate_limit_and_client_identification(self):
        feed = RandomFeed()
        overloaded = HTTPError("https://musicbrainz.org", 503, "Busy", {"Retry-After": "65"}, None)
        with patch("catalog_worker.musicbrainz.urlopen", side_effect=overloaded) as open_url:
            with self.assertRaises(RateLimit) as error:
                feed.request("", query="rid:11111*")
            self.assertEqual(error.exception.delay, 65)
            with self.assertRaises(OSError):
                feed.request("", query="rid:22222*")
            self.assertEqual(open_url.call_count, 1)
            req = open_url.call_args.args[0]
            self.assertIn("github.com/culpen90/Airset", req.get_header("User-agent"))
            self.assertIn("fmt=json", req.full_url)

    def test_different_requests_are_paced(self):
        feed = RandomFeed()
        with patch("catalog_worker.musicbrainz.monotonic", return_value=2.0), \
             patch("catalog_worker.musicbrainz.sleep") as delay, \
             patch("catalog_worker.musicbrainz.urlopen", side_effect=lambda *a, **kw: io.BytesIO(json.dumps({}).encode())):
            feed.request("", query="rid:aaaaa*")
            feed.request("/" + FIRST, inc="isrcs")
            self.assertAlmostEqual(delay.call_args.args[0], 1.1)
