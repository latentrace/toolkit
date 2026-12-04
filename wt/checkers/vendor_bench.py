"""Vendor benchmark -- scores a data source against an obligation ledger built from Latent Trace's
own fronts before the desk pays for it.

The ledger (``inputs/vendor_bench/questions.csv``) holds one row per question in four kinds:

- ``positive``: an answer we read at the custodian (the register, the gazette, the designating
  authority); a source that reproduces it shows its instrument works there.
- ``malformed``: the same known answer asked in another form (another script, the legal form in
  the language of record); it tests whether the source reaches the record by a variant.
- ``negative``: a link a pass has already looked for and found no record of (a namesake); a source
  that asserts it owes the record that shows it.
- ``open``: a live question with no answer yet. A new answer here is what a vendor is for.

The results (one CSV per run, ``lane`` baseline or vendor) record what each source returned. The
rules come from rea's obligation ledger (a claim closes only on evidence of comparable authority)
and the model-routing rule (a known-answer probe on every sweep; probe missed, the zero is void):

- A hit on an open row is ``verified`` only once its cited record is read at the custodian and
  agrees; ``not_read`` leaves it a ``lead``; a custodian that disagrees makes it ``contradicted``.
- A hit on a known answer (positive, malformed) is checked against the answer we read; there is
  no ``not_read`` for it.
- A hit on a negative row the custodian contradicts is a ``false_link``; one nobody has read is an
  ``unproven_link``; both count against the source. One the custodian confirms ``overturns`` our
  negative and goes to entity resolution (never adjudicated here).
- ``blocked`` and ``unsupported`` runs are ``not_run``: never found, never absent.
- A zero on an open row is grouped by (source, jurisdiction, topic). It stands as a ``zero`` when
  the source reproduced every known answer it ran in that group; one missed or contradicted makes
  it a ``void_zero``; none run makes it an ``untested_zero``.
- A vendor's ``marginal`` value is the open rows it verified that no baseline source verified.

Vendor results stay under ``work/vendor_bench/`` (the vendors' terms, ``terms_ledger.csv``);
recorded baseline results from our own runs may be committed beside the ledger. Read-only; writes
only under ``--out`` (default ``work/vendor_bench/``). ASCII-only stdout.

    python3 -m wt.checkers.vendor_bench --questions inputs/vendor_bench/questions.csv \\
        --results inputs/vendor_bench/results_baseline.csv [--results work/vendor_bench/<x>.csv] \\
        [--out work/vendor_bench/<run>]
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from wt import paths

KINDS = ("positive", "malformed", "negative", "open")
KNOWN = ("positive", "malformed")
TOPICS = ("ownership", "officers", "registration", "sanctions", "identity")
LANES = ("baseline", "vendor")
OUTCOMES = ("hit", "no_hit", "blocked", "unsupported")
CHECKS = ("agrees", "disagrees", "not_read")
STATUSES = ("verified", "contradicted", "lead", "miss", "clean", "false_link", "unproven_link",
            "overturns", "not_run", "zero", "void_zero", "untested_zero")

QUESTION_COLUMNS = ["question_id", "kind", "jurisdiction", "topic", "front", "subject", "question",
                    "known_answer", "custodian", "catalogue_row", "our_record", "note"]
RESULT_COLUMNS = ["question_id", "lane", "source", "outcome", "answer", "cited_record",
                  "custodian_check", "checked_on", "recorded_in", "note"]
SCORE_COLUMNS = ["question_id", "kind", "jurisdiction", "topic", "lane", "source", "outcome",
                 "status", "cited_record", "recorded_in"]


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_questions(path):
    """The ledger keyed by question_id; refuses a row that cannot be scored."""
    out = {}
    for n, row in enumerate(_read(path), start=2):
        qid = (row.get("question_id") or "").strip()
        where = "%s line %d (%s)" % (Path(path).name, n, qid or "no id")
        if not qid:
            raise ValueError("%s: question_id is empty" % where)
        if qid in out:
            raise ValueError("%s: question_id repeats" % where)
        if row.get("kind") not in KINDS:
            raise ValueError("%s: kind %r is not one of %s" % (where, row.get("kind"), KINDS))
        if row.get("topic") not in TOPICS:
            raise ValueError("%s: topic %r is not one of %s" % (where, row.get("topic"), TOPICS))
        for field in ("jurisdiction", "subject", "custodian", "our_record"):
            if not (row.get(field) or "").strip():
                raise ValueError("%s: %s is empty" % (where, field))
        if row["kind"] != "open" and not (row.get("known_answer") or "").strip():
            raise ValueError("%s: known_answer is empty on a %s row" % (where, row["kind"]))
        out[qid] = row
    return out


def load_results(paths_, questions):
    """Every result row from every run file; refuses a row that cannot be scored."""
    out = []
    for path in paths_:
        for n, row in enumerate(_read(path), start=2):
            qid = (row.get("question_id") or "").strip()
            where = "%s line %d (%s)" % (Path(path).name, n, qid or "no id")
            if qid not in questions:
                raise ValueError("%s: unknown question %r" % (where, qid))
            if row.get("lane") not in LANES:
                raise ValueError("%s: lane %r is not one of %s" % (where, row.get("lane"), LANES))
            if not (row.get("source") or "").strip():
                raise ValueError("%s: source is empty" % where)
            if row.get("outcome") not in OUTCOMES:
                raise ValueError("%s: outcome %r is not one of %s"
                                 % (where, row.get("outcome"), OUTCOMES))
            check = row.get("custodian_check") or ""
            if row["outcome"] == "hit":
                allowed = ("agrees", "disagrees") if questions[qid]["kind"] in KNOWN else CHECKS
                if check not in allowed:
                    raise ValueError("%s: custodian_check %r on a hit must be one of %s"
                                     % (where, check, allowed))
            elif check:
                raise ValueError("%s: custodian_check %r on a %s row with no hit"
                                 % (where, check, row["outcome"]))
            out.append(row)
    return out


def _first_status(kind, outcome, check):
    if outcome in ("blocked", "unsupported"):
        return "not_run"
    if kind in KNOWN:
        if outcome == "no_hit":
            return "miss"
        return "verified" if check == "agrees" else "contradicted"
    if kind == "negative":
        if outcome == "no_hit":
            return "clean"
        return {"agrees": "overturns", "disagrees": "false_link"}.get(check, "unproven_link")
    if outcome == "no_hit":
        return "zero"            # graded against the source's known answers below
    return {"agrees": "verified", "disagrees": "contradicted"}.get(check, "lead")


def score(questions, results):
    """One scored row per result row, in input order."""
    groups = {}
    for r in results:
        q = questions[r["question_id"]]
        if q["kind"] not in KNOWN:
            continue
        st = _first_status(q["kind"], r["outcome"], r.get("custodian_check"))
        if st == "not_run":
            continue
        key = (r["source"], q["jurisdiction"], q["topic"])
        groups.setdefault(key, set()).add(st)
    scores = []
    for r in results:
        q = questions[r["question_id"]]
        st = _first_status(q["kind"], r["outcome"], r.get("custodian_check"))
        if st == "zero":
            seen = groups.get((r["source"], q["jurisdiction"], q["topic"]), set())
            if not seen:
                st = "untested_zero"
            elif seen - {"verified"}:
                st = "void_zero"
        scores.append({"question_id": q["question_id"], "kind": q["kind"],
                       "jurisdiction": q["jurisdiction"], "topic": q["topic"], "lane": r["lane"],
                       "source": r["source"], "outcome": r["outcome"], "status": st,
                       "cited_record": r.get("cited_record", ""),
                       "recorded_in": r.get("recorded_in", "")})
    return scores


def summarize(scores):
    """Per source: the counts a decision reads, and the open rows only that source verified."""
    baseline_verified = {s["question_id"] for s in scores
                         if s["lane"] == "baseline" and s["kind"] == "open"
                         and s["status"] == "verified"}
    out = {}
    for s in scores:
        row = out.setdefault(s["source"], {
            "lane": s["lane"], "known_run": 0, "known_verified": 0, "known_missed": 0,
            "negatives_clean": 0, "links_on_negatives": 0, "overturns": 0, "open_verified": 0,
            "leads": 0, "contradicted": 0, "zeros": 0, "void_zeros": 0, "untested_zeros": 0,
            "not_run": 0, "marginal": []})
        st = s["status"]
        if st == "not_run":
            row["not_run"] += 1
            continue
        if s["kind"] in KNOWN:
            row["known_run"] += 1
            row["known_verified"] += st == "verified"
            row["known_missed"] += st in ("miss", "contradicted")
        elif s["kind"] == "negative":
            row["negatives_clean"] += st == "clean"
            row["links_on_negatives"] += st in ("false_link", "unproven_link")
            row["overturns"] += st == "overturns"
        else:
            row["open_verified"] += st == "verified"
            row["leads"] += st == "lead"
            row["contradicted"] += st == "contradicted"
            row["zeros"] += st == "zero"
            row["void_zeros"] += st == "void_zero"
            row["untested_zeros"] += st == "untested_zero"
            if (st == "verified" and s["lane"] == "vendor"
                    and s["question_id"] not in baseline_verified):
                row["marginal"].append(s["question_id"])
    return out


SUMMARY_FIELDS = ["lane", "known_run", "known_verified", "known_missed", "negatives_clean",
                  "links_on_negatives", "overturns", "open_verified", "leads", "contradicted",
                  "zeros", "void_zeros", "untested_zeros", "not_run"]


def _summary_md(summary, scores):
    lines = ["# Vendor benchmark: scores", "",
             "| source | " + " | ".join(SUMMARY_FIELDS) + " | marginal |",
             "|---|" + "---|" * (len(SUMMARY_FIELDS) + 1)]
    for src in sorted(summary):
        row = summary[src]
        lines.append("| %s | %s | %s |" % (src, " | ".join(str(row[f]) for f in SUMMARY_FIELDS),
                                           ", ".join(row["marginal"]) or "none"))
    for title, status in (("Overturned negatives, for entity resolution (never adjudicated here)",
                           "overturns"),
                          ("Leads: hits whose record is still to be read at the custodian", "lead"),
                          ("Void zeros: the source missed a known answer in the same group",
                           "void_zero")):
        rows = [s for s in scores if s["status"] == status]
        lines += ["", "## " + title, ""]
        lines += ["- %s, %s (%s)" % (s["question_id"], s["source"], s["cited_record"] or "no record")
                  for s in rows] or ["- none"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--questions", required=True)
    ap.add_argument("--results", action="append", required=True)
    ap.add_argument("--out", default=str(paths.WORK / "vendor_bench"))
    a = ap.parse_args(argv)
    questions = load_questions(a.questions)
    results = load_results(a.results, questions)
    scores = score(questions, results)
    summary = summarize(scores)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "scores.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=SCORE_COLUMNS)
        w.writeheader()
        w.writerows(scores)
    with open(out / "summary.md", "w", encoding="utf-8", newline="") as fh:
        fh.write(_summary_md(summary, scores))
    print("vendor_bench: %d questions, %d results -> %s" % (len(questions), len(results), out))
    for src in sorted(summary):
        row = summary[src]
        print("  %-14s %-8s known %d/%d  negatives clean %d, links %d, overturns %d  open verified "
              "%d, leads %d, zeros %d (void %d, untested %d)  not run %d  marginal %s"
              % (src, row["lane"], row["known_verified"], row["known_run"],
                 row["negatives_clean"], row["links_on_negatives"], row["overturns"],
                 row["open_verified"], row["leads"], row["zeros"], row["void_zeros"],
                 row["untested_zeros"], row["not_run"], ",".join(row["marginal"]) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
