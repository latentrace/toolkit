"""Contract tests for the vocabulary suggester: wt.decide.vocab_suggest.

The suggester prints a controlled-vocabulary label beside a value the gate cannot resolve and never
applies it. Code resolves what it can first (preferred label, alternative label, case and spacing,
the deprecated concept's USE pointer); the model sees only the residue, as one Choice over the
scheme's active labels plus `none`. Status and dates are code's call (current versus former), and
a concept whose stored direction is fixed carries a direction note. A small vocabulary written to
tmp_path and a fake decider stand in for the live files and the network.
"""
import csv
import hashlib
import importlib.util
from pathlib import Path

import pytest

from wt import vocab
from wt.decide import vocab_suggest as vs

REL_FIELDS = ["scheme", "pref_label", "definition", "scope_note", "alt_labels", "status", "replaced_by",
              "fold_into", "since", "source", "claim_type", "code_claim_type", "ftm_edge", "ftm_direction",
              "polarity_note", "layer"]
DOC_FIELDS = ["scheme", "pref_label", "definition", "scope_note", "alt_labels", "status", "replaced_by",
              "fold_into", "since", "source", "is_primary", "proposed_primary", "record_family"]

REL = [
    ("OWNS", "The subject owns an entity.", "", "", "active", "", "", ""),
    ("FORMERLY_OWNED", "The subject owned an entity and no longer does.", "Temporal variant of OWNS; kept as its own verb.", "", "active", "", "", ""),
    ("HOLDS_POSITION", "The subject currently holds a position.", "Current; HELD_POSITION_AT is former.", "holds_position", "active", "", "", ""),
    ("HELD_POSITION_AT", "The subject formerly held a position.", "Former; HOLDS_POSITION is current.", "formerly_at", "active", "", "", ""),
    ("SUBSIDIARY_OF", "An entity is a subsidiary of a parent.", "", "", "active", "", "invert", "canon stores child -> parent; FtM owner -> asset"),
    ("FUNDED", "The subject funded an entity.", "", "funder_of", "active", "", "as_stored", ""),
    ("DIRECTOR_OF", "Deprecated board seat.", "", "", "deprecated", "HOLDS_POSITION", "", ""),
    ("REGISTERED_FARA_FOR", "The subject registered under FARA for a principal.", "", "fara_agent", "active", "", "", ""),
]
DOC = [
    ("news_article", "A news report.", "", "", "active", ""),
    ("news", "News, loosely.", "", "", "active", "news_article"),
    ("court_opinion", "A court's written opinion.", "", "", "active", ""),
]


