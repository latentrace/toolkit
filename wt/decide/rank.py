"""Order a record's pages, or any list of items, by how likely each answers a question.

An earlier job built the page ranking: `tools/page_map.py card --rank "<question>"`. Each
page goes to the model on its own, one yes/no question per page, because accuracy falls as the
state fills with text the question does not need (docs.typesafe.ai jev-1.13 jaggedness, item 5).
An earlier job (same day) generalized it to items (docket entries) and added two other ways to
ask: every question about an item in one call (`fanout_items`, the vendor's speculative fan-out),
and one Choice over the whole list (`choose_item`), which carries a `none` option.

The result is a reading order and nothing else. Every item stays listed, an item with no text is
named as not scored, and a low probability is not a finding that an item lacks the answer.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from wt.decide.client import MAX_OPTIONS, choice, noul

EMPTY_PAGE = 20                 # fewer visible characters reads as no text layer (page_map's floor)
MAX_STATE_CHARS = 60_000        # about 15k tokens, under the 32k state-plus-question budget
QID = "answers_question"
NONE = "none"
INSTRUCTIONS = ("Does this page contain the passage that answers this question, or the clause, entry "
                "or statement the question asks about? Question: {question}")
YES = "The page holds the answer itself, not only a mention of the same subject."
NO = "The page does not answer the question, though it may mention the same subject."
CHOICE_INSTRUCTIONS = ("Which item in `items` answers this question? Choose `none` if no item does. "
                       "Question: {question}")
NONE_TEXT = "No item answers the question."


@dataclass
class Ranking:
    question: str
    order: list = field(default_factory=list)       # [(key, p)] high to low, ties by list order
    unscored: list = field(default_factory=list)    # keys with no text
    calls: int = 0
    input_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    elapsed_s: float = 0.0
    p_none: float | None = None                     # choose_item only


def question_for(question, instructions=INSTRUCTIONS, yes=YES, no=NO):
    return {QID: noul(instructions.format(question=question.strip()), yes=yes, no=no)}


def _has_text(text, min_chars):
    return len(re.sub(r"\s", "", text or "")) >= min_chars


def _tally(r, d):
    r.calls += 1
    r.input_tokens += d.input_tokens
    r.cost_usd += d.cost_usd
    r.model = d.model


def _sorted(scored):
    pos = {k: i for i, (k, _p) in enumerate(scored)}
    return sorted(scored, key=lambda t: (-t[1], pos[t[0]]))


def rank_items(items, question, decider, purpose="rank", min_chars=EMPTY_PAGE,
               instructions=INSTRUCTIONS, yes=YES, no=NO):
    """`items` is [(key, text)]; one noul call per item with text."""
    r = Ranking(question=question)
    q = question_for(question, instructions, yes, no)
    t0 = time.monotonic()
    scored = []
    for key, text in items:
        if not _has_text(text, min_chars):
            r.unscored.append(key)
            continue
        d = decider.decide(text[:MAX_STATE_CHARS], q, purpose=purpose)
        scored.append((key, d.noul(QID)))
        _tally(r, d)
    r.order = _sorted(scored)
    r.elapsed_s = time.monotonic() - t0
    return r


def rank_pages(pages, question, decider, purpose="page_rank"):
    """`pages` is [(page, text)] as tools/page_map.Doc holds them; `decider` has .decide()."""
    return rank_items(pages, question, decider, purpose=purpose, min_chars=EMPTY_PAGE)


def fanout_items(items, questions, decider, purpose="rank_fanout", min_chars=EMPTY_PAGE,
                 instructions=INSTRUCTIONS, yes=YES, no=NO):
    """`questions` is {qid: question text}; one call per item carries every question. Returns
    {qid: Ranking}; the calls, tokens and cost are shared, so each Ranking reports the totals."""
    qs = {qid: noul(instructions.format(question=text.strip()), yes=yes, no=no)
          for qid, text in questions.items()}
    out = {qid: Ranking(question=text) for qid, text in questions.items()}
    scored = {qid: [] for qid in questions}
    shared = Ranking(question="")
    t0 = time.monotonic()
    for key, text in items:
        if not _has_text(text, min_chars):
            for r in out.values():
                r.unscored.append(key)
            continue
        d = decider.decide(text[:MAX_STATE_CHARS], qs, purpose=purpose)
        _tally(shared, d)
        for qid in questions:
            scored[qid].append((key, d.noul(qid)))
    elapsed = time.monotonic() - t0
    for qid, r in out.items():
        r.order = _sorted(scored[qid])
        r.calls, r.input_tokens, r.cost_usd = shared.calls, shared.input_tokens, shared.cost_usd
        r.model, r.elapsed_s = shared.model, elapsed
    return out


def choose_item(items, question, decider, purpose="rank_choice", min_chars=EMPTY_PAGE,
                instructions=CHOICE_INSTRUCTIONS):
    """One Choice over every item with text, plus `none`. The state is {"items": {key: text}}."""
    r = Ranking(question=question)
    keep = []
    for key, text in items:
        if _has_text(text, min_chars):
            keep.append((key, text))
        else:
            r.unscored.append(key)
    if len(keep) > MAX_OPTIONS - 1:
        raise ValueError(f"a choice holds {MAX_OPTIONS - 1} items plus `none`; got {len(keep)}: "
                         "split the list or use rank_items")
    if NONE in {k for k, _t in keep}:
        raise ValueError(f"an item key may not be {NONE!r}")
    options: dict = {k: None for k, _t in keep}
    options[NONE] = NONE_TEXT
    q = {QID: choice(instructions.format(question=question.strip()), options)}
    t0 = time.monotonic()
    d = decider.decide({"items": {k: t[:2000] for k, t in keep}}, q, purpose=purpose)
    _tally(r, d)
    probs = d.probabilities(QID)
    r.p_none = float(probs.get(NONE, 0.0))
    r.order = _sorted([(k, float(probs.get(k, 0.0))) for k, _t in keep])
    r.elapsed_s = time.monotonic() - t0
    return r


def _runs(nums):
    out, start = [], None
    for k, n in enumerate(nums):
        start = n if start is None else start
        if k + 1 == len(nums) or nums[k + 1] != n + 1:
            out.append(f"p. {n}" if start == n else f"pp. {start}-{n}")
            start = None
    return out


def render(r, top=10):
    head = (f'JEV READING ORDER for "{r.question}" | NAVIGATION ONLY: every page stays in the card '
            f"above; a low score is not a finding that a page lacks the answer | {r.model or 'no model'}"
            f" | {r.calls} calls | {r.input_tokens:,} input tokens | ${r.cost_usd:.6f} | "
            f"{r.elapsed_s:.1f}s")
    rows = [f"  {i}. p. {n:<5} {p:.2f}" for i, (n, p) in enumerate(r.order[:top], 1)]
    if len(r.order) > top:
        rows.append(f"  [{len(r.order) - top} more scored pages at or below {r.order[top - 1][1]:.2f}; "
                    "the card above lists them all]")
    if r.unscored:
        rows.append("not scored (no text layer): " + ", ".join(_runs(sorted(r.unscored))))
    return "\n".join([head] + rows)
