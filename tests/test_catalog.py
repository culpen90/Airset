import json
import tempfile
import unittest
from pathlib import Path

from catalog_worker.__main__ import process
from catalog_worker.database import Database
from catalog_worker.discogs import tracks
from catalog_worker.reviews import apply, ATTEST


def release(release_id=17, title="A Song"):
    return {"id": release_id, "artists": [{"artist_id": 21, "name": "Artist"}],
            "tracks": [{"track_idx": 0, "position": "A", "title": title, "duration": "3:00"}]}


def issue(review_id, number=1, decision="approve", user_type="User"):
    return {"title": f"Airset review: {decision} {review_id}", "number": number, "body": ATTEST,
            "user": {"login": "listener", "type": user_type}}


class CatalogTests(unittest.TestCase):
    def test_editions_share_a_key_and_named_mixes_remain_distinct(self):
        original = next(tracks(release()))
        self.assertEqual(original["songKey"], next(tracks(release(18, "A SONG")))["songKey"])
        self.assertNotEqual(original["songKey"], next(tracks(release(18, "A Song (Live)")))["songKey"])

    def test_gate_persists_across_jobs_and_counts_only_one_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root)
            draft = {"reviewId": "f" * 32, "title": "A Song"}
            db.save("a" * 64, status="pending", proposal=draft)
            ticket = issue(draft["reviewId"])
            apply(db, [{**ticket, "body": ATTEST.replace("[x]", "[ ]")}, issue(draft["reviewId"], user_type="Bot"),
                       {**ticket, "performed_via_github_app": {"name": "example"}},
                       {**ticket, "pull_request": {}}, issue("0" * 32)])
            db.export(root / "bundle.js")
            self.assertEqual(json.loads((root / "matches.json").read_text()), [])
            self.assertEqual(json.loads((root / "pending.json").read_text()), [draft])
            db = Database(root)
            apply(db, [ticket, issue(draft["reviewId"], 2, "reject")])
            second = {**draft, "reviewId": "e" * 32}
            db.save("b" * 64, status="pending", proposal=second)
            apply(db, [issue(second["reviewId"], 1), issue(second["reviewId"], 3, "reject")])
            db.export(root / "bundle.js")
            approved = json.loads((root / "matches.json").read_text())
            self.assertEqual(len(approved), 1)
            self.assertEqual(approved[0]["review"]["issue"], 1)
            self.assertEqual(json.loads((root / "pending.json").read_text()), [])
            self.assertEqual(json.loads((root / "reviewers.json").read_text()), [{"login": "listener", "reviews": 2}])

    def test_worker_only_proposes_and_keeps_temporary_media_credentials_out_of_git(self):
        song = next(tracks(release()))
        sample = {"title": "Artist – A Song", "provider": "youtube", "id": "9oKl99PEbHw",
                  "duration": 200, "qualityScore": .8, "audioScore": .8, "videoScore": .8,
                  "audioKbps": 180, "videoHeight": 1080, "audioUrl": "temporary-media",
                  "httpHeaders": {"Referer": "temporary-secret"}, "chapters": []}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root)
            process(db, song, 1, lambda s: ([sample], []), lambda *a, **kw: {
                "segments": [[5.2, 99], [110, 194]], "method": "reference", "confidence": 0.88})
            db.export(root / "bundle.js")
            row = Database(root).records[song["songKey"]]
            self.assertEqual(row["status"], "pending")
            self.assertNotIn("temporary-", json.dumps(row))
            self.assertEqual(json.loads((root / "matches.json").read_text()), [])
            self.assertEqual(row["proposal"]["musicSegments"], [[5.2, 99], [110, 194]])

class FeedTests(unittest.TestCase):
    def test_random_draws_share_one_page_and_skip_processed_keys(self):
        from unittest.mock import patch
        from catalog_worker.discogs import RandomFeed
        batch = {"rows": [{"row": release(i + 1, f"Track {i}")} for i in range(8)]}
        with patch("catalog_worker.discogs.read_rows", side_effect=[{"num_rows_total": 8}, batch]) as read:
            feed, seen = RandomFeed(), set()
            for _ in range(8):
                song = feed.draw(seen)
                self.assertNotIn(song["songKey"], seen)
                seen.add(song["songKey"])
        self.assertEqual(read.call_count, 2)

    def test_rate_limit_survives_a_fresh_worker(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from catalog_worker.discogs import FeedRateLimit
        from catalog_worker.__main__ import batch
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp))
            with patch("catalog_worker.__main__.RandomFeed.draw", side_effect=FeedRateLimit(900)) as draw:
                batch(db, SimpleNamespace(count=1, seconds=3))
                batch(Database(Path(tmp)), SimpleNamespace(count=1, seconds=3))
            self.assertEqual(draw.call_count, 1)
            self.assertTrue((db.root / "feed.json").is_file())
