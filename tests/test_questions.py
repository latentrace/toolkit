"""The questions runner: each question bound to a query, with a verdict.

Every verdict kind is pinned on the invented fixture under tests/fixtures/questions/: `answers` with its rows,
and `cannot answer` with each of its four reasons. The known-answer probe is the planted shared holder P90900, who holds
a vehicle in set a and organizes one in set d. Four decoys sit beside him and none may come back. No test reads live
canon; the live run is the CLI over data/ and stays out of the suite.
"""
from __future__ import annotations

import csv
import functools
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from wt import paths
from wt import questions as wq

FIX = paths.ROOT / "tests" / "fixtures" / "questions"
CANON = FIX / "canon"
BEFORE = FIX / "vocab_before.csv"
AFTER = FIX / "vocab_after.csv"
CATALOGUE = FIX / "catalogue.csv"
WINDOW = "2025-01-20"


def _functions():
    return {"shared_holder": functools.partial(wq.shared_holder, since=WINDOW)}


def _run(vocab=AFTER, functions=None):
    return {v.qid: v for v in wq.run("fixture", canon_dir=CANON, vocab=vocab, catalogue=CATALOGUE,
                                     questions_dir=FIX, functions=functions or _functions())}


# --------------------------------------------------------------------------- #
# the file format
# --------------------------------------------------------------------------- #
def test_needs_parse_kinds_values_and_labels():
    needs = wq.parse_needs("schema:Person; verb:ORGANIZER_OF=organizer; catalogue:?nowhere=an uncatalogued register")
    assert [(n.kind, n.value, n.label) for n in needs] == [
        ("schema", "Person", ""),
        ("verb", "ORGANIZER_OF", "organizer"),
        ("catalogue", "?nowhere", "an uncatalogued register"),
    ]
    assert wq.parse_needs("") == []


def test_needs_parse_refuses_an_unknown_kind():
    with pytest.raises(ValueError, match="unknown need kind"):
        wq.parse_needs("window:2025")


