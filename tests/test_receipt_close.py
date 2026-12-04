"""D5 phase 1 (Velocity Rebalance, 2026-07-02) — receipt-driven close-out writers.

Covers tools/loops/receipt_writers.py (loaded by path, the repo idiom for tools/loops)
and the ops_check the close-the-loop rule Open_Loops hygiene lint. no live data: everything runs on
tmp_path fixtures; no live canonical, no live bookkeeping files.
"""
import importlib.util as _ilu
import json
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(relpath, name):
    spec = _ilu.spec_from_file_location(name, _ROOT / relpath)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rw = _load("tools/loops/receipt_writers.py", "receipt_writers")
oc = _load("ops_check.py", "ops_check")


def _receipt(**over):
    r = {
        "job_id": "TEST-JOB", "ts": "2026-07-02T12:00:00", "applied": True,
        "gate": "GREEN", "bak_suffix": ".bak.test",
        "files": {"nodes_v2.csv": {"rows_before": 100, "rows_after": 103,
                                   "delta": 3, "sha256_after": "abcd1234" * 8}},
        "tier_a_changes": [],
    }
    r.update(over)
    return r


def _write_receipt(tmp_path, **over):
    p = tmp_path / "receipt.json"
    p.write_text(json.dumps(_receipt(**over)), encoding="utf-8")
    return p


# ---------------------------------------------------------------- load_receipt
def test_load_receipt_happy_and_refusals(tmp_path):
    assert rw.load_receipt(_write_receipt(tmp_path))["job_id"] == "TEST-JOB"
    with pytest.raises(rw.ReceiptError):
        rw.load_receipt(tmp_path / "missing.json")
    with pytest.raises(rw.ReceiptError):
        rw.load_receipt(_write_receipt(tmp_path, applied=False))
    with pytest.raises(rw.ReceiptError):
        rw.load_receipt(_write_receipt(tmp_path, gate="RED"))
    with pytest.raises(rw.ReceiptError):
        rw.load_receipt(_write_receipt(tmp_path, files={}))


def test_derived_facts_line_carries_every_number():
    line = rw.derived_facts_line(_receipt())
    assert "TEST-JOB" in line and "gate GREEN" in line
    assert "nodes_v2.csv +3 (100->103 rows" in line and "abcd1234" in line


# ---------------------------------------------------------------- CHANGELOG
def test_append_changelog_preserves_prior_and_derives_facts(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text("# log\n\n## [2026-07-01] old entry\nold body\n", encoding="utf-8")
    rw.append_changelog(p, _receipt(), "Test title", "Authored narrative.", "2026-07-02")
    txt = p.read_text(encoding="utf-8")
    assert txt.startswith("# log\n\n## [2026-07-01] old entry")   # prior bytes intact
    assert "## [2026-07-02] Test title" in txt
    assert "Authored narrative." in txt
    assert "nodes_v2.csv +3 (100->103 rows" in txt               # facts derived, not typed


# ---------------------------------------------------------------- deltas_log
def test_deltas_row_vocab_fail_closed_and_append(tmp_path):
    with pytest.raises(rw.ReceiptError):
        rw.deltas_row("J", "not-a-vocab-token", "text", "src", "2026-07-02")
    row = rw.deltas_row("J", "premise-unverified", "the lesson", "docs/x.md", "2026-07-02")
    p = tmp_path / "deltas_log.csv"
    p.write_bytes(b"date,job,lesson_type,delta,source\r\n2026-07-01,X,other,prior,src\r\n")
    rw.append_deltas(p, row)
    raw = p.read_bytes()
    assert raw.startswith(b"date,job,lesson_type,delta,source\r\n2026-07-01")  # prior intact
    assert b"2026-07-02,J,premise-unverified,the lesson,docs/x.md\r\n" in raw  # CRLF matched


def test_append_deltas_lf_file_stays_lf(tmp_path):
    p = tmp_path / "deltas_log.csv"
    p.write_bytes(b"date,job,lesson_type,delta,source\n")
    rw.append_deltas(p, rw.deltas_row("J", "other", "t", "s", "2026-07-02"))
    raw = p.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"2026-07-02,J,other,t,s\n")


# ---------------------------------------------------------------- RUNNING.md flip
_RUNNING = (
    "# RUNNING\n\n| field | value |\n|-------|-------|\n| job | OTHER-JOB stuff |\n"
    "| status | DONE -- untouched |\n\n---\n\n| field | value |\n|-------|-------|\n"
    "| job | TEST-JOB canonical-writer |\n| status | RUNNING -- staging |\n"
    "| write-scope | work/** |\n")


