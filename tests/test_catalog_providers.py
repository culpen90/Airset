import subprocess
import unittest
from unittest.mock import patch

from catalog_worker import providers as p


SONG = {"title": "Home", "artist": "North", "duration": 180}


class ProviderTests(unittest.TestCase):
    def test_recording_identity_and_version(self):
        self.assertTrue(p._matches(SONG, "Nörth — Home (Official Music Video)", "Film Company", duration=192))
        self.assertTrue(p._matches(SONG, "Home [HD]", "NorthVEVO"))
        self.assertFalse(p._matches(SONG, "Home", "The Northmen"))
        for title in ("Home Town", "Home (Acoustic)", "Home (Official Audio)", "Home (Live)", "Home Lyrics"):
            self.assertFalse(p._matches(SONG, "North — " + title, "North"), title)
        self.assertFalse(p._matches(SONG, "North — Home", "North", duration=80))
        self.assertTrue(p._matches(dict(SONG, title="Home (Live)"), "North - Home (Live)"))

    def test_reference_requires_artist_audio_and_compatible_duration(self):
        self.assertTrue(p._reference_match(SONG, "Home", "North - Topic", 185))
        self.assertTrue(p._reference_match(SONG, "North - Home (Official Audio)", "North", 181))
        self.assertFalse(p._reference_match(SONG, "Home", "North - Topic", 223))
        self.assertFalse(p._reference_match(SONG, "Home (Karaoke)", "North - Topic", 180))
        self.assertFalse(p._reference_match(SONG, "Home (Official Audio)", "Someone Else", 180))

    def test_hints_search_errors_and_canonical_ids(self):
        calls = []

        def search(provider, _):
            calls.append(provider)
            if provider == "vimeo":
                raise p.LookupFailed("unavailable")
            return [p._entry("youtube", "01234567890", "North - Home")]

        video = {"provider": "youtube", "id": "01234567890", "qualityScore": 0.75}
        with patch.object(p, "_search", side_effect=search), patch.object(p, "_inspect", return_value=video) as inspect:
            ranked, errors = p.discover(dict(SONG, videos=[
                {"uri": "https://youtu.be/01234567890", "title": "North - Home"},
                {"uri": "https://www.youtube.com.evil.invalid/watch?v=01234567890", "title": "North - Home"},
                {"uri": "https://vimeo.com/12345", "title": "North - Another Song"},
            ]))
        self.assertCountEqual(calls, ["youtube", "dailymotion", "vimeo"])
        self.assertEqual(ranked, [video])
        self.assertEqual(inspect.call_count, 1)
        self.assertEqual(errors, ["vimeo search: unavailable"])

    def test_equal_weight_penalizes_unbalanced_upload(self):
        def score(kbps, height):
            meta = {"id": "x123", "title": "North - Home", "duration": 180,
                    "formats": [{"url": "https://media.invalid/a", "vcodec": "none", "acodec": "opus", "abr": kbps},
                                {"url": "https://media.invalid/v", "vcodec": "avc1", "acodec": "none", "height": height}]}
            with patch.object(p, "_extract", return_value=meta), patch.object(p, "_has_moving_picture", return_value=True):
                return p._inspect(SONG, p._entry("dailymotion", "x123", "North - Home"))
        balanced, poor_audio, poor_picture = score(160, 1080), score(32, 2160), score(320, 240)
        self.assertGreater(balanced["qualityScore"], poor_audio["qualityScore"])
        self.assertGreater(balanced["qualityScore"], poor_picture["qualityScore"])
        a, v = balanced["audioScore"], balanced["videoScore"]
        self.assertAlmostEqual(balanced["qualityScore"], 2 / (1 / a + 1 / v))
        self.assertEqual(balanced["audioKbps"], 160)

    def test_static_cover_is_excluded_even_if_high_resolution(self):
        def frames(values):
            return b"".join(bytes([v]) * 768 for v in values)
        for sample, expected in [([44, 45, 44], False), ([44, 103, 12], True)]:
            done = subprocess.CompletedProcess([], 0, stdout=frames(sample))
            with patch.object(p, "_read", return_value=b"jpeg"), patch.object(p.subprocess, "run", return_value=done):
                self.assertEqual(p._has_moving_picture("youtube", "01234567890", [], 180), expected)


if __name__ == "__main__":
    unittest.main()
