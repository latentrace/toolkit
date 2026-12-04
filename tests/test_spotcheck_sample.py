"""Canaries for tools/loops/spotcheck_sample.py — the stratified semantic
spot-check sampler (the hard rules
exposure 3b: "a sample of every batch" gains a specified, receipted sample).

Contract under test:
- deterministic: same batch_id -> byte-identical sample; the seed is a
  batch-id hash, never wall-clock or global random state.
- budgeted: the sample never exceeds the pinned budget (max rows / pct);
  strata dimensions are dropped in the stated priority order (last first)
  until the surviving cells fit the budget — five-way strata over a
  tens-of-rows batch must not degenerate to sampling the whole batch.
- covering: every surviving stratum cell contributes at least one row
  before any cell contributes a second.
- staged-only: the manifest is written to the caller's path (tmp here),
  never canon; the manifest sha in the receipt is over the written bytes.

Loaded by path (tools/loops is not a package).
"""
import hashlib
import importlib.util
from pathlib import Path

_SS = Path(__file__).resolve().parents[1] / "tools" / "loops" / "spotcheck_sample.py"
_spec = importlib.util.spec_from_file_location("spotcheck_sample", _SS)
ss = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ss)


def _batch(n=30):
    """A synthetic staged batch: the columns real batches carry."""
    rows = []
    for i in range(n):
        rows.append({
            "id": "O%04d" % i,
            "name": ("Quillmere %s Holdings LP" % i) if i % 5 == 0 else ("Acme %s Inc" % i),
            "schema": "Organization" if i % 3 else "Security",
            "tier": ("lead", "tentative", "corroborated")[i % 3],
            "source_ids": "S%03d" % (i % 4),
            "notes": "x" * ((i * 37) % 400),
        })
    return rows


def test_deterministic_same_batch_id():
    rows = _batch()
    a, dims_a = ss.draw_sample(rows, batch_id="BATCH-1", budget=8)
    b, dims_b = ss.draw_sample(rows, batch_id="BATCH-1", budget=8)
    assert a == b and dims_a == dims_b


def test_different_batch_id_reseeds():
    rows = _batch()
    a, _ = ss.draw_sample(rows, batch_id="BATCH-1", budget=8)
    b, _ = ss.draw_sample(rows, batch_id="BATCH-2", budget=8)
    # Same budget, same rows: the draw may overlap but must not be forced
    # identical by a fixed seed.
    assert a != b


def test_budget_is_a_ceiling():
    rows = _batch()
    sample, _ = ss.draw_sample(rows, batch_id="B", budget=6)
    assert len(sample) <= 6


def test_strata_drop_order_under_tight_budget():
    """With a tight budget the later dimensions drop first; the first
    dimension survives."""
    rows = _batch()
    _, dims_used = ss.draw_sample(rows, batch_id="B", budget=3)
    assert dims_used, "at least one dimension must survive"
    assert dims_used[0] == ss.DIMENSIONS[0]
    assert list(dims_used) == list(ss.DIMENSIONS[: len(dims_used)])


def test_cell_coverage_before_repeats():
    rows = _batch()
    sample, dims_used = ss.draw_sample(rows, batch_id="B", budget=12)
    keys = [ss.strata_key(r, dims_used) for r in sample]
    n_cells = len({ss.strata_key(r, dims_used) for r in rows})
    if len(sample) <= n_cells:
        assert len(set(keys)) == len(keys), "no cell repeats before all cells covered"


def test_small_batch_never_oversampled():
    rows = _batch(4)
    sample, _ = ss.draw_sample(rows, batch_id="B", budget=10)
    assert len(sample) <= 4


def test_manifest_roundtrip_and_sha(tmp_path):
    rows = _batch()
    out = tmp_path / "manifest.csv"
    sha = ss.write_manifest(rows, batch_id="BATCH-9", budget=8, out_path=out)
    assert out.exists()
    text = out.read_bytes()
    assert sha == hashlib.sha256(text).hexdigest()
    head = text.decode("utf-8").splitlines()[0]
    for col in ("batch_id", "row_index", "strata_key", "id", "name"):
        assert col in head


def test_trap_adjacency_flag():
    assert ss.trap_adjacent("Quillmere Capital Management GP LLC")
    assert not ss.trap_adjacent("Plainname Widgets")
