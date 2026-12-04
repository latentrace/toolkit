#!/usr/bin/env python3
"""findings_mine -- mine the judge's finding ledgers (`<stem>.findings.csv`) to PROPOSE rule changes.

SCMP's proofreader logged every suggestion with the editor's
response, and its logs showed what an acceptance rate could not: 458 corrections suggested in both
directions (AI to artificial intelligence and back), each a rule the system held two ways (Cao et al.,
C+J '26, [Secondary]). Their remedy is the one this proposes: where a stable direction exists, make it a
deterministic rule or a protected term; where the direction depends on context, sharpen the instruction.

Four readings, over every ledger under docs/ and work/:
  reversals    the smallest changed run of words in each replacement (a "micro edit"), and the micro
               edits seen in both directions
  recurrences  a later round of one document that flags an earlier round's replacement (the fix
               itself) or meets the earlier round's claim again (the fix did not land)
  repeated     a micro edit seen at least MIN_SUPPORT times across at least MIN_DOCS documents, with its
               outcomes, the study's support threshold scaled to this corpus
  edit size    the token edit distance of each replacement, the share that rewrites (>= 0.40, the
               study's median for rejected suggestions) and the applied share by size, counted as the
               study counts it: applied over applied plus overruled; not-acted and open rows excluded

PROPOSE-only, human-gated: writes work/loop_mine/judge_findings.md, and loop_mine folds the
proposal lines into its own report. Never edits a skill, a lint or a ledger. Outcomes are what a person
or the text recorded, not correctness labels; a reversal is a question for the maintainer, not a verdict.

    python3 tools/loops/findings_mine.py [--root DIR] [--out PATH]
"""
import argparse
import csv
import functools
import statistics
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from wt.checkers import judge as jd  # noqa

MAX_MICRO_TOKENS = 6          # a changed run longer than this is a rewrite, not a micro edit
RECUR_RATIO = 0.9             # token similarity at which two spans are the same claim
MIN_RECUR_TOKENS = 3
MIN_SUPPORT, MIN_DOCS = 3, 2
LOCAL, REWRITE = 0.20, 0.40   # the study's medians: 0.17 accepted, 0.40 rejected
SHOW = 10
# Function words. Run over one briefing's two real rounds, the first cut listed "and" added in six
# findings and dropped in seven, and "a" against "the": sentence splits and joins, not a rule held two
# ways. A micro edit whose both sides are only these is not counted. "not" is not one of them.
STOPWORDS = frozenset("a an the and or but of to in on at for by with from as is was are were be been "
                      "it its that this which who".split())
MIN_INDEL_EACH_WAY = 2        # a word inserted in one place and deleted in another, seen this often each way


def _tok(s):
    return [t for t in (w.strip(".,;:!?\"'()*") for w in jd._norm(s).lower().split()) if t]