def test_flip_running_status_touches_only_own_block():
    out = rw.flip_running_status(_RUNNING, "TEST-JOB", "DONE -- committed abc123")
    assert "| status | DONE -- committed abc123 |" in out
    assert "| status | DONE -- untouched |" in out                # other block intact
    assert out.split("---")[0] == _RUNNING.split("---")[0]        # byte-identical prefix


def test_flip_running_status_refuses_zero_or_multi_match():
    with pytest.raises(rw.ReceiptError):
        rw.flip_running_status(_RUNNING, "NO-SUCH-JOB", "x")
    doubled = _RUNNING + "\n---\n\n| job | TEST-JOB again |\n| status | RUNNING |\n"
    with pytest.raises(rw.ReceiptError):
        rw.flip_running_status(doubled, "TEST-JOB", "x")


# ---------------------------------------------------------------- LOCK log + skeleton
def test_append_lock_log_at_eof(tmp_path):
    p = tmp_path / "LOCK.md"
    p.write_text("## 5. Status log\n- old line\n", encoding="utf-8")
    line = rw.append_lock_log(p, _receipt(), "**COMMITTED.**", "2026-07-02")
    txt = p.read_text(encoding="utf-8")
    assert txt.startswith("## 5. Status log\n- old line\n")
    assert txt.endswith(line) and "TEST-JOB" in line and "gate GREEN" in line
    assert rw.append_lock_log(tmp_path / "absent.md", _receipt(), "x", "d") is None


def test_stanza_skeleton_prefills_facts_keeps_author_slots():
    sk = rw.stanza_skeleton(_receipt(), "2026-07-02")
    assert "## Terminal session, TEST-JOB" in sk
    assert "nodes_v2.csv +3" in sk and "<AUTHOR" in sk


# ---------------------------------------------------------------- ops_check the close-the-loop rule lint
_LOOPS = (
    "# Open Loops register\n\n## Open\n\n| Loop | Stage | Owner | Next step |\n"
    "|---|---|---|---|\n"
    "| Clean row | action (in flight) | the maintainer | do the thing |\n"
    "| Done row | OUTCOME: minted the confidence-label rule (2026-06-19) | done | locked |\n"
    "| Bloated row | rec | the maintainer | " + "x" * 950 + " |\n"
    "\n## Closed\n\n- something | OUTCOME: fine here |\n")


def test_open_loops_findings_flags_done_rows_and_bloat_in_open_only():
    f = oc.open_loops_findings(_LOOPS)
    assert any("reached-outcome" in x and "Done row" in x for x in f)
    assert any("row bloat" in x and "Bloated row" in x for x in f)
    assert not any("Clean row" in x for x in f)
    assert not any("something" in x for x in f)          # Closed section exempt
    assert oc.open_loops_findings("## Open\n\n| Loop | Stage | Owner | Next step |\n|---|---|---|---|\n| ok | action | me | next |\n") == []


def test_open_loops_check_registered_warn_only_and_never_skip_unchanged():
    names = [n for n, _ in oc.CHECKS]
    assert "open_loops" in names
    assert "open_loops" not in oc.NEVER_SKIP
    assert oc.NEVER_SKIP == {"canonical_presence", "uncommitted_canon",
                             "recent_commit_scope", "stranded_canon"}


# ---------------------------------------------------------------------------
# the sweep receipt
# ---------------------------------------------------------------------------

def test_sweep_block_is_refuse_closed_and_pure():
    b = rw.sweep_block(planted_probe_hit=True, rows_pulled=289, rows_cited=88,
                       negatives_read=20, negatives_note="all twenty were other organizations")
    assert b == {"planted_probe_hit": True, "rows_pulled": 289, "rows_cited": 88,
                 "negatives_read": 20, "negatives_note": "all twenty were other organizations"}
    with pytest.raises(rw.ReceiptError):
        rw.sweep_block(planted_probe_hit=False, rows_pulled=1, rows_cited=0,
                       negatives_read=0, negatives_note="")   # a missed probe voids the sweep
    with pytest.raises(rw.ReceiptError):
        rw.sweep_block(planted_probe_hit=True, rows_pulled=5, rows_cited=9,
                       negatives_read=1, negatives_note="x")   # cited cannot exceed pulled
    with pytest.raises(rw.ReceiptError):
        rw.sweep_block(planted_probe_hit=True, rows_pulled=5, rows_cited=2,
                       negatives_read=0, negatives_note="")    # negatives never sampled


def test_derived_facts_line_carries_the_sweep_when_the_receipt_has_one():
    r = _receipt()
    line = rw.derived_facts_line(r)
    assert "sweep" not in line
    r["sweep"] = rw.sweep_block(planted_probe_hit=True, rows_pulled=289, rows_cited=88,
                                negatives_read=20, negatives_note="none were the subject")
    line = rw.derived_facts_line(r)
    assert "probe hit" in line and "289 pulled" in line and "88 cited" in line and "20 negatives read" in line
