"""Canaries for the advisory pre-annotation harness (D7 promotion; hardened
per the uncorrelated-verification adoption). Stub judges only — no live models, no live
canonical. The load-bearing proofs: the starvation poison test (flagger
reasoning never reaches a prompt), the fail-closed paths (every deviation drops the
advisory, nothing silently passes), and the pre-registered demotion ratchet.
"""
import pytest

from wt.graph import preannotate as pa


REVIEW_ROW = {
    "cand_id": "C-1", "cand_name": "Zeta Improvement Fund LP", "schema": "org",
    "near_id": "O90900", "near_name": "Zeta Improvement Fund II LP",
    # the flagger's reasoning surface, poisoned with sentinels that must never leak
    "disposition": "POISON_DISPOSITION", "basis": "POISON_BASIS",
    "suggested_note": "POISON_NOTE", "all_matches": "POISON_MATCHES",
}
CANON_ROW = {
    "id": "O90900", "name": "Zeta Improvement Fund II LP", "schema": "Organization",
    "leiCode": "549300ZZZZZZZZZZZZ99", "registrationNumber": "CIK:0001111111",
    "notes": "POISON_CANON_NOTES [adjudicated distinct 2026-06-05]",
}

DOCTRINE = "Doctrine v2 stub: adjudicate strictly; when uncertain, ROUTE.\n"


@pytest.fixture
def doctrine_path(tmp_path):
    p = tmp_path / "doctrine_v2.md"
    p.write_text(DOCTRINE, encoding="utf-8")
    return str(p)


def run_one(annotator, verifier, doctrine_path):
    return pa.preannotate([dict(REVIEW_ROW)], {"O90900": dict(CANON_ROW)},
                          doctrine_path, annotator, verifier)[0]


# --- context starvation ---

def test_poisoned_reasoning_never_reaches_either_prompt(doctrine_path):
    seen = []

    def annotator(prompt):
        seen.append(prompt)
        return "SAME"

    def verifier(prompt):
        seen.append(prompt)
        return "PASS"

    run_one(annotator, verifier, doctrine_path)
    assert len(seen) == 2
    for prompt in seen:
        for sentinel in ("POISON_DISPOSITION", "POISON_BASIS", "POISON_NOTE",
                         "POISON_MATCHES", "POISON_CANON_NOTES"):
            assert sentinel not in prompt
    # the records themselves DID reach both prompts
    assert all("Zeta Improvement Fund" in p for p in seen)


def test_starve_is_whitelist_only():
    packet = pa.starve(REVIEW_ROW, CANON_ROW)
    assert set(packet["candidate"]) == set(pa.CAND_FIELDS)
    assert set(packet["canon"]) == set(pa.NODE_FIELDS)
    assert "notes" not in packet["canon"]


def test_starve_fail_closed_on_malformed_row():
    with pytest.raises(ValueError):
        pa.starve({"cand_id": "", "cand_name": "x"}, {})


def test_verifier_never_sees_annotator_prompt_or_doctrine(doctrine_path):
    prompts = {}

    def annotator(prompt):
        prompts["annotator"] = prompt
        return "ROUTE"

    def verifier(prompt):
        prompts["verifier"] = prompt
        return "PASS"

    run_one(annotator, verifier, doctrine_path)
    assert DOCTRINE.strip() in prompts["annotator"]
    assert DOCTRINE.strip() not in prompts["verifier"]      # decorrelated
    assert "ADVISORY: ROUTE" in prompts["verifier"]
    assert "Acceptance criteria" in prompts["verifier"]


# --- one-line contracts ---

def test_advisory_and_verdict_vocab_exact():
    assert pa.parse_advisory("  SAME \n") == "SAME"
    assert pa.parse_verdict("PASS") == "PASS"
    for bad in ("same", "SAME, because the LEIs match", "SAME\nDISTINCT", "",
                "MERGE", "PASS"):
        with pytest.raises(pa.JudgeError):
            pa.parse_advisory(bad)
    for bad in ("pass", "PASS because the IDs match", "PASS\nFAIL", "",
                "PASS.", "OK", "SAME"):
        with pytest.raises(pa.JudgeError):
            pa.parse_verdict(bad)


# --- fail-closed canaries (the DONE-WHEN proof) ---

def test_annotator_exception_fails_closed(doctrine_path):
    def annotator(prompt):
        raise RuntimeError("model timeout")

    row = run_one(annotator, lambda p: "PASS", doctrine_path)
    assert row["advisory"] == ""
    assert row["advisory_status"].startswith("failed_closed:annotator")


def test_malformed_advisory_fails_closed(doctrine_path):
    row = run_one(lambda p: "SAME, because the LEIs match", lambda p: "PASS",
                  doctrine_path)
    assert row["advisory"] == ""
    assert row["advisory_status"].startswith("failed_closed:annotator")


