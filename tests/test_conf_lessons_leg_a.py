"""what the reader is told.

A.1 the three approved wordings live in the report template (Methodology carries the model-use
    line and the three cautions; a Previously reported section precedes the ledger);
A.2 `deliverable.py::prior_coverage` WARNs on a findings document with no Previously reported
    section, and on one whose section is not the five-column table;
A.3 the judge receipt records what judged it (skill blob, model id, checker blob); the verdict
    ledger can record an overruled hold as a column, width-aware against the live file;
    the cycle report prints escaped errors and overruled holds per period.
no live data: fixtures inline or under tmp_path; the live ledger is never opened.
"""
import csv
import importlib.util
import json
import pathlib

import pytest

from wt.checkers import deliverable as dl
from wt.checkers import judge as jd

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vl = _load("tools/loops/verdict_log.py", "verdict_log_a")
cr = _load("tools/loops/cycle_report.py", "cycle_report_a")


def _kinds(results):
    return {k for r in results for k, _ in r.violations}


# ---------------------------------------------------------------- A.1 the template


# ---------------------------------------------------------------- A.2 the lint

_FINDINGS_DOC = ("# LATENT TRACE\n\n## Example: a title\n\n"
                 "<!-- meta: label=REPORT; number=1; published=2026-09-26; asof=2026-09-25 -->\n\n"
                 "## What matters\n\n**1. A finding.** [Primary] The record says so.\n\n"
                 "## 01 What happened?\n\n### The record shows one thing\n\nA sentence.\n\n"
                 "## Methodology\n\nSources are the filings read.\n\n")


def test_findings_document_without_prior_coverage_warns():
    kinds = _kinds(dl.lint(_FINDINGS_DOC))
    assert "prior_coverage_missing" in kinds
    assert "prior_coverage" in dl.WARN_LINTS
    assert {"prior_coverage_missing", "prior_coverage_shape"} <= set(dl.WARN_LINT_KINDS)
    # warn class never blocks: the lint's own result is never among the fail-class results
    assert all(r.ok or r.name in dl.WARN_LINTS for r in dl.lint(_FINDINGS_DOC) if r.name == "prior_coverage")


_PRIOR_KINDS = {"prior_coverage_missing", "prior_coverage_shape", "prior_coverage_no_verdict"}


def test_prior_coverage_section_must_be_the_table_with_a_coverage_verdict():
    prose = _FINDINGS_DOC + "## Previously reported\n\nNobody has reported this.\n\n"
    assert "prior_coverage_shape" in _kinds(dl.lint(prose))
    five = (_FINDINGS_DOC + "## Previously reported\n\n"
            "| Finding | Reported by | Date | URL | What this package adds |\n|---|---|---|---|---|\n"
            "| The signed instruments | The Gazette, J. Doe | 2026-03-02 | https://example.org/a | the payee's registry filing |\n"
            "| The unsigned term sheet | none found: two searches of the outlet's archive, 2026-09-25 | | | the filed copy |\n\n")
    kinds = _kinds(dl.lint(five))
    # the five-column shape of an earlier job A.1 still reads as the table; what it lacks is the verdict
    assert "prior_coverage_no_verdict" in kinds and not {"prior_coverage_missing", "prior_coverage_shape"} & kinds
    six = (_FINDINGS_DOC + "## Previously reported\n\n"
           "| Finding | Reported by | Date | URL | Coverage | What this package adds |\n|---|---|---|---|---|---|\n"
           "| The signed instruments | The Gazette, J. Doe | 2026-03-02 | https://example.org/a | under-reported | the payee's registry filing |\n"
           "| The unsigned term sheet | none found: two searches of the outlet's archive, 2026-09-25 | | | novel | the filed copy |\n\n"
           "The term sheet was on the county's record by 2026-02-04; the first report found is dated 2026-03-02.\n\n")
    assert not _PRIOR_KINDS & _kinds(dl.lint(six))
    bad_word = six.replace("| novel |", "| probably new |")
    results = [r for r in dl.lint(bad_word) if r.name == "prior_coverage"]
    assert any(k == "prior_coverage_shape" and "probably new" in msg for r in results for k, msg in r.violations)
    assert "prior_coverage_no_verdict" in dl.WARN_LINT_KINDS and set(dl.COVERAGE_WORDS) == {"novel", "none located", "under-reported", "well-covered"}


def test_prior_coverage_is_silent_off_the_standard_and_without_findings():
    legacy = "# Memo\n\nSome prose with no meta line.\n"
    assert not {"prior_coverage_missing", "prior_coverage_shape"} & _kinds(dl.lint(legacy))
    no_findings = ("# LATENT TRACE\n\n## A title\n\n<!-- meta: label=NOTE; published=2026-09-26; asof=2026-09-25 -->\n\n"
                   "## Methodology\n\nSources.\n")
    assert "prior_coverage_missing" not in _kinds(dl.lint(no_findings))


def test_the_report_template_itself_is_green_on_prior_coverage():
    for name in ("report.md", "briefing.md"):
        text = (_ROOT / "tools" / "lt_doc_template" / name).read_text(encoding="utf-8")
        assert not _PRIOR_KINDS & _kinds(dl.lint(text, base_dir=_ROOT / "tools" / "lt_doc_template")), name
        prior = text.split("## Previously reported", 1)[1].split("## Source ledger", 1)[0]
        # the briefing's narrow form keeps the verdict in "Standing of the addition"
        assert ("| Coverage |" in prior or "| Standing of the addition |" in prior), name
        assert "the first report found is dated" in prior, name


# ---------------------------------------------------------------- A.3 the judge receipt

