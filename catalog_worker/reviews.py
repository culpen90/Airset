"""Read human decisions. Only the server reads the GitHub token."""
from datetime import datetime, timezone
import json
import os
import re
from urllib.request import Request, urlopen

TITLE = re.compile(r"Airset review: (approve|reject) ([0-9a-f]{32})")
ATTEST = "- [x] I checked the recording and its proposed audio cuts."
REPO = "culpen90/Airset"


def github(path, *, body=None):
    req = Request("https://api.github.com/repos/" + REPO + "/" + path,
                  data=None if body is None else json.dumps(body).encode(),
                  method="GET" if body is None else "PATCH",
                  headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                           "Content-Type": "application/json", "Accept": "application/vnd.github+json",
                           "User-Agent": "AirsetCatalog/1.1"})
    with urlopen(req, timeout=20) as response:
        return json.load(response)


def apply(db, issues):
    proposals = {r["proposal"]["reviewId"]: r for r in db.records.values() if "proposal" in r}
    for issue in issues:
        match = TITLE.fullmatch(issue.get("title") or "")
        if not match or "pull_request" in issue or issue.get("performed_via_github_app"):
            continue
        user = issue["user"]
        if user["type"] != "User" or ATTEST not in (issue.get("body") or "").splitlines():
            continue
        decision, review_id = match.groups()
        row = proposals.get(review_id)
        if not row or row["status"] != "pending":
            continue
        already_used = any(r.get("review", {}).get("issue") == issue["number"] for r in db.records.values())
        if already_used:
            continue
        receipt = {"login": user["login"], "issue": issue["number"], "at": datetime.now(timezone.utc).isoformat()}
        db.save(row["songKey"], status="approved" if decision == "approve" else "rejected",
                proposal=row["proposal"], review=receipt)
        proposals.pop(review_id)
        print(f"Recorded {decision} from review #{issue['number']}", flush=True)


def collect(db):
    # Read oldest submissions first. A failing push leaves the issue open for the next job.
    page = 1
    while True:
        batch = github(f"issues?state=open&sort=created&direction=asc&per_page=100&page={page}")
        apply(db, batch)
        if len(batch) < 100:
            return
        page += 1


def close_recorded(db):
    # Only called after a successful Git push. Recover even if the previous job died after pushing.
    recorded = {r["proposal"]["reviewId"] for r in db.records.values() if "review" in r}
    page, numbers = 1, []
    while True:
        batch = github(f"issues?state=open&per_page=100&page={page}")
        for issue in batch:
            match = TITLE.fullmatch(issue.get("title") or "")
            if match and "pull_request" not in issue and match[2] in recorded:
                numbers.append(issue["number"])
        if len(batch) < 100:
            break
        page += 1
    for number in numbers:
        github(f"issues/{number}", body={"state": "closed"})
