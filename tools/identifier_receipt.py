#!/usr/bin/env python3
"""Resolve the registry identifiers a deliverable prints and write its receipt.

    python3 tools/identifier_receipt.py <deliverable.md>            # dry run: print what the custodians answer
    python3 tools/identifier_receipt.py <deliverable.md> --write    # and write <stem>.identifiers.csv beside it

The lint `identifiers` (wt/checkers/identifiers.py) reads the receipt offline, so render QA and CI need no
network; this tool is the one step that fetches, and only through the tested-client drivers: FEC committees
(INFL-02, FEC_API_KEY), EDGAR submissions (CORP-01, LT_SEC_UA), and GLEIF records (CORP-03). An EIN is not a kind here: the IRS's own record is catalogue row INFL-04
(docs/sources/IRS-TEOS_README.md), and a driver over it brings the kind back. Before it resolves a kind it runs that kind's known-answer probe; a wrong answer or a
failed probe stops the run with nothing written (exit 3). An error on one id is recorded as status=error with its
message, never raised. A rerun keeps each row's override, decided_by and reason. Exit 0 when every id is found and
every label agrees (or carries a valid override), 1 otherwise. ASCII-only stdout.
"""
import argparse
import io
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wt.checkers import identifiers as ids  # noqa

# one held answer per kind: public filers no case turns on
PROBES = {
    "fec": ("C00401224", "ACTBLUE"),
    "cik": ("320193", "Apple"),
    "lei": ("HWUPKR0MPOU8FGXBT394", "Apple"),
}
URLS = {
    "fec": "https://www.fec.gov/data/committee/{v}/",
    "cik": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={v}",
    "lei": "https://search.gleif.org/#/record/{v}",
}


def _ascii(s):
    return str(s).encode("ascii", "replace").decode("ascii")


def driver_resolver():
    """resolve(kind, value) -> (found, custodian name), through the three drivers, each built on first use."""
    clients = {}

    def client(kind):
        if kind not in clients:
            if kind == "fec":
                from wt.sources.fec.fec_client import FecClient
                clients[kind] = FecClient()
            elif kind == "cik":
                from wt.sources.edgar.edgar_client import EdgarClient
                clients[kind] = EdgarClient()
            elif kind == "lei":
                from wt.sources.gleif.gleif_client import GleifClient
                clients[kind] = GleifClient()
            else:
                raise ValueError("no driver for %r" % kind)
        return clients[kind]

    def resolve(kind, value):
        c = client(kind)
        if kind == "fec":
            com = c.committee_by_id(value)
            return (True, com.name) if com and com.name else (False, "")
        if kind == "cik":
            name = c.submissions(value).name
            return (bool(name), name or "")
        if kind == "lei":
            from wt.sources.gleif.gleif_client import parse_record
            recs = c.by_lei([value])
            return (True, parse_record(recs[0]).legal_name) if recs else (False, "")
        raise ValueError("no driver for %r" % kind)

    return resolve


def _probe(kind, resolve):
    value, expected = PROBES[kind]
    try:
        ok, name = resolve(kind, value)
    except Exception as e:  # a missing key or a refused host is a stop, not a result
        print("PROBE %s %s -> error: %s: STOP" % (kind, value, _ascii(e)))
        return False
    passed = ok and ids.labels_agree(expected, name)
    print("PROBE %s %s -> %s: %s" % (kind, value, _ascii(name or "nothing"), "PASS" if passed else "FAIL"))
    if not passed:
        print("STOP: the %s known answer is %s; nothing written" % (kind, _ascii(expected)))
    return passed


def run(md, resolve=None, write=False, today=None):
    md = Path(md)
    text = io.open(md, encoding="utf-8").read()
    resolve = resolve or driver_resolver()
    today = today or date.today().isoformat()
    found = [i for i in ids.extract(text) if i.kind in PROBES and not (i.kind == "lei" and not ids.lei_valid(i.value))]
    if not found:
        print("RECEIPT: no identifiers in %s" % md.name)
        return 0
    for kind in sorted({i.kind for i in found}):
        if not _probe(kind, resolve):
            return 3
    path = ids.receipt_path(md)
    old = ids.read_receipt(path) if path.is_file() else {}
    labels = {}
    for i in found:
        labels.setdefault((i.kind, i.value), [])
        if i.label and i.label not in labels[(i.kind, i.value)]:
            labels[(i.kind, i.value)].append(i.label)
    rows, bad = [], 0
    for (kind, value), names in labels.items():
        prior = old.get((kind, value), {})
        row = {"kind": kind, "identifier": value, "catalogue_row": ids.CATALOGUE[kind], "as_of": today,
               "url": URLS[kind].format(v=value, d=value.replace("-", "")),
               "override": prior.get("override", ""), "decided_by": prior.get("decided_by", ""),
               "reason": prior.get("reason", "")}
        try:
            ok, name = resolve(kind, value)
            row.update(status="found" if ok else "not_found", custodian_name=name, note="")
        except Exception as e:
            row.update(status="error", custodian_name="", note=_ascii(e)[:200])
        overridden = row["override"].lower() == "yes" and row["decided_by"] and row["reason"]
        verdicts = []
        for label in names:
            agree = row["status"] == "found" and ids.labels_agree(label, row["custodian_name"])
            verdicts.append("'%s' %s" % (_ascii(label), "agrees" if agree else "MISMATCH"))
            bad += 0 if (agree or overridden) else 1
        if row["status"] != "found" and not overridden:
            bad += 1
        print("  %s %s -> %s %s%s%s" % (kind, value, row["status"], _ascii(row["custodian_name"]),
                                        ("; " + "; ".join(verdicts)) if verdicts else "; unlabeled",
                                        " (override by %s)" % _ascii(row["decided_by"]) if overridden else ""))
        rows.append(row)
    if write:
        ids.write_receipt(path, rows)
        print("RECEIPT: wrote %s (%d row(s))" % (path.name, len(rows)))
    print("RECEIPT: %s  %d problem(s)" % ("GREEN" if not bad else "RED", bad))
    return 0 if not bad else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Resolve a deliverable's registry identifiers into its receipt.")
    ap.add_argument("md", help="the deliverable's markdown")
    ap.add_argument("--write", action="store_true", help="write <stem>.identifiers.csv beside it")
    a = ap.parse_args(argv)
    return run(a.md, write=a.write)


if __name__ == "__main__":
    sys.exit(main())
