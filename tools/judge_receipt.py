#!/usr/bin/env python3
"""Record a completed editorial-judge pass against a document's own bytes.

    python3 tools/judge_receipt.py <doc.md> --reviewer <who> \
        --publish N --revise N --hold N [--notes "..."]
    python3 tools/judge_receipt.py <doc.md> --reviewer <who> \
        --from-tally "TALLY: verdicts=12 publish=10 revise=2 hold=0" [--notes "..."]

The second form takes the judge's own closing line (or the whole reply, or a path to a file
holding it; the last TALLY line counts) and refuses one that does not parse or add up, so the
counts are never retyped.

Run it AFTER the adversarial pass, never before. The receipt keys on the SHA-256 of the markdown,
so editing the document afterwards invalidates it and `tools/deliverable_qa.py` says so: verdicts
about text that no longer exists are worse than no verdicts, because they look like coverage.

    python3 tools/judge_receipt.py <doc.md> --check     # what the QA will say, without writing

The finding ledger (2026-10-03), `<stem>.findings.csv` beside the document: after each round, record
the round's findings against the bytes it judged, BEFORE fixing; after the fixes, let the text say
which landed; then mark the rest. `--label` keeps one document's rows when a reply judged two.
Recording a round first marks the earlier rounds' fixes these bytes carry, then exits 1 when one of
its replacements would undo an earlier round's applied edit (A to B, then B to A): that edit is not
applied, and goes to the maintainer as a question. The receipt carries the ledger's counts.

    python3 tools/judge_receipt.py <doc.md> --findings <reply.md> [--label Briefing] [--historical]
    python3 tools/judge_receipt.py <doc.md> --reconcile
    python3 tools/judge_receipt.py <doc.md> --outcome R4=overruled --by the maintainer --why "the deed names him"
    python3 tools/judge_receipt.py <doc.md> --outcome H2.1=not-acted --by author

The lock list sits beside the document and survives every version:

    python3 tools/judge_receipt.py <doc.md> --lock "Teodor Hale | Theodor Hale; T. Hale"
        a settled form and the variants it rules out, in <stem>.locks.txt

The same job's edit log (`--edits-from`, <stem>.edits.jsonl) logged each round a second time;
its checks run on the finding ledger since 2026-10-04, and the flag now says so and exits 2.

A partner briefing (wt/checkers/finding_memo.py::gated) owes two more
things here. Before round 1 the judge's reader's pass grades the front against the memo's questions, and
the reply is recorded against the front's bytes (the dek and What matters), which render QA reads:

    python3 tools/judge_receipt.py <doc.md> --reader <reply.md> --reviewer <who>

And `--findings` counts rounds against the memo: round 1 is refused until the memo records the maintainer's
Decision, and an installment (the Decision opens one, and each `Ready:` line the next) gets one
comprehensive pass of three rounds; a fourth is refused unless the maintainer allows it, which the round's ledger
rows then carry:

    python3 tools/judge_receipt.py <doc.md> --findings <reply.md> --over-budget "the maintainer: <reason>"

An edit after the comprehensive pass is recorded, not judged again ("saved for
like a comprehensive pass"). The receipt keeps the digest the pass judged and lists each later edit with
what changed and who made it; render QA accepts the listed text and prints the list:

    python3 tools/judge_receipt.py <doc.md> --post-pass "the maintainer's page-one wording" --by the maintainer

The counts are the pass's own verdict tally. They are not a score and nothing gates on their
values; they exist so a later reader can see whether the pass found anything, and the notes line
carries what was done about it. Writing a receipt without dispatching a reviewer is possible and
this tool cannot detect it; that half is the author's, and the map row says so.

ASCII-only stdout (cp1252 lane); files are read and written UTF-8.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wt.checkers import judge as jd  # noqa
from wt.checkers import deliverable as dl  # noqa
from wt.checkers import finding_memo as fm  # noqa


def main(argv):
    ap = argparse.ArgumentParser(description="Record an editorial-judge pass over a deliverable.")
    ap.add_argument("md")
    ap.add_argument("--reviewer", default=None, help="who ran the pass (a subagent label, or a name)")
    ap.add_argument("--publish", type=int, default=0)
    ap.add_argument("--revise", type=int, default=0)
    ap.add_argument("--hold", type=int, default=0)
    ap.add_argument("--from-tally", default=None, metavar="TEXT",
                    help="the judge's 'TALLY: verdicts=N publish=N revise=N hold=N' line, the reply "
                         "holding it, or a path to a file holding it; excludes --publish/--revise/--hold")
    ap.add_argument("--notes", default="", help="what was done about the findings")
    ap.add_argument("--model", default="", metavar="MODEL_ID",
                    help="the model id that ran the pass (recorded as model_id beside the judge "
                         "skill's blob and the checker's blob)")
    ap.add_argument("--check", action="store_true", help="report status only, write nothing")
    ap.add_argument("--kill", action="append", default=[], metavar="CLAIM",
                    help="append a killed claim to <stem>.killed.txt; repeatable; "
                         "prefix re: for a regular expression; needs --why (the round and the reason)")
    ap.add_argument("--lift", default=None, metavar="CLAIM",
                    help="strike a kill a later record shows was wrong; needs --why")
    ap.add_argument("--findings", default=None, metavar="REPLY",
                    help="record a round's revise and hold findings in <stem>.findings.csv (the reply, "
                         "or a path to it); refused when they do not add up to its TALLY line")
    ap.add_argument("--label", default=None, help="with --findings: keep the rows whose location starts "
                                                  "with this (Briefing, Annex)")
    ap.add_argument("--historical", action="store_true",
                    help="with --findings: a round kept from before the ledger, recorded against the digest "
                         "its own DIGESTS line gives (the bytes it judged no longer exist)")
    ap.add_argument("--reconcile", action="store_true",
                    help="mark applied every open finding whose fix the current text shows")
    ap.add_argument("--outcome", action="append", default=[], metavar="ID=OUTCOME",
                    help="applied, overruled or not-acted for a finding (R4) or one span of it (R4.2); "
                         "repeatable; needs --by, and an overrule needs --why")
    ap.add_argument("--by", default="", help="with --outcome: who decided")
    ap.add_argument("--why", default="", help="with --kill or --lift: the reason; with --outcome: the "
                                              "reason (required for overruled)")
    ap.add_argument("--lock", action="append", default=[], metavar="FORM | VARIANT; VARIANT",
                    help="append a locked form and the variants it rules out to <stem>.locks.txt")
    ap.add_argument("--over-budget", default=None, metavar="\"the maintainer: REASON\"",
                    help="with --findings: the maintainer's leave for a round past the installment's three, written into "
                         "the round's ledger rows")
    ap.add_argument("--post-pass", default=None, metavar="WHAT_CHANGED",
                    help="record the current text as an edit made after the comprehensive pass (needs --by); "
                         "the receipt keeps the judged digest and lists the edit")
    ap.add_argument("--reader", default=None, metavar="REPLY",
                    help="record the judge's reader's pass (the reply, or a path to it) in <stem>.reader.md "
                         "against the front's bytes; needs --reviewer")
    ap.add_argument("--edits-from", default=None, help=argparse.SUPPRESS)   # retired 2026-10-04
    ap.add_argument("--rejected", action="append", default=[], help=argparse.SUPPRESS)
    a = ap.parse_args(argv)

    md = Path(a.md)
    text = md.read_text(encoding="utf-8")
    standard = bool(getattr(dl.parse(text), "standard", False))

    if a.reader is not None:
        if not a.reviewer:
            ap.error("--reader needs --reviewer (who ran the pass)")
        src = a.reader
        if len(src) < 512 and Path(src).is_file():
            src = Path(src).read_text(encoding="utf-8")
        try:
            out = jd.write_reader(md, text, src, reviewer=a.reviewer)
        except ValueError as e:
            print("refusing: %s" % e)
            return 2
        rec = jd.load_reader(md)
        print("wrote %s: %d question(s) graded, verdict %s, front %s"
              % (out.name, len(rec["rows"]), rec["verdict"], rec["front_sha256"][:12]))
        return 0

    if a.post_pass is not None:
        try:
            e = jd.record_post_pass(md, text, a.post_pass, by=a.by)
        except ValueError as err:
            print("refusing: %s" % err)
            return 2
        n = len(jd.post_pass_edits(md, text))
        print("%s: edit %d after the pass recorded against %s (%s, by %s); not judged"
              % (jd.receipt_path(md).name, n, e["digest"][:12], e["note"], e["by"]))
        return 0

    if a.findings is not None:
        src = a.findings
        if len(src) < 512 and Path(src).is_file():
            src = Path(src).read_text(encoding="utf-8")
        if a.over_budget is not None and not jd.OVER_BUDGET.match(a.over_budget):
            print("refusing: --over-budget carries the maintainer's leave in his words: \"the maintainer: <reason>\"")
            return 2
        if not a.historical and fm.gated(text):        # rounds already held are counted, never refused
            why = jd.round_budget_refusal(md, fm.load(md), over_budget=a.over_budget)
            if why:
                print("refusing: %s" % why)
                return 2
        try:
            path, n, rnd = jd.record_findings(md, text, src, label=a.label, historical=a.historical,
                                              over_budget=a.over_budget or "")
        except ValueError as e:
            print("refusing: %s" % e)
            return 2
        rows = [r for r in jd.load_findings(md) if r["round"] == str(rnd)]
        print("%s: round %d, %d finding pair(s) recorded against %s"
              % (path.name, rnd, n, (rows[0]["digest"] if rows else jd.digest(text))[:12]))
        if not a.historical:      # the checks read the judged bytes, which a historical round no longer has
            for w in jd.round_warnings(md, text, rows):
                print("WARN %s" % w)
        flips = jd.reversals(md, rnd)
        for r in flips:
            print("REVERSAL %s" % r)
        return 1 if flips and not a.historical else 0

    if a.edits_from is not None or a.rejected:
        print("retired: the edit log's checks run on the finding ledger. Record the round with --findings "
              "<reply> before the fixes (an edit that undoes an earlier round's exits 1 there), --reconcile "
              "after them, and mark a declined replacement --outcome ID=overruled --by WHO --why REASON.")
        return 2

    if a.reconcile or a.outcome:
        if a.reconcile:
            c = jd.reconcile(md, text)
            print("reconciled %s: applied %d, still open %d"
                  % (jd.findings_path(md).name, c["applied"], c["open"]))
        for spec in a.outcome:
            ref, _, outcome = spec.partition("=")
            try:
                k = jd.set_outcome(md, ref, outcome.strip(), by=a.by, why=a.why)
            except ValueError as e:
                print("refusing: %s" % e)
                return 2
            print("%s marked %s on %d pair(s)" % (ref.strip(), outcome.strip(), k))
        return 0

    if a.lift is not None:
        try:
            jd.lift_kill(md, a.lift, why=a.why)
        except ValueError as e:
            print("refusing: %s" % e)
            return 2
        print("kill list %s: lifted %r" % (jd.kill_path(md).name, a.lift))
        return 0

    if a.kill:
        if not a.why.strip():
            print("refusing: a kill records why (--why \"round N: the reason\"), so a later record can lift it")
            return 2
        n = jd.add_kills(md, a.kill, why=a.why)
        print("kill list %s: +%d (%d total)" % (jd.kill_path(md).name, n, len(jd.load_killed(md))))
        if not a.check and not a.reviewer and not a.lock:
            return 0

    if a.lock:
        lp = jd.lock_path(md)
        have = {e["form"] for e in jd.load_locks(md)}
        new = [ln.strip() for ln in a.lock if ln.split("|", 1)[0].strip() not in have]
        with open(lp, "a", encoding="utf-8") as fh:
            for ln in new:
                fh.write(ln + "\n")
        print("lock list %s: +%d (%d total)" % (lp.name, len(new), len(have) + len(new)))
        if not a.check and not a.reviewer:
            return 0

    if a.check:
        hits = jd.check(md, text, standard=standard) + jd.killed(md, text) + jd.locks(md, text)
        for _, m in jd.findings_check(md, text):          # warn class: reported, never the exit code
            print("WARN judge findings - %s" % m)
        if not standard:
            print("not a standard-stamped deliverable; no receipt owed")
        elif not hits:
            later = jd.post_pass_edits(md, text)
            print("ok: the pass is recorded against this text (%s)%s" % (
                jd.digest(text)[:12], "; %d edit(s) after it, not judged" % len(later) if later else ""))
        else:
            for _, m in hits:
                print("FAIL %s" % m)
        return 0 if not hits else 1

    if not a.reviewer:
        ap.error("--reviewer is required when writing a receipt")
    counts = {"publish": a.publish, "revise": a.revise, "hold": a.hold}
    if a.from_tally is not None:
        if any(counts.values()):
            ap.error("--from-tally excludes --publish/--revise/--hold: one source for the counts")
        src = a.from_tally
        if len(src) < 512 and Path(src).is_file():
            src = Path(src).read_text(encoding="utf-8")
        try:
            counts = jd.parse_tally(src)
        except ValueError as e:
            print("refusing: %s" % e)
            return 2
    if not standard:
        print("refusing: %s is not a standard-stamped deliverable" % md.name)
        return 1

    out = jd.write(md, text, reviewer=a.reviewer,
                   verdicts=counts, notes=a.notes, model_id=a.model)
    print("wrote %s" % out.name)
    print("  digest   %s" % jd.digest(text)[:12])
    print("  verdicts publish=%d revise=%d hold=%d%s" % (counts["publish"], counts["revise"], counts["hold"],
                                                        "  (from the TALLY line)" if a.from_tally else ""))
    summary = jd.findings_summary(md)
    if summary:
        print("  findings " + " ".join("%s=%d" % (k, v) for k, v in summary.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
