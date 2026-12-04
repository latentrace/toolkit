"""The small canary (tests/fixtures/canary_small/): three one-line verdicts.

Frozen fixture only; regenerate with tests/fixtures/canary_small/_build.py.
The vocabulary files under inputs/vocab/ are the source of truth these tests hold the
code's routing maps against. A probe missed voids the zero, so the
VOCAB verdict is GREEN only when every planted probe is caught.
"""
from pathlib import Path

import pytest

from wt import canary, vocab

FIX = Path(__file__).parent / "fixtures" / "canary_small"


def test_vocab_integrity_conditions():
    for scheme in vocab.SCHEMES:
        idx = vocab.index(scheme)
        assert vocab.integrity(idx) == [], [f.line() for f in vocab.integrity(idx)]


def test_vocab_verdict_green():
    line, ok = canary.vocab_verdict(FIX)
    assert ok, line
    assert line.startswith("VOCAB: GREEN")


def test_every_probe_is_caught():
    idx = vocab.load_indexes()
    pf = canary.probe_findings(canary.probes(FIX), idx)
    rows = {p["id"]: p for p in canary.probes(FIX)}
    assert len(pf) == 4
    for pid, findings in pf.items():
        assert findings, f"probe {pid} not caught: the sweep is void"
        assert findings[0].kind == rows[pid]["expect"], (pid, findings[0].line())


def test_unknown_probe_removed_makes_the_zero_void():
    """Regression ratchet: a checker that flags nothing must read as a miss, not a pass."""
    idx = vocab.load_indexes()
    clean = [{"kind": "edges", "id": "X", "field": "relationship_canonical", "value": "HOLDS_ASSET"}]
    pf = canary.probe_findings(clean, idx)
    assert [k for k, v in pf.items() if not v] == ["X"]


def test_routing_maps_agree_with_vocabulary():
    assert canary.map_agreement(vocab.load_indexes()) == []


def test_code_gap_is_closed_and_stays_closed():
    """Every verb the vocabulary types is routed. A new verb is routed in the same change,
    or this goes red."""
    assert canary.code_gap(vocab.load_indexes()) == []
    line, _ = canary.vocab_verdict()
    assert "0 verbs typed in vocab and untyped in code" in line


def test_code_claim_type_column_mirrors_the_code():
    """inputs/vocab/README.md: `code_claim_type` is what the code routes today. Office-holding
    verbs route by target and read `office_holding`; an unrouted verb reads blank."""
    from wt.dossier import classify
    for r in vocab.index("relationship_canonical").rows:
        v = r["pref_label"]
        want = ("office_holding" if v in classify.OFFICE_HOLDING_VERBS
                else classify.VERB_CLAIM_TYPE.get(v, ""))
        assert r["code_claim_type"] == want, (v, r["code_claim_type"], want)


def test_export_verdict_green():
    line, ok = canary.export_verdict(FIX)
    assert ok, line


def test_cq_verdict_green():
    line, ok = canary.cq_verdict(FIX)
    assert ok, line


def test_structural_verb_is_no_claim():
    sg = canary.load_fixture(FIX)
    ans = canary.cq_answers(sg)
    assert "E90065" not in ans["cq4_edges_resting_only_on_secondary"]


def test_representation_polarity_inverts():
    sg = canary.load_fixture(FIX)
    ans = canary.cq_answers(sg)
    # REPRESENTED_BY (E90069, E90071) inverts to counsel -> client; REGISTERED_FARA_FOR (E90031) runs
    # registrant -> foreign principal as stored
    assert ans["cq3_representation_polarity"] == [
        "agent=wt-O90207 client=wt-O90138", "agent=wt-P90003 client=wt-O90150",
        "agent=wt-P90008 client=wt-O90138"]


@pytest.mark.live_graph
def test_live_canon_values_are_known():
    """The live sweep: every value in canon is a preferred or alternative label.
    Deselected in CI; run on a local machine. Deprecated-value findings are the fold
    backlog, unknown-value findings are new terms owed a vocabulary row."""
    from wt import paths
    from wt.dossier.loader import _read
    idx = vocab.load_indexes()
    f = vocab.check_rows("edges", _read(paths.EDGES) + _read(paths.EDGES_LEAF), idx)
    f += vocab.check_rows("documents", _read(paths.DOCUMENTS), idx)
    unknown = [x for x in f if x.kind == "unknown_value"]
    assert unknown == [], [x.line() for x in unknown[:10]]
