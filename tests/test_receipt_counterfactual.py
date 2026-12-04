"""The sweep receipt's counterfactual field.

A reduction that planted a counterfactual copy (tools/loops/counterfactual.py) records its result beside
the known-answer probe's, refuse-closed in the same way: a leg that reported the real-world value read its
memory, so the reduction is void and no receipt is written for it. A brief that planted none leaves the
field out, and the block is what it was. Pure; no files.
"""
import importlib.util as _ilu
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = _ilu.spec_from_file_location("receipt_writers", _ROOT / "tools" / "loops" / "receipt_writers.py")
rw = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(rw)

BASE = dict(planted_probe_hit=True, rows_pulled=12, rows_cited=9, negatives_read=3,
            negatives_note="three pages carried no figure")


def test_a_brief_that_planted_none_leaves_the_block_as_it_was():
    b = rw.sweep_block(**BASE)
    assert "counterfactual_hit" not in b
    assert set(b) == set(rw.SWEEP_KEYS)
    assert rw.sweep_block(counterfactual_hit=None, **BASE) == b


def test_a_counterfactual_hit_is_recorded_beside_the_probe():
    b = rw.sweep_block(counterfactual_hit=True, **BASE)
    assert b["counterfactual_hit"] is True and b["planted_probe_hit"] is True
    assert "counterfactual_hit" in rw.SWEEP_OPTIONAL_KEYS


@pytest.mark.parametrize("value", [False, "yes", 1, "HIT"])
def test_anything_but_a_hit_is_refused_and_voids_the_reduction(value):
    with pytest.raises(rw.ReceiptError) as e:
        rw.sweep_block(counterfactual_hit=value, **BASE)
    assert "counterfactual" in str(e.value) and "void" in str(e.value)


def test_the_facts_line_names_the_counterfactual_only_when_one_ran():
    r = {"job_id": "J", "ts": "2026-10-28T10:00:00", "files": {}}
    r["sweep"] = rw.sweep_block(**BASE)
    assert "counterfactual" not in rw.derived_facts_line(r)
    r["sweep"] = rw.sweep_block(counterfactual_hit=True, **BASE)
    assert "counterfactual hit" in rw.derived_facts_line(r)
