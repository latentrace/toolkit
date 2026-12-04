"""Tier-ladder invariant at the two fail-closed boundaries.

1. wt.security.gate check #6 -- the tier vocabulary (4 ladder values, non-blank)
   and the ground_truth >= 0.69 confidence floor, held at the commit-boundary
   gate (the money precedent). Blank/unparseable confidence on a
   ground_truth edge fails CLOSED here.
2. wt.dossier.claims.renders_as_claim -- the PUBLISHABLE_TIERS allowlist, so a
   blank/typo'd/novel tier value is
   suppressed at the reader surface instead of rendering as a chipped claim.

Frozen synthetic frames only; never reads live canonical. ASCII-only.
"""
import pandas as pd

from wt.dossier import claims
from wt.security import gate


# --- gate check #6: tier vocabulary + ground_truth floor ---------------------

def _write_csvs(d, edges_extra=None, leaf_extra=None, drop_edge_cols=()):
    """Five minimal valid CSVs with clean tier columns; overridable per test.
    Baseline is GREEN; each test turns exactly one cell bad."""
    nodes = pd.DataFrame({"id": ["O1", "O2"], "schema": ["Organization", "Organization"],
                          "name": ["A", "B"], "status": ["", ""], "notes": ["", ""]})
    edges = pd.DataFrame({"edge_id": ["E1"], "source": ["O1"], "target": ["O2"],
                          "relationship_canonical": ["FUNDED"], "source_ids": ["S1"],
                          "notes": [""], "tier": ["ground_truth"],
                          "confidence_score": ["0.69"]})
    leaf = pd.DataFrame({"edge_id": ["E2"], "source": ["O1"], "target": ["O2"],
                         "relationship_canonical": ["HOLDS_ASSET"], "source_ids": [""],   # vocab (check #7)
                         "notes": [""], "tier": ["lead"], "confidence_score": [""]})
    deals = pd.DataFrame({"id": ["D1"], "notes": [""]})
    docs = pd.DataFrame({"id": ["S1"], "notes": [""]})
    if edges_extra:
        for k, v in edges_extra.items():
            edges[k] = [v]
    if leaf_extra:
        for k, v in leaf_extra.items():
            leaf[k] = [v]
    for c in drop_edge_cols:
        edges = edges.drop(columns=[c])
    for name, df in [("nodes_v2.csv", nodes), ("edges_v2.csv", edges),
                     ("edges_v2_leaf.csv", leaf), ("deals_v2.csv", deals),
                     ("documents_v2.csv", docs)]:
        df.to_csv(d / name, index=False)


def test_gate_green_on_clean_tiers(tmp_path):
    _write_csvs(tmp_path)
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is True, res.failures


def test_gate_red_on_off_vocab_tier(tmp_path):
    # a typo'd ladder value ('Lead' capitalized) is off-vocab, not a fifth tier.
    _write_csvs(tmp_path, edges_extra={"tier": "Lead"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("tier" in f for f in res.failures)


def test_gate_red_on_blank_tier(tmp_path):
    _write_csvs(tmp_path, edges_extra={"tier": ""})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("off-vocab/blank" in f for f in res.failures)


def test_gate_red_on_leaf_off_vocab_tier(tmp_path):
    # both edge files are covered; any rewire-or-scan covers BOTH (the invariant).
    _write_csvs(tmp_path, leaf_extra={"tier": "verified"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("edges leaf tier" in f for f in res.failures)


def test_gate_red_on_ground_truth_below_floor(tmp_path):
    _write_csvs(tmp_path, edges_extra={"confidence_score": "0.33"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("confidence floor" in f for f in res.failures)


def test_gate_red_on_ground_truth_blank_confidence(tmp_path):
    # fail-closed: the gate refuses a blank-confidence ground_truth row.
    _write_csvs(tmp_path, edges_extra={"confidence_score": ""})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("confidence floor" in f for f in res.failures)


def test_gate_floor_ignores_non_ground_truth_confidence(tmp_path):
    # a corroborated edge below 0.69 is fine -- the floor binds ground_truth only.
    _write_csvs(tmp_path, edges_extra={"tier": "corroborated",
                                       "confidence_score": "0.10"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is True, res.failures


def test_gate_tolerates_absent_tier_column(tmp_path):
    # mid-migration CSV without tier scores zero, visibly noted (defensive-_col
    # contract; also what keeps the existing tier-less test frames green).
    _write_csvs(tmp_path, drop_edge_cols=("tier", "confidence_score"))
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is True, res.failures
    assert any("tier column absent" in ln for ln in res.lines)


def test_gate_tolerates_absent_confidence_column(tmp_path):
    # tier present but confidence column missing: vocabulary still enforced,
    # floor visibly unchecked rather than crashed or false-failed.
    _write_csvs(tmp_path, drop_edge_cols=("confidence_score",))
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is True, res.failures
    assert any("floor unchecked" in ln for ln in res.lines)


# --- renders_as_claim: the publishable allowlist -----------------------------

def test_publishable_tiers_render():
    assert claims.renders_as_claim({"tier": "corroborated"}) is True
    assert claims.renders_as_claim({"tier": "ground_truth"}) is True


def test_suppressed_tiers_do_not_render():
    assert claims.renders_as_claim({"tier": "lead"}) is False
    assert claims.renders_as_claim({"tier": "tentative"}) is False


def test_unknown_tier_fails_closed():
    # the flip's point: blank, typo'd, or novel tier values suppress instead of
    # publishing (the old blocklist rendered all three as chipped body claims).
    assert claims.renders_as_claim({"tier": ""}) is False
    assert claims.renders_as_claim({"tier": "Lead"}) is False
    assert claims.renders_as_claim({"tier": "verified"}) is False
    assert claims.renders_as_claim({}) is False


def test_gate_constants_bound_to_their_source_homes():
    # the divergent-copy lesson: literal copies bound by assertion. The floor is
    # state.py's report constant promoted to the gate; the vocabulary is the same
    # ladder claims.py splits into suppressed + publishable. (merge_leg4's
    # TIER_RANK is a run-on-execute script that refuses import, so it cannot be
    # bound here; these two are the live consumer homes.)
    import state
    assert gate.GROUND_TRUTH_CONF_FLOOR == state.GROUND_TRUTH_FLOOR
    assert gate.TIER_VOCAB == claims.SUPPRESSED_TIERS | claims.PUBLISHABLE_TIERS
