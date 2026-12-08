"""Run one bounded catalog batch from the repository root."""
import argparse
import hashlib
import json
from pathlib import Path
import time

from . import reviews
from .database import Database, encode, exclusive, write
from .discogs import FeedRateLimit, RandomFeed


def proposal(song, candidate, analysis, lookup_errors):
    duration = candidate["duration"]
    ranges = [[min(start, duration), min(end, duration)] for start, end in analysis["segments"]]
    ranges = [[a, b] for a, b in ranges if b > a]
    if not ranges:
        return None
    result = {k: song[k] for k in ("songKey", "title", "artist", "genre", "discogsUrl")}
    for field in ("provider", "id", "duration", "audioKbps", "videoHeight", "audioScore", "videoScore", "qualityScore"):
        result[field] = candidate[field]
    if candidate.get("artwork", "").startswith("https://") and "?" not in candidate["artwork"]:
        result["artwork"] = candidate["artwork"]
    result.update(candidateTitle=candidate["title"], musicSegments=ranges, analysisMethod=analysis["method"],
                  confidence=analysis["confidence"], partialSearch=bool(lookup_errors))
    result["reviewId"] = hashlib.sha256(encode(result).encode()).hexdigest()[:32]
    return result


def process(db, song, attempts, discover, detect):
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
            db.save(key, status="pending", proposal=draft)
            return "pending human review"
    if errors:
        print("Incomplete searches:", ", ".join(errors[:6]), flush=True)
    if errors and attempts < 3:
        return "deferred"
    state = "unavailable" if errors else "unmatched"
    db.save(key, status=state, discogsUrl=song["discogsUrl"], artist=song["artist"], title=song["title"])
    return state


def batch(db, args):
    from .providers import discover
    from .segments import detect_segments
    feed = RandomFeed()
    cooldown = db.root / "feed.json"
    resume = json.loads(cooldown.read_text()).get("retryAfter", 0) if cooldown.exists() else 0
    # Final interrupted attempts are terminal once their lease expires.
    for key, row in list(db.records.items()):
        if row["status"] == "deferred" and row["attempts"] >= 3 and row["retryAfter"] <= time.time():
            song = row["song"]
            db.save(key, status="unavailable", discogsUrl=song["discogsUrl"], artist=song["artist"], title=song["title"])
    deadline = time.monotonic() + args.seconds
    for _ in range(args.count):
        if time.monotonic() >= deadline:
            break
        due = next((r for r in db.records.values() if r["status"] == "deferred"
                    and r["retryAfter"] <= time.time() and r["attempts"] < 3), None)
        if not due and time.time() < resume:
            print("Feed cooldown in effect. The next eligible batch will resume.", flush=True)
            break
        try:
            song = due["song"] if due else feed.draw(db.records)
        except FeedRateLimit as limit:
            write(cooldown, encode({"retryAfter": int(time.time()) + limit.delay}) + "\n")
            print(f"{limit} Saved this batch for the next run.", flush=True)
            break
        if not song:
            print("No fresh track in this draw.", flush=True)
            break
        print("Checking", song["artist"], "—", song["title"], flush=True)
        state = process(db, song, due["attempts"] + 1 if due else 1, discover, detect_segments)
        print(state, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="run", choices=["run", "review", "export", "close-reviews"])
    parser.add_argument("--root", type=Path, default=Path("catalog"))
    parser.add_argument("--bundle", type=Path, default=Path("web/matches.js"))
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--seconds", type=int, default=210, help="stop starting songs after this many seconds")
    args = parser.parse_args()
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
