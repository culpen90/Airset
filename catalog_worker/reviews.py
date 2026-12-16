"""Read human decisions. Only the server reads the GitHub token."""
from datetime import datetime, timezone
import json
import os
import re
from urllib.request import Request, urlopen

TITLE = re.compile(r"Airset review: (approve|reject) ([0-9a-f]{32})")
REPO = "culpen90/Airset"
TERMS_VERSION = 1
# Keep the terms a reviewer saw tied to the release that introduced this version.
TERMS_URL = f"https://github.com/{REPO}/blob/v1.1.2/catalog/LICENSE.md"
ATTEST = "- [x] I checked the recording and its proposed audio cuts."
GRANT = ("- [x] I license my review under CC BY-NC 4.0 and grant commercial use only to culpen90 "
         f"under the [Airset data terms v{TERMS_VERSION}]({TERMS_URL}).")


def review_form():
    # Bundle the same statements we validate, with neither box preselected.
    return {"termsUrl": TERMS_URL, "checks": [line.replace("[x]", "[ ]", 1) for line in (ATTEST, GRANT)]}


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
        # Only the form's opening checkboxes count, never a quoted or fenced example.
        lines = [line.replace("- [X] ", "- [x] ", 1) for line in (issue.get("body") or "").splitlines() if line.strip()]
        if user["type"] != "User" or lines[:2] != [ATTEST, GRANT]:
            continue
        decision, review_id = match.groups()
        row = proposals.get(review_id)
        if not row or row["status"] != "pending":
            continue
        contributor = row["proposal"].get("contribution")
        if contributor and (contributor["userId"] == user.get("id")
                            or contributor["login"].casefold() == user["login"].casefold()):
            continue
        already_used = any(r.get("review", {}).get("issue") == issue["number"] for r in db.records.values())
        if already_used:
            continue
        receipt = {"login": user["login"], "issue": issue["number"], "at": datetime.now(timezone.utc).isoformat(),
                   "termsVersion": TERMS_VERSION}
        db.save(row["songKey"], status="approved" if decision == "approve" else "rejected",
                proposal=row["proposal"], review=receipt)
        proposals.pop(review_id)
        print(f"Recorded {decision} from review #{issue['number']}", flush=True)


def collect(db):
    from . import contributions
    # Read oldest submissions first. A failing push leaves the issue open for the next job.
    page = 1
    while True:
        batch = github(f"issues?state=open&sort=created&direction=asc&per_page=100&page={page}")
        apply(db, batch)
        contributions.collect(db, batch)
        if len(batch) < 100:
            return
        page += 1


def close_recorded(db):
    from . import contributions
    # Only called after a successful Git push. Recover even if the previous job died after pushing.
    recorded = {r["proposal"]["reviewId"] for r in db.records.values() if "review" in r}
    page, numbers = 1, []
    while True:
        batch = github(f"issues?state=open&per_page=100&page={page}")
        for issue in batch:
            match = TITLE.fullmatch(issue.get("title") or "")
            if match and "pull_request" not in issue and match[2] in recorded:
                numbers.append(issue["number"])
            elif (rows := contributions.parse(issue)) and contributions.receipt_path(db, rows).is_file():
                numbers.append(issue["number"])
        if len(batch) < 100:
            break
        page += 1
    for number in numbers:
        github(f"issues/{number}", body={"state": "closed"})
