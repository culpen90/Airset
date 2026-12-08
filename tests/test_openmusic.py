import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from catalog_worker import openmusic
from catalog_worker.feeds import key_for


ALBUM = {"AlbumID": "MPREb_WCsmvx3FKY2", "Artists": [{"Name": "Dire Straits"}]}
TRACK = {"TrackID": "G2MI23H2JJVL32CNH3E7MJXCQK2ZNKP4", "Title": "Les Boys", "Length": 249}


class OpenmusicTests(unittest.TestCase):
    def test_preserves_credit_identity_and_timing(self):
        song = openmusic.recording(TRACK, ALBUM, "Rock")
        self.assertEqual((song["artist"], song["duration"], song["openMusicId"]),
                         ("Dire Straits", 249, TRACK["TrackID"]))
        self.assertEqual(song["openMusicUrl"], "https://server.openmusic.app/album?id=" + ALBUM["AlbumID"])
        self.assertIsNone(openmusic.recording(TRACK, {"Artists": [{"Name": "Various Artists"}], "AlbumID": "1"}))
        self.assertIsNone(openmusic.recording(dict(TRACK, Title=" "), ALBUM))

    def test_both_routes_and_recorded_track_deduplication(self):
        duplicate = openmusic.recording(TRACK, ALBUM, "Rock")
        known = {key_for("openmusic", duplicate): duplicate}
        other = dict(TRACK, Title="Tunnel of Love", TrackID="OMDB2", Album=ALBUM)
        responses = [{"Shelves": [{"Title": "Top in: Rock", "Albums": [ALBUM]}]},
                     dict(ALBUM, Tracks=[TRACK]), {"Tracks": [other]}]
        feed = openmusic.RandomFeed()
        feed.search_next = False
        with patch.object(openmusic, "_get", side_effect=responses) as read:
            song = feed.draw(known)
        self.assertEqual(song["openMusicId"], "OMDB2")
        self.assertEqual([c.args[0] for c in read.call_args_list], ["/explore", "/album", "/quick"])

    def test_rate_limit_delay_preserved(self):
        error = HTTPError(openmusic.API, 429, "Busy", {"Retry-After": "61"}, None)
        with patch.object(openmusic, "urlopen", side_effect=error), self.assertRaises(HTTPError) as failure:
            openmusic._get("/explore")
        self.assertEqual(failure.exception.delay, 61)


if __name__ == "__main__":
    unittest.main()
