"""Docket-entry triage: which entries of a docket to read or buy first.

CourtListener allows 125 calls a day, shared across every job, and a docket document costs a call
or a PACER fee. This ranks a docket's entries by how likely each one answers a question, so the
budget goes to the entries that matter. It reads a saved entry list (the MCP `docket-entries` pull
written to work/), never the network, and it decides nothing: every entry stays listed, an entry
whose description is empty in the index is named as not scored (its text is unknown, not absent),
and the ranking is navigation only (raise, never lower).

    py -3.13 -m wt.decide.docket <entries.json> --question "..." [--top 10] [--choice]

Input JSON: {"docket_id", "count", "entries": [{"seq", "entry_number", "date_filed", "description"}]}.
`count` must equal the number of entries, or the load fails closed (a short save is a silent zero).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from wt.decide import rank

INSTRUCTIONS = ("Does this docket entry answer the question, or is it the filing, order or report the "
                "question asks about? Question: {question}")
YES = "This entry is the filing or ruling the question asks about, or states the answer."
NO = "This entry is a different filing, though it may be about the same subject."
CHOICE_INSTRUCTIONS = ("Which docket entry in `items` is the filing, order or report this question asks "
                       "about? Choose `none` if no entry is. Question: {question}")
MIN_CHARS = 1


def load(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    n = len(d.get("entries") or [])
    if d.get("count") is not None and int(d["count"]) != n:
        raise ValueError(f"{path}: count {d['count']} but {n} entries; the save is short or long, "
                         "re-pull before ranking")
    return d


def items(d):
    out = []
    for i, e in enumerate(d["entries"], 1):
        desc = " ".join(str(e.get("description") or "").split())
        if not desc:
            text = ""
        elif e.get("entry_number") is None:
            text = f"Unnumbered entry, filed {e.get('date_filed', '')}: {desc}"
        else:
            text = f"Entry {e['entry_number']}, filed {e.get('date_filed', '')}: {desc}"
        out.append((f"i{i:03d}", text))
    return out


def _entry(d, key):
    return d["entries"][int(key[1:]) - 1]


def entry_number(d, key):
    return _entry(d, key).get("entry_number")


def label(d, key):
    e = _entry(d, key)
    n = e.get("entry_number")
    return f"Dkt. {n}" if n is not None else f"unnumbered {e.get('date_filed', '')}"


def rank_entries(d, question, decider, choice=False, purpose="docket"):
    if choice:
        return rank.choose_item(items(d), question, decider, purpose=purpose, min_chars=MIN_CHARS,
                                instructions=CHOICE_INSTRUCTIONS)
    return rank.rank_items(items(d), question, decider, purpose=purpose, min_chars=MIN_CHARS,
                           instructions=INSTRUCTIONS, yes=YES, no=NO)


def render(d, r, top=10):
    head = (f'JEV ENTRY ORDER, docket {d.get("docket_id")}, for "{r.question}" | NAVIGATION ONLY: every '
            "entry stays on the docket; a low score is not a finding | "
            f"{r.model or 'no model'} | {r.calls} calls | {r.input_tokens:,} input tokens | "
            f"${r.cost_usd:.6f} | {r.elapsed_s:.1f}s")
    rows = [f"  {i}. {label(d, k):<22} {p:.2f}" for i, (k, p) in enumerate(r.order[:top], 1)]
    if r.p_none is not None:
        rows.append(f"  p(no entry answers) {r.p_none:.2f}")
    if len(r.order) > top:
        rows.append(f"  [{len(r.order) - top} more scored entries at or below {r.order[top - 1][1]:.2f}]")
    if r.unscored:
        rows.append("no description in the index (not scored): "
                    + ", ".join(label(d, k) for k in r.unscored))
    return "\n".join([head] + rows)


def main(argv=None, decider=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("entries")
    ap.add_argument("--question", required=True)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--choice", action="store_true", help="one Choice over the list instead of one call per entry")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    d = load(a.entries)
    if decider is None:
        from wt import paths
        from wt.decide.client import DecideClient
        decider = DecideClient(log_path=paths.WORK / "decide" / "decide_log.csv")
    print(render(d, rank_entries(d, a.question, decider, choice=a.choice), max(1, a.top)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