def test_question_file_columns_are_enforced(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("id,question,query\nQ1,x,shared_holder\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        wq.load_questions(bad)


def test_question_status_is_active_or_retired(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text(",".join(wq.QUESTION_COLUMNS) + "\nQ1,x,src,shared_holder,,wrong,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="status"):
        wq.load_questions(bad)


def test_retired_question_needs_a_reason(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text(",".join(wq.QUESTION_COLUMNS) + "\nQ1,x,src,shared_holder,,retired,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="reason"):
        wq.load_questions(bad)


# --------------------------------------------------------------------------- #
# each verdict kind, pinned
# --------------------------------------------------------------------------- #
def test_missing_type():
    v = _run()["Q-TYPE"]
    assert (v.kind, v.reason) == ("cannot answer", "missing type (vessel)")


def test_a_schema_canon_stores_by_subtype_passes_the_type_check():
    """canon stores License, CryptoWallet and Airplane under Security by subtype, and the
    one map in wt.ftm_export.model_spec says which, so a need naming one of them is no missing type."""
    from wt.ftm_export import model_spec
    ctx = wq.Context.build(canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE)
    for schema in ("License", "CryptoWallet", "Airplane"):
        assert schema in model_spec.SUBTYPE_SCHEMAS.values()
        assert wq.check_needs(wq.parse_needs(f"schema:{schema}"), ctx) is None, schema
    v = wq.check_needs(wq.parse_needs("schema:Vessel=vessel"), ctx)
    assert (v.kind, v.reason) == ("cannot answer", "missing type (vessel)")


def test_missing_verb_names_the_link_kind():
    v = _run()["Q-VERB"]
    assert (v.kind, v.reason) == ("cannot answer", "missing verb (kinship)")
    assert "FAMILY_OF" in v.detail


def test_a_deprecated_verb_is_a_missing_verb():
    ctx = wq.Context.build(canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE)
    v = wq.check_needs(wq.parse_needs("verb:DIRECTOR_OF"), ctx)
    assert (v.kind, v.reason) == ("cannot answer", "missing verb (DIRECTOR_OF)")


def test_missing_source_uncatalogued():
    v = _run()["Q-SOURCE"]
    assert (v.kind, v.reason) == ("cannot answer", "missing source (an uncatalogued register)")


def test_missing_source_dropped_row():
    v = _run()["Q-DROPPED"]
    assert (v.kind, v.reason) == ("cannot answer", "missing source (X-02)")
    assert "dropped" in v.detail


def test_not_yet_hydrated_when_no_edge_carries_the_kind():
    v = _run()["Q-HYD"]
    assert (v.kind, v.reason) == ("cannot answer", "not yet hydrated (contribution)")
    assert "DONATED_TO" in v.detail


# --------------------------------------------------------------------------- #
# the property need: a column of a canon file the runner reads
# --------------------------------------------------------------------------- #
def _ctx():
    return wq.Context.build(canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE)


def test_property_need_parses_with_its_label():
    (n,) = wq.parse_needs("property:birthDate=birth date")
    assert (n.kind, n.value, n.label) == ("property", "birthDate", "birth date")
    assert "property" in wq.NEED_KINDS


def test_missing_property_is_a_reason():
    assert "missing property" in wq.REASONS


def test_a_column_no_canon_file_has_is_a_missing_property():
    v = wq.check_needs(wq.parse_needs("schema:Organization; property:capital=paid-in capital"), _ctx())
    assert (v.kind, v.reason) == ("cannot answer", "missing property (paid-in capital)")
    assert "capital" in v.detail


def test_an_unlabelled_property_is_met_by_a_header_in_any_canon_file():
    ctx = _ctx()
    for col in ("schema", "startDate", "doc_type", "closeDate"):    # nodes, edges, documents, deals
        assert wq.check_needs(wq.parse_needs(f"property:{col}"), ctx) is None, col


def test_a_labelled_property_no_row_fills_is_not_yet_hydrated():
    v = wq.check_needs(wq.parse_needs("property:closeDate=close date"), _ctx())
    assert (v.kind, v.reason) == ("cannot answer", "not yet hydrated (close date)")
    assert "closeDate" in v.detail
    assert wq.check_needs(wq.parse_needs("property:amountUsd=deal size"), _ctx()) is None


def test_a_whitespace_value_does_not_fill_a_property(tmp_path):
    for f in CANON.glob("*.csv"):
        (tmp_path / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "deals_v2.csv").write_text("id,name,type,amountUsd,closeDate\nD90900,x,deal,1, \n", encoding="utf-8")
    ctx = wq.Context.build(canon_dir=tmp_path, vocab=AFTER, catalogue=CATALOGUE)
    v = wq.check_needs(wq.parse_needs("property:closeDate=close date"), ctx)
    assert v.reason == "not yet hydrated (close date)"


def test_a_canon_dir_without_core_edges_is_a_file_error(tmp_path):
    """Nodes and core edges are required; a missing core edge file must stop the run, never read as
    an empty graph that turns into a `not yet hydrated` verdict. Leaf, documents and deals stay optional."""
    for f in CANON.glob("*.csv"):
        if f.name != "edges_v2.csv":
            (tmp_path / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        wq.Canon.from_dir(tmp_path)
    (tmp_path / "edges_v2.csv").write_text((CANON / "edges_v2.csv").read_text(encoding="utf-8"), encoding="utf-8")
    for name in ("edges_v2_leaf.csv", "documents_v2.csv", "deals_v2.csv"):
        (tmp_path / name).unlink()
    assert wq.Canon.from_dir(tmp_path).edges


def test_check_order_is_type_verb_property_source_then_hydration():
    ctx = _ctx()
    v = wq.check_needs(wq.parse_needs("property:capital=paid-in capital; verb:FAMILY_OF=kinship"), ctx)
    assert v.reason == "missing verb (kinship)"
    v = wq.check_needs(wq.parse_needs("catalogue:?nowhere=a register; property:capital=paid-in capital"), ctx)
    assert v.reason == "missing property (paid-in capital)"
    v = wq.check_needs(wq.parse_needs("property:closeDate=close date; verb:DONATED_TO=contribution"), ctx)
    assert v.reason == "not yet hydrated (contribution)"
    v = wq.check_needs(wq.parse_needs("property:closeDate=close date; catalogue:X-02"), ctx)
    assert v.reason == "missing source (X-02)"


def test_retired_question_is_not_run():
    v = _run()["Q-OLD"]
    assert v.kind == "retired"
    assert v.rows == []


def test_code_never_sets_answers_wrongly():
    kinds = {v.kind for v in _run().values()}
    assert kinds <= set(wq.VERDICT_KINDS)
    assert "answers wrongly" not in wq.VERDICT_KINDS
    assert {r.split(" (")[0] for r in (v.reason for v in _run().values()) if r} <= set(wq.REASONS)


# --------------------------------------------------------------------------- #
# the known-answer probe: the planted shared holder, and the red-then-green move
# --------------------------------------------------------------------------- #
def test_probe_shared_holder_answers_with_the_planted_holder_only():
    v = _run()["Q-ANS"]
    assert v.kind == "answers"
    holders = {r["holder"] for r in v.rows}
    assert holders == {"P90900"}, holders            # P90901 one set, P90902 lapsed, O90903 not a person, P90904 an agent
    assert {(r["set"], r["vehicle"], r["verb"]) for r in v.rows} == {("a", "V1", "OWNS"), ("d", "V3", "ORGANIZER_OF")}
    assert "c" in v.detail                         # the set with no held vehicle is named


def test_probe_is_red_before_the_organizer_verb_exists():
    v = _run(vocab=BEFORE)["Q-ANS"]
    assert (v.kind, v.reason) == ("cannot answer", "missing verb (organizer)")


def test_window_is_what_excludes_the_lapsed_decoy():
    v = _run(functions={"shared_holder": wq.shared_holder})["Q-ANS"]
    assert {r["holder"] for r in v.rows} == {"P90900", "P90902"}


def test_shared_organization_returns_the_company_across_two_sets_and_no_person():
    """The fixture's decoy for the person query is the probe for this one: O90903 holds a vehicle in two sets."""
    assert wq.GENERIC["shared_organization"] is wq.shared_organization
    v = _run(functions={"shared_holder": wq.shared_organization})["Q-ANS"]
    assert v.kind == "answers"
    assert {r["holder"] for r in v.rows} == {"O90903"}
    assert len({r["set"] for r in v.rows}) >= 2


def test_a_verb_labelled_with_a_set_counts_only_into_that_set(tmp_path):
    """The planted holder owns in set a and organizes in set d. Bound the other way round, neither edge counts."""
    rows = list(csv.DictReader(open(FIX / "fixture.csv", encoding="utf-8", newline="")))
    q = dict(next(r for r in rows if r["id"] == "Q-ANS"))

    def run(needs):
        with open(tmp_path / "fixture.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=wq.QUESTION_COLUMNS)
            w.writeheader()
            w.writerow({**q, "needs": needs})
        (tmp_path / "fixture-sets.csv").write_bytes((FIX / "fixture-sets.csv").read_bytes())
        return wq.run("fixture", canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE, questions_dir=tmp_path,
                      functions=_functions())[0]

    assert {r["holder"] for r in run("verb:OWNS=a; verb:ORGANIZER_OF=d").rows} == {"P90900"}
    assert run("verb:OWNS=d; verb:ORGANIZER_OF=a").rows == []


def test_shared_holder_needs_two_sets_with_a_held_vehicle(tmp_path):
    (tmp_path / "fixture.csv").write_bytes((FIX / "fixture.csv").read_bytes())
    with open(tmp_path / "fixture-sets.csv", "w", encoding="utf-8", newline="") as f:
        f.write("set,node_id,name,status,notes\na,V1,Alpha Vehicle LLC,held,\nb,,Bravo,not held,\n")
    out = {v.qid: v for v in wq.run("fixture", canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE,
                                    questions_dir=tmp_path, functions=_functions())}
    assert (out["Q-ANS"].kind, out["Q-ANS"].reason) == ("cannot answer", "not yet hydrated (sets)")


def test_a_held_set_row_missing_from_canon_counts_as_not_held(tmp_path):
    (tmp_path / "fixture.csv").write_bytes((FIX / "fixture.csv").read_bytes())
    with open(tmp_path / "fixture-sets.csv", "w", encoding="utf-8", newline="") as f:
        f.write("set,node_id,name,status,notes\na,V1,Alpha,held,\nd,V3,Delta,held,\nb,V999,Ghost,held,\n")
    v = {v.qid: v for v in wq.run("fixture", canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE,
                                  questions_dir=tmp_path, functions=_functions())}["Q-ANS"]
    assert v.kind == "answers"
    assert "V999" in v.detail


def test_a_set_status_is_held_not_held_or_lead(tmp_path):
    p = tmp_path / "x-sets.csv"
    p.write_text("set,node_id,name,status,notes\na,V1,Alpha,maybe,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="maybe"):
        wq.load_sets(p)
    p.write_text("set,node_id,name,status,notes\na,,Alpha,lead,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="node_id"):
        wq.load_sets(p)
    assert wq.SET_STATUSES == ("held", "not held", "lead")


def test_a_set_row_with_more_fields_than_columns_is_a_file_error(tmp_path):
    """An unquoted comma in `notes` splits the row; the reader would keep the first five fields and drop the rest."""
    p = tmp_path / "x-sets.csv"
    p.write_text("set,node_id,name,status,notes\na,V1,Alpha,held,one tie, and another\n", encoding="utf-8")
    with pytest.raises(ValueError, match="more fields"):
        wq.load_sets(p)


def test_a_hit_through_a_lead_member_is_reported_apart_and_not_counted():
    """P90905 owns the lead member V5 of set a and holds a position at V3 in set d. Without V5 she sits in one set, so
    she is no shared holder; the detail names her hit through the lead member."""
    v = _run()["Q-ANS"]
    assert v.kind == "answers"
    assert {r["holder"] for r in v.rows} == {"P90900"}
    assert v.head() == "answers: 2 rows"
    assert "1 holder across sets" in v.detail
    lead = v.detail.split("through lead members", 1)[1]
    assert "P90905" in lead and "V5" in lead and "E11" in lead and "not counted" in v.detail


def test_a_lead_member_never_makes_a_set_count_as_held(tmp_path):
    (tmp_path / "fixture.csv").write_bytes((FIX / "fixture.csv").read_bytes())
    with open(tmp_path / "fixture-sets.csv", "w", encoding="utf-8", newline="") as f:
        f.write("set,node_id,name,status,notes\na,V5,Echo,lead,\nd,V3,Delta,held,\n")
    v = {v.qid: v for v in wq.run("fixture", canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE,
                                  questions_dir=tmp_path, functions=_functions())}["Q-ANS"]
    assert (v.kind, v.reason) == ("cannot answer", "not yet hydrated (sets)")


def test_an_unknown_query_is_a_file_error(tmp_path):
    (tmp_path / "fixture.csv").write_text(
        ",".join(wq.QUESTION_COLUMNS) + "\nQ1,x,src,no_such_query,,active,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no_such_query"):
        wq.run("fixture", canon_dir=CANON, vocab=AFTER, catalogue=CATALOGUE, questions_dir=tmp_path, functions={})


def test_dates_pad_partial_end_dates_to_the_end_of_the_period():
    assert wq.date_key("2025", end=True) == "2025-12-31"
    assert wq.date_key("2023-05", end=True) == "2023-05-31"
    assert wq.date_key("2/16/2025") == "2025-02-16"
    assert wq.date_key("") is None
    assert wq.date_key("sometime") is None


# --------------------------------------------------------------------------- #
# rendering and the CLI
# --------------------------------------------------------------------------- #
def test_render_text_one_line_per_question_then_rows():
    out = wq.render(list(_run().values()))
    heads = [ln for ln in out.splitlines() if ln and not ln.startswith(" ")]
    assert len(heads) == 7
    assert any(ln.startswith("Q-ANS") and "answers" in ln for ln in heads)


def test_render_markdown_table():
    out = wq.render(list(_run().values()), fmt="md")
    assert out.splitlines()[0] == "| id | verdict | detail |"
    assert sum(1 for ln in out.splitlines() if ln.startswith("| Q-")) == 7


def test_cli_runs_on_the_fixture():
    cmd = [sys.executable, str(paths.ROOT / "tools" / "questions.py"), "run", "--investigation", "fixture",
           "--canon", str(CANON), "--vocab", str(AFTER), "--catalogue", str(CATALOGUE), "--questions-dir", str(FIX)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    assert "Q-TYPE  cannot answer: missing type (vessel)" in p.stdout