def test_verifier_fail_drops_the_advisory(doctrine_path):
    row = run_one(lambda p: "SAME", lambda p: "FAIL", doctrine_path)
    assert row["advisory"] == ""
    assert row["advisory_status"] == "failed_closed:verifier_fail"


def test_verifier_exception_fails_closed(doctrine_path):
    def verifier(prompt):
        raise RuntimeError("empty-toolset model unavailable")

    row = run_one(lambda p: "DISTINCT", verifier, doctrine_path)
    assert row["advisory"] == ""
    assert row["advisory_status"].startswith("failed_closed:verifier")


def test_malformed_verdict_fails_closed(doctrine_path):
    row = run_one(lambda p: "DISTINCT", lambda p: "PASS — criteria met",
                  doctrine_path)
    assert row["advisory"] == ""
    assert row["advisory_status"].startswith("failed_closed:verifier")


def test_clean_pass_annotates_and_item_still_reaches_human(doctrine_path):
    row = run_one(lambda p: "DISTINCT", lambda p: "PASS", doctrine_path)
    assert row["advisory"] == "DISTINCT"
    assert row["advisory_status"] == "annotated"
    # the original review row survives untouched: the human sees everything
    assert row["disposition"] == "POISON_DISPOSITION"
    assert row["cand_id"] == "C-1"


def test_missing_near_node_is_not_an_error(doctrine_path):
    rows = pa.preannotate([dict(REVIEW_ROW, near_id="O90404")], {}, doctrine_path,
                          lambda p: "ROUTE", lambda p: "PASS")
    assert rows[0]["advisory"] == "ROUTE"


# --- doctrine as gate-code ---

def test_missing_doctrine_refuses_the_run(tmp_path):
    with pytest.raises(pa.DoctrineError):
        pa.preannotate([dict(REVIEW_ROW)], {}, str(tmp_path / "absent.md"),
                       lambda p: "ROUTE", lambda p: "PASS")


def test_blank_doctrine_refuses_the_run(tmp_path):
    p = tmp_path / "doctrine_v2.md"
    p.write_text("   \n\n", encoding="utf-8")
    with pytest.raises(pa.DoctrineError):
        pa.load_doctrine(str(p))


def test_doctrine_version_is_stable_and_stamped(doctrine_path):
    _, v1 = pa.load_doctrine(doctrine_path)
    _, v2 = pa.load_doctrine(doctrine_path)
    assert v1 == v2 and len(v1) == 12
    row = run_one(lambda p: "ROUTE", lambda p: "PASS", doctrine_path)
    assert row["advisory_doctrine"] == v1


# --- agreement log + demotion ratchet ---

def test_agreement_row_vocab_fail_closed():
    with pytest.raises(ValueError):
        pa.agreement_row("C-1", "MERGE", "same", "abc", "B1", "claude")
    with pytest.raises(ValueError):
        pa.agreement_row("C-1", "SAME", "merged", "abc", "B1", "claude")


def test_ratchet_clean_batch_passes():
    rows = [pa.agreement_row("C-1", "DISTINCT", "distinct", "v", "B1", "claude"),
            pa.agreement_row("C-2", "ROUTE", "hold", "v", "B1", "claude"),
            pa.agreement_row("C-3", "SAME", "same", "v", "B1", "claude")]
    ok, reasons = pa.ratchet_check(rows)
    assert ok and not reasons


def test_ratchet_demotes_on_a_single_false_merge():
    rows = [pa.agreement_row("C-1", "SAME", "distinct", "v", "B1", "claude")]
    ok, reasons = pa.ratchet_check(rows)
    assert not ok
    assert any(r.startswith("false_merge") for r in reasons)


def test_ratchet_demotes_on_missed_route():
    rows = [pa.agreement_row("C-1", "DISTINCT", "hold", "v", "B1", "claude"),
            pa.agreement_row("C-2", "ROUTE", "hold", "v", "B1", "claude")]
    ok, reasons = pa.ratchet_check(rows)
    assert not ok
    assert any(r.startswith("route_recall") for r in reasons)


def test_ratchet_no_held_pairs_is_trivially_met():
    rows = [pa.agreement_row("C-1", "DISTINCT", "distinct", "v", "B1", "claude")]
    ok, reasons = pa.ratchet_check(rows)
    assert ok and not reasons


def test_agreement_row_records_the_verifier_family():
    # P8: cross-family judging is measurable when rows name the verifier's model
    # family (loop_runtime.family_of supplies it). The param is additive -- blank
    # stays permitted for pre-existing rows -- so the pin is: passed = recorded.
    row = pa.agreement_row("C-1", "ROUTE", "hold", "v", "B1", "claude")
    assert row["verifier_family"] == "claude"
    legacy = pa.agreement_row("C-2", "ROUTE", "hold", "v", "B1")
    assert legacy["verifier_family"] == ""
