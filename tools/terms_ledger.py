"""Validate the terms-snapshot ledger: one row per terms document read, keyed by catalogue id.

from the lessons. A portal's terms decide what may be
done with the portal's own copy (its pages, documents and bulk data). The public facts of a court
case (that it exists, its number, court and county, captioned parties, filing date, type, status
and outcome) are court record and recordable whatever a portal's terms say. The
ledger records, for each document read, the date, the sha256 of the bytes read and the verdicts the
court-access cards (docs/sources/court_access/) rely on, with a clause reference instead of quoted
text. Snapshot bytes live under terms_snapshots/<catalogue_id>/ and are never committed; the committed
hash proves what was read, and a re-read with a different hash means the terms changed and the card
needs review.

    py -3.13 tools/terms_ledger.py      # validate, then check the hashes of snapshots held here

Exit 1 on a rule violation or a hash mismatch. A snapshot not held on this machine (a fresh clone,
a worktree) is reported as absent, not as a failure.
"""
import argparse
import csv
import hashlib
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wt.paths import ROOT  # noqa

LEDGER_PATH = ROOT / "docs" / "sources" / "terms_ledger.csv"
CARDS_DIR = "docs/sources/court_access/"

FIELDS = ["catalogue_id", "url", "read_date", "sha256", "bytes", "content_type", "snapshot_path",
          "verdict", "automation", "portal_copy", "case_facts", "handoff", "clause_ref",
          "known_answer_phrase", "note"]

VERDICTS = ("read", "egress-blocked")
VOCAB = {
    # May a script read the source at a polite rate?
    "automation": ("allowed", "barred", "silent", "unknown", "n/a"),
    # What the terms allow with the portal's own copy (pages, documents, bulk data).
    "portal_copy": ("store-ok", "store-ok-nc", "reserved", "no-mirror", "unknown", "n/a"),
    # Case facts are court record; n/a where the document is not about court records.
    "case_facts": ("public-record", "n/a"),
    # What may go to a partner: the copy itself, or the facts only.
    "handoff": ("ok", "attribution", "share-alike", "noncommercial", "permission", "facts-only",
                "unknown", "n/a"),
}
STALE_DAYS = 180
ID_RE = re.compile(r"^[A-Z]+-\d{2}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load(path=LEDGER_PATH):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return reader.fieldnames or [], list(reader)


def validate(header, rows):
    """Every rule breach as one line; an empty list means the ledger is consistent."""
    problems = []
    if header != FIELDS:
        return [f"header: expected {FIELDS}, found {header}"]
    seen = set()
    for n, r in enumerate(rows, start=2):
        tag = f"line {n} ({r.get('catalogue_id') or '?'})"
        if not ID_RE.match(r["catalogue_id"] or ""):
            problems.append(f"{tag}: catalogue_id must look like GROUP-NN")
        if not (r["url"] or "").startswith("https://"):
            problems.append(f"{tag}: url must be https")
        if not DATE_RE.match(r["read_date"] or ""):
            problems.append(f"{tag}: read_date must be YYYY-MM-DD")
        if r["verdict"] not in VERDICTS:
            problems.append(f"{tag}: verdict {r['verdict']!r} not in {list(VERDICTS)}")
        for field, vocab in VOCAB.items():
            if r[field] not in vocab:
                problems.append(f"{tag}: {field} {r[field]!r} not in {list(vocab)}")
        if r["verdict"] == "read":
            if not SHA_RE.match(r["sha256"] or ""):
                problems.append(f"{tag}: a read row needs a 64-hex sha256")
            if not (r["bytes"] or "").isdigit():
                problems.append(f"{tag}: a read row needs a byte count")
            if not (r["snapshot_path"] or "").startswith(f"terms_snapshots/{r['catalogue_id']}/"):
                problems.append(f"{tag}: snapshot_path must sit under terms_snapshots/{r['catalogue_id']}/")
            if not (r["known_answer_phrase"] or "").strip():
                problems.append(f"{tag}: a read row names the phrase its snapshot was checked for")
        if not (r["clause_ref"] or "").strip():
            problems.append(f"{tag}: clause_ref is empty")
        key = (r["catalogue_id"], r["url"], r["read_date"])
        if key in seen:
            problems.append(f"{tag}: duplicate row for {r['url']} on {r['read_date']}")
        seen.add(key)
    return problems


def stale(rows, today=None, days=STALE_DAYS):
    """Documents whose newest read is older than ``days``: one line each."""
    today = today or date.today()
    newest = {}
    for r in rows:
        if DATE_RE.match(r["read_date"] or ""):
            key = (r["catalogue_id"], r["url"])
            newest[key] = max(newest.get(key, ""), r["read_date"])
    out = []
    for (cid, url), d in sorted(newest.items()):
        age = (today - date.fromisoformat(d)).days
        if age > days:
            out.append(f"{cid} {url} last read {d} ({age} days)")
    return out


def hash_status(rows, base=ROOT):
    """(row, status) for each read row: ok, mismatch (terms changed or bytes altered), or absent."""
    out = []
    for r in rows:
        if r["verdict"] != "read":
            continue
        path = Path(base) / r["snapshot_path"]
        if not path.is_file():
            out.append((r, "absent"))
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        out.append((r, "ok" if digest == r["sha256"] else "mismatch"))
    return out


def uncovered(catalogue_rows, ledger_rows, cards_dir=CARDS_DIR):
    """Catalogue ids whose evidence points at a jurisdiction's court-access card but have no
    ledger row. The cards' README is the umbrella index (LEGAL-17), not a portal with terms."""
    have = {r["catalogue_id"] for r in ledger_rows}
    card = re.compile(re.escape(cards_dir) + r"(?!README)[A-Za-z0-9_-]+\.md")
    return sorted(c["id"] for c in catalogue_rows
                  if card.search(c.get("evidence") or "") and c["id"] not in have)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ledger", default=str(LEDGER_PATH))
    ap.add_argument("--base", default=str(ROOT), help="tree whose terms_snapshots/ holds the snapshots")
    args = ap.parse_args(argv)
    header, rows = load(args.ledger)
    problems = validate(header, rows)
    for p in problems:
        print(f"RULE {p}")
    statuses = hash_status(rows, args.base)
    counts = {s: sum(1 for _, x in statuses if x == s) for s in ("ok", "mismatch", "absent")}
    for r, s in statuses:
        if s == "mismatch":
            print(f"MISMATCH {r['catalogue_id']} {r['url']} ({r['snapshot_path']})")
    for line in stale(rows):
        print(f"STALE {line}")
    print(f"terms_ledger: {len(rows)} rows; snapshots ok {counts['ok']}, mismatch {counts['mismatch']}, "
          f"absent here {counts['absent']}; rule problems {len(problems)}")
    return 1 if problems or counts["mismatch"] else 0


if __name__ == "__main__":
    sys.exit(main())
