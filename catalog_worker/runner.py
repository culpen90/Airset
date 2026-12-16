"""Isolated self-hosted catalog and retryable submissions through the GitHub CLI."""
import json
import subprocess
import sys
import time

from .contributions import MAX_BYTES, MAX_ROWS, TERMS, issue_for, parse, public_result
from .database import Database, encode, write
from .reviews import REPO


class Runner(Database):
    def __init__(self, root):
        super().__init__(root)
        if (self.root / "LICENSE.md").exists() or any("returnIssue" not in row for row in self.records.values()):
            raise SystemExit("Choose a separate --root for self-hosted results. Never upload the shared catalog.")

    def save(self, key, **row):
        # A result and its outstanding submission are the same atomic local write.
        super().save(key, returnIssue=None, **row)

    def acknowledge(self, rows, issue):
        write(self.root / "returned" / f"{issue}.json", encode({"issue": issue, "results": rows}) + "\n")
        for row in rows:
            key = row["songKey"]
            super().save(key, **{**self.records[key], "returnIssue": issue})


def api(path, payload=None):
    args = ["gh", "api", "--hostname", "github.com", path]
    if payload is not None:
        args += ["--method", "POST", "--input", "-"]
    try:
        result = subprocess.run(args, input=json.dumps(payload) if payload is not None else None,
                                text=True, capture_output=True, check=True, timeout=60)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise SystemExit("GitHub request failed. Check gh auth status --hostname github.com and retry "
                         "with 'python -m catalog_worker submit --contribute' using the same --root. "
                         "Unconfirmed results stay queued.") from exc


def batches(db):
    batch = []
    size = len(issue_for([])["body"].encode())
    for key, row in sorted(db.records.items()):
        if row["returnIssue"] is not None:
            continue
        try:
            result = public_result(row)
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise SystemExit(f"Result {key} failed public data validation. It remains queued for inspection.") from exc
        extra = len(encode(result).encode()) + 1
        if batch and (len(batch) == MAX_ROWS or size + extra > MAX_BYTES):
            yield batch
            batch = []
            size = len(issue_for([])["body"].encode())
        if size + extra > MAX_BYTES:
            raise SystemExit(f"Result {key} exceeds the submission limit. It remains queued.")
        batch.append(result)
        size += extra
    if batch:
        yield batch


def submit(db):
    sent = 0
    for index, rows in enumerate(batches(db)):
        if index:
            time.sleep(2)  # Space out content creation requests.
        payload = issue_for(rows)
        issue = api(f"repos/{REPO}/issues", payload)
        number = issue.get("number")
        if parse(issue) != rows or number < 1:
            raise SystemExit("GitHub did not confirm the complete submission. Results remain queued.")
        db.acknowledge(rows, number)
        sent += len(rows)
        print(f"Submitted {len(rows)} results to https://github.com/{REPO}/issues/{number}", flush=True)
    return sent


def run(args, batch):
    db = Runner(args.root)
    print(f"Submitting public catalog results to {REPO} under {TERMS}. "
          "Public reuse is CC BY-NC 4.0. Separate commercial permission goes to culpen90.", file=sys.stderr)
    if api("user").get("type") != "User":
        raise SystemExit("Sign in to github.com with your own GitHub account before running the worker.")
    sent = submit(db)
    if args.command == "run":
        batch(db, args)
        sent += submit(db)
    if sent:
        print(f"Local batch files are under {db.root / 'returned'}. Another account must review new matches.")
    else:
        print("No new catalog results to submit.")
