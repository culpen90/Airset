"""The public data format shared by self-hosted workers and Airset's importer."""
from datetime import datetime
import hashlib
import json
import math
import re

from .database import encode, write
from .feeds import Seen, key_for
from .musicbrainz import MBID
from .openmusic import PUBLIC_ID
from .providers import ID
from .reviews import REPO

TERMS = f"https://github.com/{REPO}/blob/worker-v1/catalog_worker/LICENSE.md"
GRANT = (f"- [x] I accept the [Airset worker license v1]({TERMS}), license these results under "
         "CC BY-NC 4.0 and grant separate commercial permission to culpen90.")
PREFIX = "Airset data v1: "
MAX_BYTES = 55_000
MAX_ROWS = 100
HEADER = GRANT + "\n\n```json\n"
FOOTER = "\n```"

# No raw provider responses, media URLs, headers, review decisions or local retry state.
IDENTITY = ("songKey", "artist", "title", "genre", "discogsUrl", "musicbrainzUrl", "musicbrainzId",
            "openMusicUrl", "openMusicId", "isrc", "recordingDisambiguation", "metadataSource",
            "metadataReadAt", "trackSeconds")
MATCH = ("provider", "id", "candidateTitle", "duration", "audioKbps", "videoHeight", "audioScore",
         "videoScore", "qualityScore", "musicSegments", "analysisMethod", "confidence", "partialSearch")
TEXT = ("artist", "title", "genre", "recordingDisambiguation", "candidateTitle")
CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def public_result(row):
    source = row.get("proposal") or row.get("song") or row
    fields = IDENTITY + MATCH if row["status"] == "pending" else IDENTITY
    data = {key: source[key] for key in fields if key in source}
    require(data["songKey"] == row["songKey"])
    for key in TEXT:
        if key in data:
            text = CONTROLS.sub(" ", data[key][:2048])
            data[key] = re.sub(r"\S*://\S*", "[link]", text)[:1024]
    data["status"] = row["status"]
    validate(data)
    return data


def require(condition):
    if not condition:
        raise ValueError("Invalid public catalog result")


def number(value, maximum):
    require(type(value) in (int, float) and 0 <= value <= maximum)


def validate(data):
    """Accept only bounded, public fields the apps can display and the worker can index."""
    require(isinstance(data, dict))
    status = data.get("status")
    require(status in ("pending", "unmatched", "unavailable", "deferred"))
    source = data.get("metadataSource")
    require(source in ("musicbrainz", "discogs", "openmusic"))
    fields = {"status", "songKey", "artist", "title", "genre", "metadataSource", "metadataReadAt", "trackSeconds"}
    if source == "musicbrainz":
        fields.update(("musicbrainzId", "musicbrainzUrl", "isrc", "recordingDisambiguation", "discogsUrl"))
    elif source == "openmusic":
        fields.update(("openMusicId", "openMusicUrl"))
    else:
        fields.add("discogsUrl")
    if status == "pending":
        fields.update(MATCH)
    require(data.keys() <= fields)
    require(re.fullmatch("[0-9a-f]{64}", data["songKey"]))
    for key in TEXT:
        value = data.get(key, "")
        require(isinstance(value, str) and len(value) <= 1024)
        require(not CONTROLS.search(value) and "://" not in value)
    require(data["title"].strip() and data["artist"].strip())
    number(data["trackSeconds"], 86400)
    stamp = data["metadataReadAt"]
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+00:00", stamp))
    datetime.fromisoformat(stamp)
    if source == "discogs" or "discogsUrl" in data:
        require(re.fullmatch(r"https://www\.discogs\.com/release/[1-9][0-9]{0,15}", data["discogsUrl"]))
    if source == "musicbrainz":
        require(MBID.fullmatch(data["musicbrainzId"]))
        require(data["musicbrainzUrl"] == "https://musicbrainz.org/recording/" + data["musicbrainzId"])
        if "isrc" in data:
            require(re.fullmatch("[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", data["isrc"]))
    if source == "openmusic":
        require(PUBLIC_ID.fullmatch(data["openMusicId"]))
        require(re.fullmatch(r"https://server\.openmusic\.app/album\?id=[A-Za-z0-9_-]{1,128}", data["openMusicUrl"]))
    if source != "discogs":
        require(key_for(source, {k: v for k, v in data.items() if k != "songKey"}) == data["songKey"])
    if status != "pending":
        return
    require(ID[data["provider"]].fullmatch(data["id"]))
    require(data["candidateTitle"].strip())
    require(data["analysisMethod"] in ("classifier", "reference", "uncertain"))
    require(type(data["partialSearch"]) is bool)
    number(data["duration"], 3700)
    number(data["videoHeight"], 32768)
    number(data["audioKbps"], 100000)
    for field in ("audioScore", "videoScore", "qualityScore", "confidence"):
        number(data[field], 1)
    a, v = data["audioScore"], data["videoScore"]
    require(a + v > 0 and math.isclose(data["qualityScore"], 2 * a * v / (a + v), abs_tol=1e-9))
    ranges = data["musicSegments"]
    require(isinstance(ranges, list) and 1 <= len(ranges) <= 1024)
    previous = 0
    for pair in ranges:
        require(isinstance(pair, list) and len(pair) == 2)
        start, end = pair
        number(start, data["duration"])
        number(end, data["duration"])
        require(previous <= start < end)
        previous = end


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def issue_for(rows):
    return {"title": PREFIX + fingerprint(rows), "body": HEADER + encode(rows) + FOOTER}


def parse(issue):
    """An issue is untrusted input, never a patch, path or executable command."""
    title = issue.get("title") or ""
    body = (issue.get("body") or "").replace("\r\n", "\n").rstrip()
    user = issue.get("user") or {}
    if (not title.startswith(PREFIX) or "pull_request" in issue or issue.get("performed_via_github_app")
            or user.get("type") != "User" or type(user.get("id")) is not int
            or not user.get("login") or type(issue.get("number")) is not int):
        return None
    try:
        require(len(body.encode()) <= MAX_BYTES and body.startswith(HEADER) and body.endswith(FOOTER))
        rows = json.loads(body[len(HEADER):-len(FOOTER)])
        require(isinstance(rows, list) and 1 <= len(rows) <= MAX_ROWS)
        for row in rows:
            validate(row)
        require(len({row["songKey"] for row in rows}) == len(rows))
        require(issue_for(rows) == {"title": title, "body": body})
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return None
    return rows


def receipt_path(db, rows):
    return db.root / "contributions" / (fingerprint(rows) + ".json")


def collect(db, issues):
    seen = None
    for issue in issues:
        rows = parse(issue)
        if not rows:
            continue
        receipt = receipt_path(db, rows)
        if receipt.exists():
            continue
        if seen is None:
            seen = Seen(db.records)
        origin = {"login": issue["user"]["login"], "userId": issue["user"]["id"],
                  "issue": issue["number"], "termsVersion": 1}
        for row in rows:
            # Negative reports and duplicates are useful evidence but must never
            # suppress official searches or replace an existing review or proposal.
            if row["status"] != "pending" or row["songKey"] in db.records or seen.contains(row):
                continue
            draft = {k: v for k, v in row.items() if k != "status"}
            draft["contribution"] = origin
            draft["reviewId"] = fingerprint(draft)[:32]
            db.save(row["songKey"], status="pending", proposal=draft)
            seen.add(draft)
        write(receipt, encode({**origin, "results": rows}) + "\n")
        print(f"Recorded {len(rows)} worker results from issue #{issue['number']}", flush=True)
