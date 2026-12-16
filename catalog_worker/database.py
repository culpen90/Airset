"""Git-friendly song records. The change to a song and its review live together."""
from collections import Counter
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import tempfile

from .reviews import review_form


def write(path, content):
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        out.write(content)
    os.chmod(out.name, 0o644)
    os.replace(out.name, path)


@contextmanager
def exclusive(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


class Database:
    def __init__(self, root):
        self.root = Path(root)
        self.records = {}
        for file in sorted((self.root / "history").glob("*.jsonl")):
            for line in file.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                self.records[row["songKey"]] = row

    def save(self, key, **record):
        self.records[key] = dict(record, songKey=key)
        prefix = key[:2]
        lines = [encode(self.records[k]) + "\n" for k in sorted(self.records) if k.startswith(prefix)]
        write(self.root / "history" / (prefix + ".jsonl"), "".join(lines))

    def export(self, bundle):
        approved, pending, scores = [], [], Counter()
        for key in sorted(self.records):
            row = self.records[key]
            state = row["status"]
            if state == "pending":
                pending.append(row["proposal"])
            if state in ("approved", "rejected"):
                scores[row["review"]["login"]] += 1
            if state == "approved":
                approved.append(dict(row["proposal"], review=row["review"]))
        def array(rows):
            return "[\n" + ",\n".join(encode(row) for row in rows) + "\n]\n" if rows else "[]\n"
        write(self.root / "matches.json", array(approved))
        write(self.root / "pending.json", array(pending))
        write(self.root / "reviewers.json", array([{"login": login, "reviews": n} for login, n in
                                                  sorted(scores.items(), key=lambda v: (-v[1], v[0]))]))
        # Mac bundles inline scripts. Escaping '<' also handles literal HTML inside track titles.
        script = ("// Original catalog data by Airset and contributors · CC BY-NC 4.0 · see termsUrl for scope.\n"
                  "window.AirsetReviewForm = " + encode(review_form()) + ";\n"
                  "window.AirsetMatches = " + array(approved).rstrip() + ";\n")
        write(bundle, script.replace("<", "\\u003c"))