def _write_vocab(root: Path):
    d = root / "inputs" / "vocab"
    d.mkdir(parents=True)
    with open(d / "relationship_canonical.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=REL_FIELDS)
        w.writeheader()
        for p, df, sn, alt, st, rb, fdir, pol in REL:
            w.writerow({"scheme": "relationship_canonical", "pref_label": p, "definition": df, "scope_note": sn,
                        "alt_labels": alt, "status": st, "replaced_by": rb, "ftm_direction": fdir or "as_stored",
                        "polarity_note": pol})
    with open(d / "doc_type.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=DOC_FIELDS)
        w.writeheader()
        for p, df, sn, alt, st, fold in DOC:
            w.writerow({"scheme": "doc_type", "pref_label": p, "definition": df, "scope_note": sn,
                        "alt_labels": alt, "status": st, "fold_into": fold})


@pytest.fixture
def idx(tmp_path):
    _write_vocab(tmp_path)
    return vocab.load_indexes(tmp_path)


class _D:
    def __init__(self, probs):
        self._probs = probs
        self.input_tokens = 11
        self.cost_usd = 11 * 0.042e-6
        self.model = "jev-1.13.0"

    def probabilities(self, qid):
        return dict(self._probs)

    def choice(self, qid):
        return max(self._probs, key=self._probs.get)


class _Fake:
    def __init__(self, fn):
        self.fn, self.sent = fn, []

    def decide(self, state, questions, purpose=""):
        self.sent.append((state, questions))
        return self.fn(state, questions)


# --- code first ---------------------------------------------------------------

def test_code_resolves_preferred_alternative_spacing_and_deprecated(idx):
    rel = idx["relationship_canonical"]
    assert vs.resolve_code(rel, "OWNS") == "OWNS"
    assert vs.resolve_code(rel, "fara_agent") == "REGISTERED_FARA_FOR"
    assert vs.resolve_code(rel, "holds position") == "HOLDS_POSITION"
    assert vs.resolve_code(rel, "Registered-Fara-For") == "REGISTERED_FARA_FOR"
    assert vs.resolve_code(rel, "DIRECTOR_OF") == "HOLDS_POSITION"      # deprecated -> its USE label
    assert vs.resolve_code(rel, "PARENT_OF") is None


def test_a_value_code_resolves_never_reaches_the_model(idx):
    fake = _Fake(lambda s, q: pytest.fail("the model was called for a value code resolves"))
    s = vs.suggest("relationship_canonical", "fara_agent", {}, fake, indexes=idx)
    assert s.via == "code" and s.label == "REGISTERED_FARA_FOR"
    assert fake.sent == [] and s.calls == 0


# --- the options ----------------------------------------------------------------

def test_options_are_active_labels_with_definitions_plus_none_and_no_former_variant(idx):
    opts = vs.options(idx["relationship_canonical"])
    assert "DIRECTOR_OF" not in opts                                    # deprecated: a defect if offered
    assert "FORMERLY_OWNED" not in opts and "HELD_POSITION_AT" not in opts   # code's call from status/dates
    assert opts["OWNS"] == "The subject owns an entity."
    assert list(opts)[-1] == vs.NONE and "the maintainer" in opts[vs.NONE]
    rev = vs.options(idx["relationship_canonical"], reverse=True)
    assert list(rev)[:-1] == list(reversed(list(opts)[:-1])) and list(rev)[-1] == vs.NONE


def test_the_option_set_refuses_a_deprecated_label(idx):
    rel = idx["relationship_canonical"]
    rel.preferred["OWNS"]["status"] = "deprecated"
    rel.preferred["OWNS"]["replaced_by"] = "HOLDS_POSITION"
    assert "OWNS" not in vs.options(rel)


# --- the model's residue -----------------------------------------------------------

def test_suggest_sends_one_choice_and_returns_top_three_and_p_none(idx):
    def fn(state, questions):
        q = questions[vs.QID]
        assert q["type"] == "choice" and set(q["criteria"]) == set(vs.options(idx["relationship_canonical"]))
        assert state["value"] == "PARENT_OF" and state["context"]["role"] == "parent"
        return _D({"SUBSIDIARY_OF": 0.7, "OWNS": 0.15, "FUNDED": 0.05, "HOLDS_POSITION": 0.02,
                   "REGISTERED_FARA_FOR": 0.0, vs.NONE: 0.08})

    fake = _Fake(fn)
    s = vs.suggest("relationship_canonical", "PARENT_OF", {"role": "parent"}, fake, indexes=idx)
    assert len(fake.sent) == 1 and s.via == "model" and s.calls == 1
    assert [k for k, _p in s.top] == ["SUBSIDIARY_OF", "OWNS", "FUNDED"]
    assert s.label == "SUBSIDIARY_OF"
    assert s.p_none == pytest.approx(0.08)


def test_none_on_top_leaves_the_label_empty(idx):
    fake = _Fake(lambda s, q: _D({vs.NONE: 0.9, "OWNS": 0.1}))
    s = vs.suggest("relationship_canonical", "purple monkey", {}, fake, indexes=idx)
    assert s.label == "" and s.p_none == pytest.approx(0.9)
    assert s.top[0][0] == "OWNS"                                        # the concepts still listed, low


# --- status and dates are code's ----------------------------------------------------

def test_code_applies_the_former_variant_from_status_or_end_date(idx):
    rel = idx["relationship_canonical"]
    assert vs.temporal(rel, "OWNS", {"status": "divested"}) == "FORMERLY_OWNED"
    assert vs.temporal(rel, "HOLDS_POSITION", {"endDate": "2021-03-01"}) == "HELD_POSITION_AT"
    assert vs.temporal(rel, "HOLDS_POSITION", {"status": "active"}) == "HOLDS_POSITION"
    assert vs.temporal(rel, "HELD_POSITION_AT", {}) == "HELD_POSITION_AT"   # code never un-ends a row
    assert vs.temporal(rel, "SUBSIDIARY_OF", {"status": "divested"}) == "SUBSIDIARY_OF"
    assert vs.base(rel, "FORMERLY_OWNED") == "OWNS" and vs.base(rel, "HELD_POSITION_AT") == "HOLDS_POSITION"


def test_a_model_suggestion_on_an_ended_row_carries_the_former_label(idx):
    fake = _Fake(lambda s, q: _D({"OWNS": 0.8, vs.NONE: 0.2}))
    s = vs.suggest("relationship_canonical", "owner_of_record", {"status": "divested"}, fake, indexes=idx)
    assert s.label == "FORMERLY_OWNED" and s.top[0][0] == "OWNS"
    assert "status" in s.note


# --- direction ------------------------------------------------------------------------

def test_direction_note_and_flip_flag(idx):
    rel = idx["relationship_canonical"]
    assert vs.flip_suspected(rel, "PARENT_OF", "SUBSIDIARY_OF")         # names the target's role
    assert vs.flip_suspected(rel, "FUNDED_BY", "FUNDED")                # passive against active
    assert not vs.flip_suspected(rel, "PART_OF", "SUBSIDIARY_OF")
    assert not vs.flip_suspected(rel, "owner_of_record", "OWNS")
    rel.preferred["MANAGED_BY"] = {"pref_label": "MANAGED_BY", "polarity_note": "canon stores fund -> manager"}
    assert not vs.flip_suspected(rel, "externally managed by adviser affiliated with", "MANAGED_BY")
    assert vs.flip_suspected(rel, "MANAGES", "MANAGED_BY")
    fake = _Fake(lambda s, q: _D({"SUBSIDIARY_OF": 0.9, vs.NONE: 0.1}))
    s = vs.suggest("relationship_canonical", "PARENT_OF", {}, fake, indexes=idx)
    assert s.flip and "child -> parent" in s.note


# --- documents --------------------------------------------------------------------------

def test_document_state_carries_name_outlet_and_host(idx):
    def fn(state, questions):
        assert state["context"] == {"name": "Ruling", "outlet": "SDNY", "host": "courtlistener.com"}
        return _D({"court_opinion": 0.9, vs.NONE: 0.1})

    ctx = vs.document_context({"name": "Ruling", "outlet": "SDNY",
                               "sourceUrl": "https://www.courtlistener.com/opinion/1/x/"})
    s = vs.suggest("doc_type", "", ctx, _Fake(fn), indexes=idx)
    assert s.label == "court_opinion"


# --- the CLI ---------------------------------------------------------------------------

def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_cli_prints_beside_each_unknown_value_and_writes_nothing(idx, tmp_path, capsys):
    stage = tmp_path / "stage"
    stage.mkdir()
    edges = stage / "edges_ADD.csv"
    with open(edges, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["edge_id", "source", "target", "relationship_canonical",
                                           "original_verb", "role", "post", "status", "endDate"])
        w.writeheader()
        w.writerow({"edge_id": "E1", "source": "O1", "target": "O2", "relationship_canonical": "OWNS"})
        w.writerow({"edge_id": "E2", "source": "O1", "target": "O2", "relationship_canonical": "PARENT_OF"})
        w.writerow({"edge_id": "E3", "source": "P1", "target": "O2", "relationship_canonical": "DIRECTOR_OF"})
    before = {p.name: _sha(p) for p in stage.iterdir()}
    fake = _Fake(lambda s, q: _D({"SUBSIDIARY_OF": 0.9, vs.NONE: 0.1}))
    rc = vs.main([str(stage)], decider=fake, indexes=idx, nodes={})
    out = capsys.readouterr().out
    assert rc == 0
    assert "E2" in out and "SUGGEST SUBSIDIARY_OF" in out and "never applied" in out.lower()
    assert "E3" in out and "USE HOLDS_POSITION" in out                 # the gate's own finding, echoed
    assert len(fake.sent) == 1                                         # E1 is clean, E3 is code's
    assert {p.name: _sha(p) for p in stage.iterdir()} == before


def test_cli_on_a_green_diff_makes_no_call(idx, tmp_path, capsys):
    f = tmp_path / "documents_ADD.csv"
    f.write_text("id,name,doc_type,outlet,sourceUrl\nS1,x,news_article,y,https://a.b/c\n", encoding="utf-8")
    fake = _Fake(lambda s, q: pytest.fail("no unknown value, no call"))
    assert vs.main([str(f)], decider=fake, indexes=idx, nodes={}) == 0
    assert "GREEN" in capsys.readouterr().out
