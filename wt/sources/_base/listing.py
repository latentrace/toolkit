"""A release's file listing, snapshotted when a job first reads it and diffed on the next look.

Method card M2 (a conference session's recon, held in the maintainers' private tree), after the AP, which
caught files removed from a government release after it was posted, and charted a result set's
dates and types before reading it. This is that guard for the files of any release.

    python3 -m wt.sources._base.listing diff <prior.csv> <current.csv> [--label TEXT] [--out report.md]

Exit 0 when nothing moved, 1 when a file was removed or replaced (a data event: investigate, never
auto-drop), 3 when the listing collapsed (a broken fetch, not a real zero).

A listing row: name, url, bytes, sha256, date (as the custodian gives it), type (defaults to the
file extension) and container (the release the file was found in; a document read from inside a
release keeps its own author's tier, and the container records where it was found). A job writes
its listing to work/<job>/listing_<YYYY-MM-DD>.csv with `listing_path`.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

from wt import paths

LISTING_COLUMNS = ["name", "url", "bytes", "sha256", "date", "type", "container"]
COLLAPSE_RATIO = 0.5  # a listing that shrinks below half of the prior one is a broken fetch


def listing_path(job, today):
    return paths.WORK / job / f"listing_{today}.csv"


def write_listing(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LISTING_COLUMNS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: (r.get(c) or "") for c in LISTING_COLUMNS})
    return path


def read_listing(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _key(r):
    return (r.get("url") or "").strip() or (r.get("name") or "").strip()


def _type(r):
    t = (r.get("type") or "").strip().lower()
    if t:
        return t
    name = (r.get("name") or "").rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else "(none)"


def _moved(cur, pri):
    a, b = (cur.get("sha256") or "").strip(), (pri.get("sha256") or "").strip()
    if a and b:
        return a != b
    a, b = (cur.get("bytes") or "").strip(), (pri.get("bytes") or "").strip()
    return bool(a and b and a != b)


def diff_listings(current, prior):
    """{added, removed, replaced, unchanged}. `removed` rows come from the prior listing; each
    `replaced` entry is {key, prior, current}. Keyed by URL, or by name where there is no URL."""
    cur = {_key(r): r for r in current}
    pri = {_key(r): r for r in prior}
    added, replaced, unchanged = [], [], []
    for k, r in cur.items():
        if k not in pri:
            added.append(r)
        elif _moved(r, pri[k]):
            replaced.append({"key": k, "prior": pri[k], "current": r})
        else:
            unchanged.append(r)
    removed = [r for k, r in pri.items() if k not in cur]
    return {"added": added, "removed": removed, "replaced": replaced, "unchanged": unchanged}


def health(current_count, prior_count, collapse_ratio=COLLAPSE_RATIO):
    """(state, message). A zero or a collapse against the prior listing is a STOP."""
    if prior_count == 0:
        return "first_run", "no prior listing; this one is the baseline"
    if current_count == 0:
        return "STOP", f"0 files listed but the prior listing had {prior_count}: a broken fetch, not a real zero"
    if current_count / prior_count < collapse_ratio:
        return "STOP", (f"listing collapsed {prior_count} -> {current_count} (under {collapse_ratio:.0%} "
                        "of the prior): likely a fetch or page-structure break")
    if current_count < prior_count:
        return "WARN", f"listing shrank {prior_count} -> {current_count}: see what was removed"
    return "OK", f"listing {prior_count} -> {current_count}"


def profile(rows):
    """Counts by month (YYYY-MM of the custodian's date) and by type, to read before reading."""
    by_month = Counter((r.get("date") or "").strip()[:7] or "(no date)" for r in rows)
    by_type = Counter(_type(r) for r in rows)
    return {"by_month": dict(by_month), "by_type": dict(by_type)}


def _line(r):
    bits = [f"`{r.get('name') or '?'}`", r.get("url") or ""]
    if r.get("date"):
        bits.append(r["date"])
    return "- " + " · ".join(b for b in bits if b)


def render_report(diff, health_state, prof, label=""):
    state, msg = health_state
    lines = [f"# Release listing diff{(' -- ' + label) if label else ''}", "",
             f"**Health:** {state} -- {msg}", "",
             "**Delta:** added=%d, removed=%d, replaced=%d, unchanged=%d" % (
                 len(diff["added"]), len(diff["removed"]), len(diff["replaced"]), len(diff["unchanged"])), ""]
    if diff["removed"]:
        lines += ["## Removed since the last listing", "",
                  "Investigate each; a file taken down is a data event, never a non-event.", ""]
        lines += [_line(r) for r in diff["removed"]] + [""]
    if diff["replaced"]:
        lines += ["## Replaced under the same address", "",
                  "Same address, different bytes: compare the two copies before citing either.", ""]
        for x in diff["replaced"]:
            p, c = x["prior"], x["current"]
            lines.append(f"- `{c.get('name') or x['key']}` · {x['key']} · sha256 "
                         f"{(p.get('sha256') or '?')[:12]} -> {(c.get('sha256') or '?')[:12]} · bytes "
                         f"{p.get('bytes') or '?'} -> {c.get('bytes') or '?'}")
        lines.append("")
    if diff["added"]:
        lines += ["## Added", ""] + [_line(r) for r in diff["added"]] + [""]
    lines += ["## The current listing by month and type", "", "| Month | Files |", "|---|---|"]
    lines += [f"| {m} | {n} |" for m, n in sorted(prof["by_month"].items())]
    lines += ["", "| Type | Files |", "|---|---|"]
    lines += [f"| {t} | {n} |" for t, n in sorted(prof["by_type"].items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff", help="diff a prior listing against the current one")
    d.add_argument("prior")
    d.add_argument("current")
    d.add_argument("--label", default="")
    d.add_argument("--out", help="write the markdown report here as well as printing it")
    a = ap.parse_args(argv)
    prior, current = read_listing(a.prior), read_listing(a.current)
    diff = diff_listings(current, prior)
    h = health(len(current), len(prior))
    text = render_report(diff, h, profile(current), a.label)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    if h[0] == "STOP":
        return 3
    return 1 if (diff["removed"] or diff["replaced"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
