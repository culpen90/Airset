"""Exercise both sides of the public issue transport without posting anything."""
from argparse import Namespace
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

from catalog_worker import contributions as data, reviews, runner
from catalog_worker.__main__ import main, process
from catalog_worker.database import Database
from catalog_worker.feeds import Sources, key_for


def song(identifier="one"):
    row = {"artist": "Artist", "title": f"Song {identifier}", "metadataSource": "openmusic",
           "trackSeconds": 180, "metadataReadAt": "2026-12-14T15:04:02+00:00",
           "openMusicId": identifier, "openMusicUrl": "https://server.openmusic.app/album?id=album"}
    return dict(row, songKey=key_for("openmusic", row))


def match(identifier="one"):
    return dict(song(identifier), status="pending", provider="youtube", id="9oKl99PEbHw",
                candidateTitle="Artist - Song", duration=187, musicSegments=[[2, 48], [50, 184]],
                audioScore=.8, videoScore=.8, qualityScore=.8, analysisMethod="classifier",
                audioKbps=180, videoHeight=1080, confidence=.83, partialSearch=False)


def issue(rows, number=17):
    return dict(data.issue_for(rows), number=number, user={"type": "User", "login": "runner", "id": 35})


class WorkerContributions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.local = self.root / "local"
        self.shared = self.root / "shared"
        self.args = Namespace(root=self.local, command="run")

    def test_end_to_end_submission_review_and_close(self):
        # Exercise the same generation, submission and issue collectors used in production.
        def batch(db, args):
            candidate = {**match(), "title": "Artist - Song", "audioUrl": "temporary-secret",
                         "httpHeaders": {"Authorization": "temporary-secret"}, "chapters": [],
                         "artwork": "https://example.com/temporary-secret"}
            process(db, dict(song(), duration=180), 1, lambda _: ([candidate], []), lambda *a, **k: {
                "segments": [[2, 48], [50, 184]], "method": "classifier", "confidence": .83})

        incoming = issue([match()])
        with patch.object(runner, "api", side_effect=[incoming["user"], incoming]) as api:
            runner.run(self.args, batch)
            self.assertEqual(api.call_args_list, [call("user"), call("repos/culpen90/Airset/issues",
                                                                  data.issue_for([match()]))])
        local = runner.Runner(self.local)
        self.assertEqual(local.records[song()["songKey"]]["returnIssue"], 17)
        self.assertEqual(list(runner.batches(local)), [])
        returned = (self.local / "returned/17.json").read_text()
        self.assertNotIn("temporary-secret", returned)
        self.assertEqual(json.loads(returned)["results"], [match()])

        db = Database(self.shared)
        with patch.object(reviews, "github", return_value=[incoming]):
            reviews.collect(db)
        db = Database(self.shared)
        db.export(self.root / "bundle.js")
        pending, = json.loads((self.shared / "pending.json").read_text())
        self.assertEqual(pending["contribution"]["login"], "runner")
        self.assertEqual(json.loads((self.shared / "matches.json").read_text()), [])
        self.assertEqual(json.loads((self.shared / "reviewers.json").read_text()), [])

        vote = {"title": f"Airset review: approve {pending['reviewId']}", "number": 21,
                "body": reviews.ATTEST + "\n" + reviews.GRANT, "user": dict(incoming["user"], login="renamed")}
        reviews.apply(db, [vote])
        self.assertEqual(db.records[pending["songKey"]]["status"], "pending")
        reviews.apply(db, [dict(vote, user={"type": "User", "login": "listener", "id": 45})])
        data.collect(db, [incoming, issue([match()], 23)])
        db.export(self.root / "bundle.js")
        approved, = json.loads((self.shared / "matches.json").read_text())
        self.assertEqual(approved["review"]["login"], "listener")
        self.assertEqual(approved["contribution"]["issue"], 17)
        self.assertEqual(len(list((self.shared / "contributions").glob("*.json"))), 1)
        with patch.object(reviews, "github", side_effect=[[incoming, issue([match("other")], 99)], {}]) as api:
            reviews.close_recorded(db)
        self.assertEqual(api.call_args_list[1:], [call("issues/17", body={"state": "closed"})])

    def test_all_outcomes_return_but_cannot_poison_local_search_or_overwrite_records(self):
        db = Database(self.shared)
        db.save(song()["songKey"], status="rejected", proposal={"reviewId": "f" * 32},
                review={"login": "listener", "issue": 2})
        before = dict(db.records)
        rows = [match(), *(dict(song(status), status=status) for status in ("deferred", "unmatched", "unavailable"))]
        data.collect(db, [issue(rows)])
        self.assertEqual(Database(self.shared).records, before)
        receipt = json.loads(data.receipt_path(db, rows).read_text())
        self.assertEqual(receipt["results"], rows)
        self.assertEqual(receipt["termsVersion"], 1)
        self.assertEqual(receipt["issue"], 17)

    def test_rejects_forged_or_incomplete_batches_as_a_unit(self):
        good = issue([match()])
        bad = [dict(good, user={**good["user"], "type": "Bot"}), dict(good, pull_request={}),
               dict(good, performed_via_github_app={"name": "app"}), dict(good, title=data.PREFIX+"../bad"),
               dict(good, body=good["body"].replace("[x]", "[ ]")), issue([]), issue([match(), match()]),
               dict(good, body=good["body"].replace("culpen90", "nobody")),
               dict(good, body=good["body"].replace("Song", "other")),
               dict(good, body=data.HEADER + "[" * 3000 + "]" * 3000 + data.FOOTER)]
        for update in ({"review": {}}, {"contribution": {}}, {"reviewId": "a"*32}, {"status": "approved"},
                       {"songKey": "b"*64}, {"provider": "unknown"}, {"id": "bad/path"},
                       {"partialSearch": 1}, {"audioScore": False}, {"confidence": 5}, {"qualityScore": .1},
                       {"title": ""}, {"artist": "A\u2028B"}, {"analysisMethod": "fake"},
                       {"openMusicUrl": "https://untrusted.example/"}, {"artwork": "https://untrusted.example/"},
                       {"musicSegments": [[-1, 5]]}, {"musicSegments": [[8, 7]]}, {"musicSegments": [[0, 188]]},
                       {"musicSegments": [[0, 5], [4, 7]]}, {"musicSegments": []}, {"duration": "not a number"}):
            bad.append(issue([match(), dict(match("other"), **update)]))
        for item in bad:
            self.assertIsNone(data.parse(item), str(item)[:300])
        db = Database(self.shared)
        data.collect(db, bad)
        self.assertEqual(db.records, {})
        self.assertFalse((self.shared / "contributions").exists())

    def test_queued_results_survive_restart_and_retries_precede_new_work(self):
        local = runner.Runner(self.local)
        record = dict(song(), duration=180, videos=[{"uri": "temporary-secret"}],
                      title="Song one\nhttps://example.com/temporary-secret")
        key = record["songKey"]
        local.save(key, status="deferred", attempts=1, retryAfter=100, song=record)
        rows, = list(runner.batches(local))
        self.assertEqual(rows[0]["title"], "Song one [link]")
        self.assertNotIn("temporary-secret", str(rows))
        self.assertNotIn("retryAfter", str(rows))
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("gh", 60)):
            with self.assertRaisesRegex(SystemExit, "stay queued"):
                runner.submit(local)
        with patch.object(runner, "api", return_value=issue([match()])):
            with self.assertRaisesRegex(SystemExit, "remain queued"):
                runner.submit(runner.Runner(self.local))
        with patch.object(runner, "api", side_effect=[{"type": "User"}, issue(rows)]):
            runner.run(self.args, lambda db, args: self.assertEqual(db.records[key]["returnIssue"], 17))
        local = runner.Runner(self.local)
        local.save(key, status="pending", proposal=match())
        self.assertEqual(list(runner.batches(local)), [[match()]])

    def test_batches_are_bounded_by_encoded_size_and_count(self):
        db = runner.Runner(self.local)
        for i in range(105):
            record = dict(song(str(i)), status="unmatched", returnIssue=None)
            db.records[record["songKey"]] = record
        self.assertEqual([len(rows) for rows in runner.batches(db)], [100, 5])
        for record in db.records.values():
            record["artist"] = "北" * 990
        chunks = list(runner.batches(db))
        self.assertGreater(len(chunks), 2)
        self.assertEqual(sum(map(len, chunks)), 105)
        for rows in chunks:
            self.assertEqual(data.parse(issue(rows)), rows)
        self.assertIsNone(data.parse(issue(chunks[0] + chunks[1])))

    def test_partial_delivery_retries_only_unconfirmed_chunks(self):
        db = runner.Runner(self.local)
        for identifier in ("one", "two"):
            row = song(identifier)
            db.save(row.pop("songKey"), status="unmatched", **row)
        with patch.object(runner, "MAX_ROWS", 1), patch("time.sleep"):
            first, second = list(runner.batches(db))
            with patch.object(runner, "api", side_effect=[issue(first), SystemExit("offline")]):
                with self.assertRaisesRegex(SystemExit, "offline"):
                    runner.submit(db)
            db = runner.Runner(self.local)
            self.assertEqual(list(runner.batches(db)), [second])
            with patch.object(runner, "api", return_value=issue(second, 18)):
                self.assertEqual(runner.submit(db), 1)
            self.assertEqual(list(runner.batches(runner.Runner(self.local))), [])

    def test_provider_ids_and_canonical_public_metadata(self):
        identity = {"artist": "Artist", "title": "Song", "trackSeconds": 120,
                    "metadataReadAt": "2026-12-14T15:04:02+00:00", "status": "unmatched"}
        mbid = "1aaa7af7-8464-4876-ab81-584d7423ed56"
        recording = dict(identity, metadataSource="musicbrainz", musicbrainzId=mbid,
                         musicbrainzUrl="https://musicbrainz.org/recording/" + mbid)
        recording["songKey"] = key_for("musicbrainz", recording)
        release = dict(identity, metadataSource="discogs", discogsUrl="https://www.discogs.com/release/12",
                       songKey="a" * 64)
        rows = [release, recording, match()]
        self.assertEqual(data.parse(issue(rows)), rows)
        for bad in (dict(release, discogsUrl="https://example.com/release/12"),
                    dict(recording, musicbrainzUrl="https://musicbrainz.org/recording/other"),
                    dict(recording, isrc="invalid"), dict(release, metadataSource="unknown")):
            self.assertIsNone(data.parse(issue([bad])))

    def test_consent_and_authentication_required_before_analysis(self):
        with patch.dict("os.environ", {}, clear=True), patch("catalog_worker.__main__.batch") as batch:
            with patch("sys.argv", ["worker", "run"]), redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit):
                    main()
                self.assertIn("--contribute", error.getvalue())
            with patch("sys.argv", ["worker", "run", "--contribute", "--root", str(self.local)]):
                with patch.object(runner, "api", return_value={"type": "Bot"}), self.assertRaises(SystemExit):
                    main()
            batch.assert_not_called()
            with patch.object(runner, "api", return_value={"type": "User"}) as api:
                with patch("sys.argv", ["worker", "submit", "--contribute", "--root", str(self.local)]):
                    main()
                api.assert_called_once_with("user")
                batch.assert_not_called()

    def test_only_the_official_workflow_can_skip_issue_submission(self):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": "culpen90/Airset",
               "GITHUB_EVENT_NAME": "schedule", "GITHUB_REF": "refs/heads/main"}
        args = ["worker", "run", "--root", str(self.shared), "--bundle", str(self.root / "bundle.js")]
        with patch("sys.argv", args), patch("catalog_worker.__main__.batch") as batch:
            with patch.dict("os.environ", env):
                main()
            batch.assert_called_once()
            for field, value in (("GITHUB_REPOSITORY", "other/Airset"), ("GITHUB_REF", "refs/heads/fork"),
                                 ("GITHUB_EVENT_NAME", "issues")):
                with patch.dict("os.environ", {**env, field: value}), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main()

    def test_isolation_and_metadata_source_selection(self):
        db = Database(self.shared)
        db.save("a"*64, status="unmatched")
        with self.assertRaises(SystemExit):
            runner.Runner(self.shared)
        feed = Sources(db, sources=["discogs"])
        self.assertEqual(list(feed.adapters), ["discogs"])
