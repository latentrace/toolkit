"""Canaries for the D1 record-only verdict append on the canon-commit path
(tools/commit_canon.py). The append is detection+audit, never a gate: it
RECORDS a verdict AFTER the gate already decided, and is FAIL-SOFT -- a verdict-log
error must never unwind the committed change or change the process exit code.

no live data: the append helper is exercised against a tmp file / a monkeypatched
verdict_log, never the live inputs/verdict_log.csv. commit_canon.py is a standalone
script (tools/, not a package) -> load it by path, the established repo idiom.
"""
import csv
import importlib.util
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_CC = _ROOT / "tools" / "commit_canon.py"

_spec = importlib.util.spec_from_file_location("commit_canon", _CC)
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)


def test_verdict_fields_map_to_in_vocab_tokens_never_auto():
    # Tier-B (human-keyed token cleared) -> expected-delta;the maintainer, approved
    verifier, verdict = cc._verdict_fields_for_commit(tier="B", auto=False, token_ok=True)
    assert verifier == "expected-delta;the maintainer"
    assert verdict == "approved"
    # Tier-A (predicate-satisfied, no human) -> expected-delta (NEVER the off-vocab "auto")
    verifier_a, verdict_a = cc._verdict_fields_for_commit(tier="A", auto=True, token_ok=False)
    assert verifier_a == "expected-delta"
    assert verdict_a == "approved"
    assert "auto" not in (verifier + verifier_a)


def test_recorded_verdict_row_passes_the_ledger_vocab(tmp_path):
    p = tmp_path / "verdict_log.csv"
    cc._record_canon_verdict(expected_delta="nodes 0/3 changed", tier="B", auto=False,
                             token_ok=True, run_id="R099", evidence_ref="work/x.bak",
                             reversal_ref="", commit_sha="deadbeef",
                             note="JOB | human-keyed token", verdict_path=p)
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    assert len(rows) == 1
    r = rows[0]
    assert r["gate_type"] == "canon-write"
    assert r["verdict"] == "approved"
    assert r["verifier"] == "expected-delta;the maintainer"
    assert r["commit_sha"] == "deadbeef"
    assert r["gate_id"] == "deadbeef"   # the commit sha keys the canon-write gate event
    # reversal_ref synthesized from the commit sha when the caller supplies none
    assert r["reversal_ref"] == "git revert deadbeef"
    # and the recorded row passes the ledger's own fail-closed vocab guard
    import sys
    sys.path.insert(0, str(_ROOT / "tools" / "loops"))
    import verdict_log as vl
    assert vl.validate_rows(rows) == []


def test_record_verdict_is_fail_soft(monkeypatch, tmp_path):
    # a verdict-log failure must NEVER propagate -- it would unwind an already-landed commit
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(cc.verdict_log, "append_row", boom)
    # must return normally (no raise); the recording is best-effort audit, not a gate
    cc._record_canon_verdict(expected_delta="x", tier="A", auto=True, token_ok=False,
                             run_id="", evidence_ref="", reversal_ref="",
                             commit_sha="abc", note="", verdict_path=tmp_path / "v.csv")
