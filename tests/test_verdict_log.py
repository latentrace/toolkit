"""Canaries for the gate verdict ledger (Hermes `maestro`-inspired build, 2026-06-28).

Pure functions + an append API exercised against a tmp file -- never the live
inputs/verdict_log.csv (no live data). Mirrors the cycle_report vocab-guard discipline.
"""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import verdict_log as vl  # noqa


def test_header_is_the_pinned_schema():
    # 2026-09-26 (a column): the overrule pair joins at the END, so
    # every legacy reader's positional columns are unchanged; the legacy width is pinned too.
    assert vl.VERDICT_HEADER == [
        "ts", "gate_id", "gate_type", "run_id", "claim", "evidence_ref",
        "verifier", "verdict", "reversal_ref", "commit_sha", "note",
        "overruled", "overruled_why",
    ]
    assert vl.LEGACY_WIDTH == 11


def _good():
    return {"ts": "2026-06-28T10:00:00", "gate_id": "G1", "gate_type": "canon-write",
            "run_id": "R020", "claim": "edges +9", "evidence_ref": "work/x.bak",
            "verifier": "expected-delta;state.py;the maintainer", "verdict": "approved",
            "reversal_ref": "git revert abc", "commit_sha": "abc123", "note": "ok"}


def test_validate_flags_bad_vocab_only():
    assert vl.validate_rows([_good()]) == []
    bad = _good()
    bad["gate_type"] = "bogus"
    bad["verdict"] = "bogus"
    bad["verifier"] = "expected-delta;made-up"
    fields = {f for _id, f, _v in vl.validate_rows([bad])}
    assert fields == {"gate_type", "verdict", "verifier"}


def test_guard_is_fail_closed():
    with pytest.raises(SystemExit) as e:
        vl.guard([{"gate_id": "B", "gate_type": "nope", "verdict": "match", "verifier": ""}])
    assert e.value.code == 2
    assert vl.guard([_good()]) is None  # clean -> no exit


def test_success_signal_from_verifiers():
    # >=2 hard verifiers + a passing verdict -> 5 (the multi-hard-signal anchor)
    assert vl.success_signal_from_verifiers(["expected-delta", "suite"], "match") == 5
    # exactly one hard verifier + passing -> 4 (a real verified signal)
    assert vl.success_signal_from_verifiers(["the maintainer"], "approved") == 4
    # passing verdict but no hard verifier -> 2 (clean, nothing hard)
    assert vl.success_signal_from_verifiers([], "approved") == 2
    # a non-passing verdict carries no success signal (the failure axis is separate)
    assert vl.success_signal_from_verifiers(["suite"], "mismatch") == 0
    assert vl.success_signal_from_verifiers(["the maintainer"], "held") == 0


def test_append_row_validates_then_writes(tmp_path):
    p = tmp_path / "verdict_log.csv"
    vl.append_row(_good(), path=p)
    vl.append_row({**_good(), "gate_id": "G2", "verdict": "held"}, path=p)
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    assert [r["gate_id"] for r in rows] == ["G1", "G2"]
    assert rows[0]["verdict"] == "approved"


def test_append_row_refuses_bad_vocab_without_writing(tmp_path):
    p = tmp_path / "verdict_log.csv"
    with pytest.raises(ValueError):
        vl.append_row({**_good(), "verdict": "definitely-not-a-verdict"}, path=p)
    assert not p.exists()  # refuse-closed: nothing written
