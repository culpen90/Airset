"""Run one bounded catalog batch from the repository root."""
import argparse
from collections import Counter
import os
from pathlib import Path
import time

from . import reviews, runner
from .contributions import IDENTITY, TERMS, fingerprint
from .database import Database, exclusive
from .feeds import Sources, origin


def identity(song):
    return {k: song[k] for k in IDENTITY if k in song}


def proposal(song, candidate, analysis, lookup_errors):
    duration = candidate["duration"]
    ranges = [[min(start, duration), min(end, duration)] for start, end in analysis["segments"]]
    ranges = [[a, b] for a, b in ranges if b > a]
    if not ranges:
        return None
    result = identity(song)
    for field in ("provider", "id", "duration", "audioKbps", "videoHeight", "audioScore", "videoScore", "qualityScore"):
        result[field] = candidate[field]
    if candidate.get("artwork", "").startswith("https://") and "?" not in candidate["artwork"]:
        result["artwork"] = candidate["artwork"]
    result.update(candidateTitle=candidate["title"], musicSegments=ranges, analysisMethod=analysis["method"],
                  confidence=analysis["confidence"], partialSearch=bool(lookup_errors))
    result["reviewId"] = fingerprint(result)[:32]
    return result


class LookupReport:
    """Count affected songs, including songs for which another provider supplied a match."""
    def __init__(self):
        self.causes = Counter()

    def record(self, errors):
        for cause in dict.fromkeys(errors):
            if not self.causes[cause]:
                print("Provider notice:", cause, flush=True)
            self.causes[cause] += 1


def process(db, song, attempts, discover, detect, report=None):
    from .segments import SegmentAnalysisError
    key = song["songKey"]
    # Record the claim first. Even an interrupted local run resumes with bounded backoff.
    retry = {"status": "deferred", "song": song, "attempts": attempts,
             "retryAfter": int(time.time()) + 3600 * 2 ** (attempts - 1)}
    db.save(key, **retry)
    ranked, errors = discover(song)
    for candidate in ranked:
        try:
            analysis = detect(candidate["audioUrl"], duration=candidate["duration"], song_duration=song["duration"],
                              headers=candidate["httpHeaders"], chapters=candidate["chapters"],
                              reference=candidate.get("referenceAudioUrl"), reference_headers=candidate.get("referenceHeaders"))
        except SegmentAnalysisError as error:
            errors.append(f"{candidate['provider']}: {error}")
            continue
        draft = proposal(song, candidate, analysis, errors)
        if draft:
            if report:
                report.record(errors)
            db.save(key, status="pending", proposal=draft)
            return "pending human review"
    if report:
        report.record(errors)
    if errors and attempts < 3:
        return "deferred"
    state = "unavailable" if errors else "unmatched"
    db.save(key, status=state, **{k: v for k, v in identity(song).items() if k != "songKey"})
    return state


def batch(db, args):
    from .providers import discover
    from .segments import detect_segments
    feed = Sources(db, sources=args.sources)
    # Final interrupted attempts are terminal once their lease expires.
    for key, row in list(db.records.items()):
        if (row["status"] == "deferred" and origin(row["song"]) in feed.adapters
                and row["attempts"] >= 3 and row["retryAfter"] <= time.time()):
            song = row["song"]
            db.save(key, status="unavailable", **{k: v for k, v in identity(song).items() if k != "songKey"})
    outcomes, samples = Counter(), Counter()
    report = LookupReport()
    deadline = time.monotonic() + args.seconds
    for _ in range(args.count):
        if time.monotonic() >= deadline:
            break
        due = next((r for r in db.records.values() if r["status"] == "deferred"
                    and origin(r["song"]) in feed.adapters
                    and r["retryAfter"] <= time.time() and r["attempts"] < 3), None)
        song = due["song"] if due else feed.draw()
        if not song:
            print("No fresh track in this draw.", flush=True)
            break
        print("Checking", song.get("metadataSource", "discogs"), song["artist"], "—", song["title"], flush=True)
        state = process(db, song, due["attempts"] + 1 if due else 1, discover, detect_segments, report)
        print(state, flush=True)
        outcomes[state] += 1
        samples[song.get("metadataSource", "discogs")] += 1
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print("## Catalog batch", file=out)
            print("\n| Metadata source | Songs checked |\n|---|---:|", file=out)
            for source in sorted(feed.adapters):
                print(f"| {source} | {samples[source]} |", file=out)
            print("\n| Outcome | Songs |\n|---|---:|", file=out)
            for outcome in ("pending human review", "deferred", "unmatched", "unavailable"):
                print(f"| {outcome} | {outcomes[outcome]} |", file=out)
            if report.causes:
                print("\n| Provider notice | Songs affected |\n|---|---:|", file=out)
                for cause, count in report.causes.most_common():
                    print(f"| {cause} | {count} |", file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="run", choices=["run", "submit", "review", "export", "close-reviews"])
    parser.add_argument("--contribute", action="store_true",
                        help=f"accept {TERMS} and submit results publicly to {reviews.REPO} via GitHub issues")
    parser.add_argument("--sources", nargs="+", choices=["discogs", "musicbrainz", "openmusic"],
                        help="limit metadata searches to the named sources")
    parser.add_argument("--root", type=Path, help="self-hosted working directory (default .airset-worker)")
    parser.add_argument("--bundle", type=Path, help="JavaScript output for the official catalog")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--seconds", type=int, default=210, help="stop starting songs after this many seconds")
    args = parser.parse_args()
    official = (os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REPOSITORY") == reviews.REPO
                and os.environ.get("GITHUB_REF") == "refs/heads/main"
                and os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"))
    if args.command == "submit" or (args.command == "run" and (not official or args.contribute)):
        if not args.contribute:
            parser.error(f"Self-hosted runs require returning the results. Read {TERMS} and add --contribute "
                         "to accept CC BY-NC 4.0 public reuse and commercial permission for culpen90.")
        if args.bundle:
            parser.error("Self-hosted runs save their results under --root, not in an app bundle.")
        args.root = args.root or Path(".airset-worker")
        with exclusive(args.root):
            runner.run(args, batch)
        return
    args.root = args.root or Path("catalog")
    args.bundle = args.bundle or Path("web/matches.js")
    with exclusive(args.root):
        db = Database(args.root)
        try:
            if args.command == "run":
                batch(db, args)
            elif args.command == "review":
                reviews.collect(db)
            elif args.command == "close-reviews":
                reviews.close_recorded(db)
        finally:
            db.export(args.bundle)


if __name__ == "__main__":
    main()
