import json
import tempfile
import unittest
from pathlib import Path

from catalog_worker.__main__ import process
from catalog_worker.database import Database
from catalog_worker.discogs import tracks
from catalog_worker.reviews import apply, ATTEST, GRANT, review_form


def release(release_id=17, title="A Song"):
    return {"id": release_id, "artists": [{"artist_id": 21, "name": "Artist"}],
            "tracks": [{"track_idx": 0, "position": "A", "title": title, "duration": "3:00"}]}


def issue(review_id, number=1, decision="approve", user_type="User"):
    return {"title": f"Airset review: {decision} {review_id}", "number": number, "body": ATTEST + "\n" + GRANT,
            "user": {"login": "listener", "type": user_type}}


class CatalogTests(unittest.TestCase):
    def test_provider_notices_report_the_cause_once_and_count_each_affected_song(self):
        from unittest.mock import patch
        from catalog_worker.__main__ import LookupReport
        report = LookupReport()
        with patch("builtins.print") as emit:
            report.record(["youtube cooldown", "youtube cooldown"])
            report.record(["youtube cooldown"])
        self.assertEqual(emit.call_count, 1)
        self.assertEqual(report.causes["youtube cooldown"], 2)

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
            apply(db, [issue(draft["reviewId"], user_type="Bot"),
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
            self.assertEqual(approved[0]["review"]["termsVersion"], 1)
            self.assertEqual(Database(root).records["b" * 64]["review"]["termsVersion"], 1)
            self.assertEqual(json.loads((root / "pending.json").read_text()), [])
            self.assertEqual(json.loads((root / "reviewers.json").read_text()), [{"login": "listener", "reviews": 2}])

    def test_reviews_require_listening_and_both_grants_before_earning_credit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root)
            for digit, decision in (("1", "approve"), ("2", "reject")):
                key = digit * 64
                draft = {"reviewId": digit * 32}
                db.save(key, status="pending", proposal=draft)
                ticket = issue(draft["reviewId"], decision=decision)
                for body in (None, ATTEST, GRANT, ATTEST.replace("[x]", "[ ]") + "\n" + GRANT,
                             ATTEST + "\n" + GRANT.replace("[x]", "[ ]"),
                             ATTEST + "\n> " + GRANT, "```\n" + ticket["body"] + "\n```",
                             ticket["body"].replace("culpen90", "anyone"),
                             ticket["body"].replace("BY-NC", "BY"), ticket["body"].replace("v1", "v2")):
                    with self.subTest(decision=decision, body=body):
                        apply(db, [{**ticket, "body": body}])
                        self.assertEqual(db.records[key]["status"], "pending")
            db.export(root / "bundle.js")
            self.assertEqual(json.loads((root / "reviewers.json").read_text()), [])
            self.assertEqual(json.loads((root / "matches.json").read_text()), [])

            # Edits to older forms can add the grant without making a duplicate issue.
            edited = issue("2" * 32, decision="reject")
            edited["body"] = "\r\n".join(review_form()["checks"]).replace("[ ]", "[X]")
            apply(db, [edited])
            self.assertEqual(Database(root).records["2" * 64]["status"], "rejected")

    def test_export_keeps_existing_receipts_and_bundles_the_current_unchecked_form(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root)
            original = {"login": "culpen90", "issue": 1}
            db.save("a" * 64, status="approved", proposal={"title": "</script>"}, review=original)
            db.export(root / "bundle.js")
            self.assertEqual(json.loads((root / "matches.json").read_text())[0]["review"], original)
            script = (root / "bundle.js").read_text()
            self.assertNotIn("</script>", script)
            self.assertIn("CC BY-NC 4.0", script)
            form = next(line for line in script.splitlines() if line.startswith("window.AirsetReviewForm = "))
            self.assertEqual(json.loads(form.split(" = ", 1)[1][:-1]), review_form())
            bundled = Path(__file__).parents[1] / "web" / "matches.js"
            self.assertIn(form, bundled.read_text().splitlines())

    def test_documented_upgrade_for_old_forms_matches_the_worker(self):
        readme = Path(__file__).parents[1] / "README.md"
        self.assertIn(GRANT, readme.read_text().splitlines())

    def test_duplicate_approval_issues_close_after_one_persisted_vote(self):
        from unittest.mock import call, patch
        from catalog_worker.reviews import close_recorded
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root)
            review_id = "a" * 32
            db.save("b" * 64, status="pending", proposal={"reviewId": review_id})
            submissions = [issue(review_id, 1), issue(review_id, 2), issue("c" * 32, 3)]
            apply(db, submissions)
            fresh = Database(root)
            fresh.export(root / "bundle.js")
            self.assertEqual(fresh.records["b" * 64]["review"]["issue"], 1)
            self.assertEqual(json.loads((root / "reviewers.json").read_text()), [{"login": "listener", "reviews": 1}])
            with patch("catalog_worker.reviews.github", side_effect=[submissions, {}, {}]) as api:
                close_recorded(fresh)
            self.assertEqual(api.call_args_list[1:], [
                call("issues/1", body={"state": "closed"}),
                call("issues/2", body={"state": "closed"}),
            ])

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
        from unittest.mock import Mock
        from catalog_worker.discogs import FeedRateLimit
        from catalog_worker.feeds import Sources
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp))
            adapter = Mock()
            adapter.draw.side_effect = FeedRateLimit(900)
            for _ in range(2):
                self.assertIsNone(Sources(db, {"discogs": adapter}).draw())
            self.assertEqual(adapter.draw.call_count, 1)

    def test_metadata_sources_share_a_song_but_keep_versions(self):
        from catalog_worker.feeds import Seen, key_for
        base = {"artist": "North & South", "title": "Home", "trackSeconds": 185, "genre": "Music",
                "openMusicUrl": "https://server.openmusic.app/album?id=abc", "openMusicId": "source-id"}
        seen = Seen({})
        seen.add(dict(base, songKey=key_for("openmusic", base)))
        song = {"songKey": "x", "artist": "North and South", "title": "Home", "duration": 186}
        self.assertTrue(seen.contains(song))
        self.assertFalse(seen.contains(dict(song, title="Home (Live)")))
        self.assertFalse(seen.contains(dict(song, duration=411)))
        self.assertFalse(seen.contains(dict(song, recordingDisambiguation="different take")))

    def test_one_unavailable_feed_allows_another_live_source(self):
        from unittest.mock import Mock
        from catalog_worker.feeds import Sources
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp))
            down, live = Mock(), Mock()
            down.draw.side_effect = OSError("offline")
            live.draw.return_value = {"artist": "North", "title": "Home", "duration": 184, "genre": "Music",
                                      "musicbrainzId": "id", "musicbrainzUrl": "https://musicbrainz.org/recording/id"}
            feed = Sources(db, {"discogs": down, "musicbrainz": live})
            while feed.order[0] != "discogs":
                feed.order.rotate()
            row = feed.draw()
            self.assertEqual(row["metadataSource"], "musicbrainz")
            state = json.loads((db.root / "feed.json").read_text())
            self.assertIn("retryAfter", state["discogs"])
            self.assertEqual(state["musicbrainz"]["lastSampledAt"], row["metadataReadAt"])
