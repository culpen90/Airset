import subprocess
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from catalog_worker import providers as p


SONG = {"title": "Home", "artist": "North", "duration": 180}


class ProviderTests(unittest.TestCase):
    def test_extractor_reports_only_fixed_causes(self):
        cases = [
            ("Sign in to confirm you’re not a bot", p.RunnerLimited, "runner sign-in bot check; cooling down"),
            ("Unable to download webpage: HTTP Error 429: Too Many Requests", p.RunnerLimited, "runner rate limited (HTTP 429); cooling down"),
            ("Private video. Sign in if you've been granted access", p.UploadUnavailable, "private upload"),
            ("WARNING: thumbnail request got HTTP Error 429\nERROR: Private video", p.UploadUnavailable, "private upload"),
            ("This video has been removed by the uploader", p.UploadUnavailable, "removed upload"),
            ("Video unavailable", p.LookupFailed, "provider reports video unavailable (cause unspecified)"),
            ("HTTP Error 403: Forbidden", p.LookupFailed, "HTTP 403"),
            ("No supported JavaScript runtime could be found. Requested format is not available", p.LookupFailed, "compatible JavaScript runtime missing"),
            ("n challenge solving failed: unable to load player", p.LookupFailed, "JavaScript player challenge failed"),
            ("Failed to download manifest: connection reset by peer", p.LookupFailed, "network connection failed"),
        ]
        for message, expected, label in cases:
            with self.subTest(message=message):
                error = p._extract_error((message + " https://media.invalid/?token=secret\nCookie: SID=secret").encode(), True)
                self.assertIs(type(error), expected)
                self.assertEqual(str(error), label)
        self.assertNotIsInstance(p._extract_error(b"HTTP Error 429", False), p.RunnerLimited)

    def test_only_runner_blocks_start_a_cooldown_and_other_providers_continue(self):
        private = subprocess.CompletedProcess([], 1, stderr=b"Private video")
        blocked = subprocess.CompletedProcess([], 1, stderr=b"Sign in to confirm you're not a bot")
        success = subprocess.CompletedProcess([], 0, stdout=b'{"id":"good"}')
        with patch.object(p, "_youtube_pause", (0, "")), \
             patch.object(p.time, "monotonic", side_effect=[100, 110, 110, 120, 205]), \
             patch.object(p.subprocess, "run", side_effect=[private, blocked, success, success]) as run:
            with self.assertRaises(p.UploadUnavailable):
                p._extract("--", p.WATCH["youtube"] + "01234567890")
            with self.assertRaises(p.RunnerLimited):
                p._extract("--", p.WATCH["youtube"] + "01234567891")
            with self.assertRaises(p.RunnerLimited):
                p._extract("--flat-playlist", "--", "ytsearch6:testing")
            self.assertEqual(p._extract("--", "https://vimeo.com/12345")["id"], "good")
            self.assertEqual(p._extract("--", p.WATCH["youtube"] + "01234567892")["id"], "good")
            self.assertEqual(run.call_count, 4)

    def test_song_coalesces_repeated_problems_and_can_finish_after_permanent_failures(self):
        entries = [p._entry("youtube", "0123456789" + str(i), "North - Home") for i in range(2)]
        def search(provider, _):
            return entries if provider == "youtube" else []
        with patch.object(p, "_search", side_effect=search):
            with patch.object(p, "_inspect", side_effect=p.LookupFailed("network connection failed")):
                self.assertEqual(p.discover(SONG), ([], ["youtube inspection: network connection failed (2 attempts)"]))
            with patch.object(p, "_inspect", side_effect=p.UploadUnavailable("private upload")):
                with redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(p.discover(SONG), ([], []))
                self.assertIn("youtube: private upload (2 attempts)", log.getvalue())

    def test_separate_recording_edition_must_appear_in_the_upload(self):
        live = dict(SONG, recordingDisambiguation="live at Leeds, 2001")
        self.assertFalse(p._matches(live, "North — Home (Official Music Video)", "North", track="Home"))
        self.assertFalse(p._matches(live, "North — Home live 2012", "North"))
        self.assertTrue(p._matches(live, "North — Home (live at Leeds 2001)", "North"))
        for edition in ("instrumental", "acoustic", "Ava remix"):
            version = dict(SONG, recordingDisambiguation=edition)
            self.assertFalse(p._matches(version, "North - Home", "North"))
            self.assertTrue(p._matches(version, "North - Home (" + edition + ")", "North"))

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