def load_rows(root):
    """Every ledger row under root/docs and root/work, each tagged with its document's stem."""
    out = []
    for sub in ("docs", "work"):
        base = Path(root) / sub
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*" + jd.FINDINGS_SUFFIX)):
            with open(p, encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    r = {k: (r.get(k) or "") for k in jd.FINDINGS_HEADER}
                    r["doc"] = p.name[:-len(jd.FINDINGS_SUFFIX)]
                    r["round"] = int(r["round"]) if r["round"].isdigit() else 0
                    out.append(r)
    return out


def micro_pairs(rows):
    """One record per changed run of at most MAX_MICRO_TOKENS words on each side of a replacement."""
    out = []
    for r in rows:
        if r["edit_kind"] != "replace" or not r["offending"]:
            continue
        a, b = _tok(r["offending"]), _tok(r["edit"])
        for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if op == "equal" or i2 - i1 > MAX_MICRO_TOKENS or j2 - j1 > MAX_MICRO_TOKENS:
                continue
            if set(a[i1:i2] + b[j1:j2]) <= STOPWORDS:
                continue
            out.append({"a": " ".join(a[i1:i2]), "b": " ".join(b[j1:j2]), "doc": r["doc"],
                        "round": r["round"], "finding": r["finding"], "outcome": r["outcome"]})
    return out


def reversals(pairs):
    """Micro edits made in both directions: one record per unordered pair, with each direction's count."""
    by = defaultdict(list)
    for p in pairs:
        by[(p["a"], p["b"])].append(p)
    out, seen = [], set()
    for (a, b), fwd in sorted(by.items()):
        back = by.get((b, a))
        if not back or (b, a) in seen:
            continue
        if (not a or not b) and min(len(fwd), len(back)) < MIN_INDEL_EACH_WAY:
            continue
        seen.add((a, b))
        out.append({"a": a, "b": b, "forward": len(fwd), "backward": len(back),
                    "docs": sorted({p["doc"] for p in fwd + back})})
    return sorted(out, key=lambda r: -(r["forward"] + r["backward"]))


@functools.lru_cache(maxsize=None)
def _tok_cached(s):
    """_tok as a tuple, kept per string. recurrences() compares each flagged span with every earlier
    one in its document, so the same strings came back to _tok thousands of times (303,538 calls for 2,012 ledger rows). _tok reads only its argument, so the cache
    cannot change a result."""
    return tuple(_tok(s))


def _same(x, y):
    tx, ty = _tok_cached(x), _tok_cached(y)
    if min(len(tx), len(ty)) < MIN_RECUR_TOKENS:
        return False
    # difflib's real_quick_ratio() >= quick_ratio() >= ratio(): each is an upper bound on the next,
    # computed as 2.0 * matches / (len(a) + len(b)) with fewer matches at each step. Checking the two
    # bounds first skips the full match for pairs that cannot reach RECUR_RATIO, and the verdict for
    # every pair stays what ratio() alone gives (tests/test_findings_mine_speed.py). The length bound
    # is computed here, before the matcher is built, because building it indexes the second sequence.
    if 2.0 * min(len(tx), len(ty)) / (len(tx) + len(ty)) < RECUR_RATIO:
        return False
    sm = SequenceMatcher(None, tx, ty, autojunk=False)
    return sm.quick_ratio() >= RECUR_RATIO and sm.ratio() >= RECUR_RATIO


def recurrences(rows):
    """Within one document: a round whose flagged span is an earlier round's replacement (fix-flagged)
    or an earlier round's flagged span (returned). One record per later row, fix-flagged first."""
    by_doc = defaultdict(list)
    for r in rows:
        if r["offending"]:
            by_doc[r["doc"]].append(r)
    out = []
    for doc, rs in by_doc.items():
        for late in rs:
            earlier = [e for e in rs if e["round"] < late["round"]]
            hit = next((("fix-flagged", e) for e in earlier if e["edit"] and _same(late["offending"], e["edit"])), None)
            hit = hit or next((("returned", e) for e in earlier if _same(late["offending"], e["offending"])), None)
            if hit:
                kind, e = hit
                out.append({"doc": doc, "round": late["round"], "finding": late["finding"], "kind": kind,
                            "earlier_round": e["round"], "earlier_finding": e["finding"],
                            "offending": late["offending"]})
    return out


def repeated(pairs, min_support=MIN_SUPPORT, min_docs=MIN_DOCS):
    by = defaultdict(list)
    for p in pairs:
        by[(p["a"], p["b"])].append(p)
    out = []
    for (a, b), ps in by.items():
        docs = {p["doc"] for p in ps}
        if len(ps) >= min_support and len(docs) >= min_docs:
            outcomes = defaultdict(int)
            for p in ps:
                outcomes[p["outcome"] or "open"] += 1
            out.append({"a": a, "b": b, "n": len(ps), "docs": sorted(docs), "outcomes": dict(outcomes)})
    return sorted(out, key=lambda r: -r["n"])


def _distance(r):
    return 1 - SequenceMatcher(None, _tok(r["offending"]), _tok(r["edit"]), autojunk=False).ratio()


def edit_stats(rows):
    """Edit size over the replace and cut rows, and the applied share (applied, decided) by size."""
    measured = [r for r in rows if r["offending"] and r["edit_kind"] in ("replace", "cut")]
    if not measured:
        return {"rows": 0}
    d = [_distance(r) for r in measured]
    share = {}
    for name, keep in (("all", lambda x: True), ("local", lambda x: x <= LOCAL),
                       ("rewrite", lambda x: x >= REWRITE)):
        dec = [r for r, x in zip(measured, d) if keep(x) and r["outcome"] in ("applied", "overruled")]
        share[name] = (sum(1 for r in dec if r["outcome"] == "applied"), len(dec))
    return {"rows": len(measured), "median_distance": round(statistics.median(d), 2),
            "rewrite_share": round(sum(1 for x in d if x >= REWRITE) / len(d), 2),
            "local_share": round(sum(1 for x in d if x <= LOCAL) / len(d), 2),
            "median_span_words": statistics.median(len(_tok(r["offending"])) for r in measured),
            "applied_share": share}


def proposal_lines(root=ROOT):
    rows = load_rows(root)
    if not rows:
        return []
    pairs = micro_pairs(rows)
    st = edit_stats(rows)
    docs = sorted({r["doc"] for r in rows})
    lines = []
    for rv in reversals(pairs)[:SHOW]:
        lines.append(f"- **Reversal `{rv['a'] or '(nothing)'}` <-> `{rv['b'] or '(nothing)'}`** "
                     f"({rv['forward']} one way, {rv['backward']} the other; {', '.join(rv['docs'])}) -> the judge "
                     f"held this both ways. Where one direction holds across documents, make it a lint pattern "
                     f"or a protected term; where it turns on context, sharpen the skill section the findings cite.")
    recs = recurrences(rows)
    for rc in recs[:SHOW]:
        what = "Fix flagged again" if rc["kind"] == "fix-flagged" else "Claim returned"
        lines.append(f"- **{what}** in {rc['doc']}: round {rc['round']} {rc['finding']} meets round "
                     f"{rc['earlier_round']} {rc['earlier_finding']} (\"{rc['offending'][:80]}\") -> "
                     + ("the replacement over-corrected; check the twin and the kill list."
                        if rc["kind"] == "fix-flagged" else "the fix did not land, or was reverted; record its outcome."))
    for rp in repeated(pairs)[:SHOW]:
        lines.append(f"- **Repeated edit `{rp['a'] or '(nothing)'}` -> `{rp['b'] or '(nothing)'}`** "
                     f"(x{rp['n']} across {len(rp['docs'])} documents; outcomes {rp['outcomes']}) -> a candidate "
                     f"lint pattern, if the maintainer agrees the direction is settled.")
    if st.get("rows"):
        tally = defaultdict(int)
        for r in rows:
            tally[(r["outcome"] or "open") + (" by auto" if r["outcome_by"] == "auto" else "")] += 1
        lines.append("- **Outcomes recorded:** " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items()))
                     + ". An applied share counts only what someone or the text decided, so it means little "
                       "until overrules are recorded beside the auto-applied rows.")
        a_all, n_all = st["applied_share"]["all"]
        a_loc, n_loc = st["applied_share"]["local"]
        a_rew, n_rew = st["applied_share"]["rewrite"]
        lines.append(f"- **Judge edit size** over {st['rows']} replacements in {len(docs)} document(s): median "
                     f"token edit distance {st['median_distance']}, {int(100 * st['rewrite_share'])}% rewrites "
                     f"(>= {REWRITE}), {int(100 * st['local_share'])}% local (<= {LOCAL}), median flagged span "
                     f"{st['median_span_words']} words. Applied where decided: {a_all}/{n_all} overall, "
                     f"{a_loc}/{n_loc} local, {a_rew}/{n_rew} rewrites.")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--out", default=str(ROOT / "work" / "loop_mine" / "judge_findings.md"))
    a = ap.parse_args(argv)
    rows = load_rows(a.root)
    body = ["# Judge findings mined (PROPOSE-only; human-gated)", "",
            f"From {len(rows)} ledger rows in {len({r['doc'] for r in rows})} document(s). Outcomes are what a "
            f"person or the text recorded, not correctness labels.", ""]
    body += proposal_lines(a.root) or ["- (no ledger rows yet; record rounds with tools/judge_receipt.py --findings)"]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(body) + "\n", encoding="utf-8")
    print("\n".join(body))
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
