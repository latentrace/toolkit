"""Canaries for the page ranking: `tools/page_map.py card --rank`.

The rank adds a reading order under the card and removes nothing from it: the card's own rows
are byte-identical with and without --rank, a page with no text layer is named as not scored
rather than dropped, and each page goes to the model on its own (a small state, one question).
A fake decider stands in for the network.
"""
import importlib.util
import re
from pathlib import Path

from wt.decide import rank

ROOT = Path(__file__).resolve().parents[1]


def _pm():
    spec = importlib.util.spec_from_file_location("page_map", ROOT / "tools" / "page_map.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _capture(tmp_path):
    p = tmp_path / "02_resolution.md"
    p.write_text("# Resolution\n\n```\n[page 1]\nRESOLUTION\nOn motion of Mr. Ames the resolution was adopted.\n\n"
                 "[page 2]\nWHEREAS the Operator will pay $90,000 in berth fees from July 1, 2027.\n\n"
                 "[page 3]\n \n\n"
                 "[page 4]\nCERTIFICATE\nCertified on 2026-02-22 by the clerk.\n```\n",
                 encoding="utf-8")
    return p


class _FakeDecision:
    def __init__(self, p):
        self._p = p
        self.input_tokens = 10
        self.cost_usd = 10 * 0.042e-6
        self.model = "jev-1.13.0"

    def noul(self, qid):
        return self._p


class _FakeDecider:
    """p by a word the page holds; records what it was sent."""

    def __init__(self, by_word):
        self.by_word = by_word
        self.sent = []

    def decide(self, state, questions, purpose=""):
        self.sent.append((state, questions))
        for word, p in self.by_word.items():
            if word in state:
                return _FakeDecision(p)
        return _FakeDecision(0.01)


def test_rank_orders_pages_and_names_the_unscored(tmp_path):
    doc = _pm().load(_capture(tmp_path))
    fake = _FakeDecider({"berth fees": 0.95, "CERTIFICATE": 0.40})
    r = rank.rank_pages(doc.pages, "How much will the company pay instead of property tax?", fake)
    assert [n for n, _p in r.order] == [2, 4, 1]
    assert r.unscored == [3]
    assert r.calls == 3


def test_each_page_is_its_own_state_and_the_question_rides_in_the_instructions(tmp_path):
    doc = _pm().load(_capture(tmp_path))
    fake = _FakeDecider({})
    rank.rank_pages(doc.pages, "Who certified the resolution?", fake)
    states = [s for s, _q in fake.sent]
    assert all(s.count("[page") == 0 for s in states)
    assert any("clerk" in s and "RESOLUTION" not in s for s in states)
    q = fake.sent[0][1]
    assert len(q) == 1
    only = next(iter(q.values()))
    assert only["type"] == "noul"
    assert "Who certified the resolution?" in only["instructions"]


def test_card_rows_are_unchanged_by_rank(tmp_path, capsys):
    pm = _pm()
    cap = _capture(tmp_path)
    pm.main(["card", str(cap)])
    plain = capsys.readouterr().out
    fake = _FakeDecider({"berth fees": 0.95})
    pm.main(["card", str(cap), "--rank", "What is paid in berth fees?"], decider=fake)
    ranked = capsys.readouterr().out
    assert ranked.startswith(plain.rstrip("\n"))
    tail = ranked[len(plain.rstrip("\n")):]
    assert "READING ORDER" in tail
    assert "NAVIGATION ONLY" in tail
    assert "every page stays in the card above" in tail
    ranked_rows = [ln for ln in tail.splitlines() if re.match(r"\s+\d+\. p\. ", ln)]
    assert "p. 2" in ranked_rows[0]
    assert "not scored (no text layer): p. 3" in tail


def test_rank_section_reports_calls_tokens_and_cost(tmp_path):
    doc = _pm().load(_capture(tmp_path))
    fake = _FakeDecider({"berth fees": 0.95})
    r = rank.rank_pages(doc.pages, "q?", fake)
    text = rank.render(r, top=2)
    assert "3 calls" in text
    assert "30 input tokens" in text
    assert "jev-1.13.0" in text
    assert text.count("p. ") >= 2