def test_blob_id_is_gits_blob_sha1(tmp_path):
    p = tmp_path / "x.txt"
    p.write_bytes(b"hello\n")
    assert jd.blob_id(p) == "ce013625030ba8dba906f756967f9e9ca394464a"   # `git hash-object` of "hello\n"


def test_receipt_records_what_judged_it(tmp_path):
    md = tmp_path / "doc.md"
    doc = "<!-- meta: label=REPORT; published=2026-09-26; asof=2026-09-25 -->\n\n## T\n\nbody\n"
    md.write_text(doc, encoding="utf-8")
    out = jd.write(md, doc, reviewer="editorial-judge subagent",
                   verdicts={"publish": 1, "revise": 0, "hold": 0}, model_id="claude-fable-5-1")
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["schema"] == jd.SCHEMA == 5          # 5: the judged front, post-pass edits
    assert data["front_sha256"] == ""                # no What matters, so no front to record
    assert data["model_id"] == "claude-fable-5-1"
    assert len(data["judge_skill_blob"]) == 40 and len(data["checkers_version"]) == 40
    assert data["judge_skill_blob"] == jd.blob_id(_ROOT / "skills" / "lt-editorial-judge" / "SKILL.md")
    assert data["checkers_version"] == jd.blob_id(_ROOT / "wt" / "checkers" / "deliverable.py")
    assert jd.check(md, doc) == []                    # the current schema satisfies the gate


# ---------------------------------------------------------------- A.3 the verdict ledger

def _good():
    return {"ts": "2026-09-26T10:00:00", "gate_id": "G1", "gate_type": "adjudication",
            "run_id": "R1", "claim": "hold on finding 2", "evidence_ref": "doc.judge.json",
            "verifier": "the maintainer", "verdict": "held", "reversal_ref": "", "commit_sha": "abc", "note": ""}


def test_header_gains_the_overrule_columns_at_the_end():
    assert vl.VERDICT_HEADER[-2:] == ["overruled", "overruled_why"]
    assert vl.VERDICT_HEADER[:11] == ["ts", "gate_id", "gate_type", "run_id", "claim", "evidence_ref",
                                       "verifier", "verdict", "reversal_ref", "commit_sha", "note"]


def test_overruled_is_a_closed_value_and_needs_a_reason():
    ok = {**_good(), "overruled": "yes", "overruled_why": "the record supports the claim; the maintainer 2026-09-26"}
    assert vl.validate_rows([ok]) == []
    assert vl.validate_rows([{**_good(), "overruled": "maybe"}]) == [("G1", "overruled", "maybe")]
    assert vl.validate_rows([{**_good(), "overruled": "yes", "overruled_why": ""}]) == [("G1", "overruled_why", "")]


def test_append_is_width_aware_against_a_legacy_file(tmp_path):
    p = tmp_path / "verdict_log.csv"
    legacy_header = ",".join(vl.VERDICT_HEADER[:11])
    p.write_text(legacy_header + "\n" + ",".join(["2026-06-28T10:00:00", "G0", "canon-write", "R0", "c", "e",
                                                  "the maintainer", "approved", "", "abc", "ok"]) + "\n", encoding="utf-8")
    vl.append_row(_good(), path=p)                  # a plain row keeps the legacy width
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == legacy_header and lines[-1].count(",") == 10
    with pytest.raises(ValueError):                 # an overrule cannot be dropped silently
        vl.append_row({**_good(), "gate_id": "G2", "overruled": "yes", "overruled_why": "why"}, path=p)
    vl.widen(p)                                     # the one-time, explicit widening
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(vl.VERDICT_HEADER) and all(l.count(",") == 12 for l in lines[1:])
    vl.append_row({**_good(), "gate_id": "G2", "overruled": "yes", "overruled_why": "why"}, path=p)
    rows = list(csv.DictReader(open(p, newline="", encoding="utf-8")))
    assert rows[-1]["overruled"] == "yes" and rows[-1]["overruled_why"] == "why"
    assert rows[0]["note"] == "ok" and rows[0]["overruled"] == ""   # the legacy row's values untouched


def test_fresh_file_is_written_at_full_width(tmp_path):
    p = tmp_path / "v.csv"
    vl.append_row(_good(), path=p)
    assert p.read_text(encoding="utf-8").splitlines()[0] == ",".join(vl.VERDICT_HEADER)


# ---------------------------------------------------------------- A.3 the cycle report

def test_judge_counts_per_period_from_verdict_rows():
    rows = [
        {"ts": "2026-08-03T10:00:00", "verdict": "held", "overruled": "yes", "overruled_why": "x", "note": ""},
        {"ts": "2026-08-20T10:00:00", "verdict": "held", "overruled": "", "overruled_why": "", "note": ""},
        {"ts": "2026-09-02T10:00:00", "verdict": "rejected", "overruled": "", "overruled_why": "",
         "note": "escaped: a killed claim reached the shipped v2"},
        {"ts": "2026-09-09T10:00:00", "verdict": "held", "overruled": "yes", "overruled_why": "y", "note": ""},
        {"ts": "2026-09-10T10:00:00", "verdict": "approved", "note": "ESCAPED: figure 2 total wrong in print"},
    ]
    counts = cr.judge_counts(rows)
    assert counts == {"2026-08": {"escaped_errors": 0, "overruled_holds": 1},
                      "2026-09": {"escaped_errors": 2, "overruled_holds": 1}}
    assert cr.judge_counts([]) == {}


def test_judge_block_prints_both_counts(capsys):
    cr.print_judge_block({"2026-09": {"escaped_errors": 2, "overruled_holds": 1}})
    out = capsys.readouterr().out
    assert "2026-09" in out and "escaped errors 2" in out and "overruled holds 1" in out
