"""Contract tests for docket-entry triage: wt.decide.rank's item
ranking and wt.decide.docket.

Same raise-only rule as the page ranking: an entry with no description is named as not scored and
never dropped; the ranking is an order, not a filter. Three ways to ask are covered: one call per
item (rank_items), one call per item carrying every question (fanout_items), and one Choice over
the whole list (choose_item) with a `none` option. A fake decider stands in for the network.
"""
import json

import pytest

from wt.decide import docket, rank


class _D:
    """A fake Decision: nouls by question id, or a choice distribution."""

    def __init__(self, nouls=None, probs=None):
        self._nouls = nouls or {}
        self._probs = probs or {}
        self.input_tokens = 7
        self.cost_usd = 7 * 0.042e-6
        self.model = "jev-1.13.0"

    def noul(self, qid):
        return self._nouls[qid]

    def probabilities(self, qid):
        return dict(self._probs)

    def choice(self, qid):
        return max(self._probs, key=self._probs.get)

    def confidence(self, qid):
        return 0.5


class _Fake:
    def __init__(self, fn):
        self.fn, self.sent = fn, []

    def decide(self, state, questions, purpose=""):
        self.sent.append((state, questions))
        return self.fn(state, questions)


ITEMS = [("a", "Entry 1, filed 2020-01-01: COMPLAINT against the bank"),
         ("b", ""),
         ("c", "Entry 3, filed 2020-02-01: ORDER granting motion to dismiss with prejudice"),
         ("d", "Entry 4, filed 2020-03-01: NOTICE of appeal")]


def test_rank_items_scores_text_and_names_the_blank():
    fake = _Fake(lambda s, q: _D(nouls={rank.QID: 0.9 if "dismiss" in s else 0.1}))
    r = rank.rank_items(ITEMS, "Which entry ends the case?", fake, min_chars=1)
    assert [k for k, _p in r.order] == ["c", "a", "d"]
    assert r.unscored == ["b"]
    assert r.calls == 3


def test_fanout_sends_every_question_in_one_call_per_item():
    qs = {"ends": "Which entry ends the case?", "appeal": "Which entry is the appeal?"}

    def fn(state, questions):
        assert set(questions) == {"ends", "appeal"}
        return _D(nouls={"ends": 0.9 if "dismiss" in state else 0.1,
                         "appeal": 0.8 if "appeal" in state else 0.05})

    fake = _Fake(fn)
    out = rank.fanout_items(ITEMS, qs, fake, min_chars=1)
    assert len(fake.sent) == 3
    assert out["ends"].order[0][0] == "c"
    assert out["appeal"].order[0][0] == "d"
    assert out["ends"].unscored == ["b"] and out["appeal"].unscored == ["b"]
    assert "Which entry is the appeal?" in fake.sent[0][1]["appeal"]["instructions"]


def test_choose_item_asks_one_choice_with_a_none_option():
    def fn(state, questions):
        q = next(iter(questions.values()))
        assert q["type"] == "choice"
        assert set(q["criteria"]) == {"a", "c", "d", rank.NONE}
        assert set(state["items"]) == {"a", "c", "d"}
        return _D(probs={"a": 0.05, "c": 0.8, "d": 0.1, rank.NONE: 0.05})

    fake = _Fake(fn)
    r = rank.choose_item(ITEMS, "Which entry ends the case?", fake, min_chars=1)
    assert len(fake.sent) == 1
    assert [k for k, _p in r.order] == ["c", "d", "a"]
    assert r.p_none == pytest.approx(0.05)
    assert r.unscored == ["b"]


def test_choose_item_refuses_more_than_the_option_cap():
    many = [(f"k{i}", f"Entry {i}: text") for i in range(300)]
    with pytest.raises(ValueError, match="254"):
        rank.choose_item(many, "q?", _Fake(lambda s, q: None), min_chars=1)


def test_docket_items_label_entries_and_keep_blank_ones_blank(tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps({"docket_id": 1, "count": 3, "entries": [
        {"seq": "2020-01-01.001", "entry_number": 1, "date_filed": "2020-01-01", "description": "COMPLAINT"},
        {"seq": "2020-01-02.001", "entry_number": None, "date_filed": "2020-01-02", "description": "Packet mailed"},
        {"seq": "2020-01-03.001", "entry_number": 3, "date_filed": "2020-01-03", "description": "  "}]}),
        encoding="utf-8")
    d = docket.load(p)
    items = docket.items(d)
    assert items[0] == ("i001", "Entry 1, filed 2020-01-01: COMPLAINT")
    assert items[1] == ("i002", "Unnumbered entry, filed 2020-01-02: Packet mailed")
    assert items[2] == ("i003", "")
    assert docket.label(d, "i003") == "Dkt. 3"
    assert docket.label(d, "i002") == "unnumbered 2020-01-02"


def test_docket_load_fails_closed_on_a_count_mismatch(tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps({"docket_id": 1, "count": 2, "entries": [
        {"seq": "s", "entry_number": 1, "date_filed": "2020-01-01", "description": "x"}]}),
        encoding="utf-8")
    with pytest.raises(ValueError, match="count"):
        docket.load(p)


def test_docket_render_names_the_unscored_entries(tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps({"docket_id": 9, "count": 3, "entries": [
        {"seq": "s1", "entry_number": 1, "date_filed": "2020-01-01", "description": "COMPLAINT against the bank"},
        {"seq": "s2", "entry_number": 2, "date_filed": "2020-01-02", "description": ""},
        {"seq": "s3", "entry_number": 3, "date_filed": "2020-01-03", "description": "ORDER of dismissal"}]}),
        encoding="utf-8")
    d = docket.load(p)
    fake = _Fake(lambda s, q: _D(nouls={rank.QID: 0.9 if "dismissal" in s else 0.2}))
    r = rank.rank_items(docket.items(d), "Which entry ends the case?", fake, min_chars=1)
    text = docket.render(d, r, top=5)
    assert "NAVIGATION ONLY" in text
    assert text.index("Dkt. 3") < text.index("Dkt. 1")
    assert "no description in the index (not scored): Dkt. 2" in text
