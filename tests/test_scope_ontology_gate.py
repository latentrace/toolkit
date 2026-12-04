"""The scoping brief's ontology pass, held in code (SAMPLE-ONTO 2026-11-28; docs/claude-code/SAMPLE-ONTO_2026-11-28.md).

A scoping brief named its hypotheses' link kinds in prose and never mapped them to a verb, so a hypothesis that turned
on an organizer, a kind the vocabulary has no verb for, read like one that turned on an owner. The fixtures are
invented: two made-up vehicles and a made-up holder, with verbs from the live vocabulary copied into a five-row
fixture vocabulary. The red and green cases on a real brief read the tracked file and skip where it is
absent.
"""
import datetime
import importlib.util
import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "scope_ontology"
ENERGY = ROOT / "docs" / "claude-code" / "SAMPLE-SCOPE_2026-11-25.md"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _gate():
    return _load("scope_ontology_gate", ROOT / "tools" / "scope_ontology_gate.py")


def _vocab():
    return _gate().load_vocab(FIX / "vocab.csv")


def _found(name):
    g = _gate()
    return g.findings((FIX / name).read_text(encoding="utf-8"), g.load_vocab(FIX / "vocab.csv"))


def test_the_green_fixture_is_clean():
    assert _found("brief_green.md") == []


def test_a_scoping_brief_with_no_link_kinds_table_is_refused():
    found = _found("brief_no_link_kinds.md")
    assert len(found) == 1
    assert "LINK KINDS" in found[0][1]


def test_each_verb_cell_outside_the_vocabulary_is_refused_on_its_line():
    found = _found("brief_bad_verbs.md")
    text = (FIX / "brief_bad_verbs.md").read_text(encoding="utf-8").splitlines()
    by_line = {n: msg for n, msg in found}
    assert len(found) == 5, found
    for needle, word in (("DIRECTOR_OF", "deprecated"), ("ORGANIZES", "not a label"),
                         ("model gap: |", "model gap"), ("property: |", "property"), ("| | UnknownLink", "empty")):
        n = next(i for i, line in enumerate(text, 1) if needle in line)
        assert n in by_line, (needle, found)
        assert word in by_line[n], (needle, by_line[n])
    assert "HOLDS_POSITION" in by_line[next(i for i, line in enumerate(text, 1) if "DIRECTOR_OF" in line)]


def test_an_atoms_table_with_no_ftm_column_needs_every_atom_mapped_elsewhere():
    found = _found("brief_no_schema_column.md")
    assert len(found) == 1, found
    assert "atom 3" in found[0][1] and "FtM" in found[0][1]


def test_a_brief_whose_only_atoms_table_has_no_ftm_column_is_refused():
    g = _gate()
    text = (FIX / "brief_no_schema_column.md").read_text(encoding="utf-8").split("## 4.")[0]
    found = g.findings(text, _vocab())
    assert len(found) == 1 and "FtM or schema column" in found[0][1]


def test_a_link_kinds_table_missing_columns_is_refused_and_a_fenced_one_is_not_read():
    found = _found("brief_short_columns.md")
    assert len(found) == 1, found
    msg = found[0][1]
    assert "Satisfies or rules out" in msg and "FtM edge" in msg and "Record field" in msg


def test_a_job_brief_with_the_scoping_suffix_is_not_a_scoping_brief():
    g = _gate()
    text = (FIX / "job_brief.md").read_text(encoding="utf-8")
    assert not g.is_scoping_brief(text)
    assert g.is_scoping_brief((FIX / "brief_green.md").read_text(encoding="utf-8"))
    assert not g.binds("docs/claude-code/SAMPLE-ONTO_2026-11-28.md", text)


def test_binding_reads_the_path_the_date_and_an_opt_in_table():
    g = _gate()
    green = (FIX / "brief_green.md").read_text(encoding="utf-8")
    bare = (FIX / "brief_no_link_kinds.md").read_text(encoding="utf-8")
    assert g.FROM == datetime.date(2026, 11, 28)
    assert g.binds("docs/claude-code/EXAMPLE-SCOPE_2026-11-28.md", bare)
    assert g.binds("docs/claude-code/EXAMPLE-SCOPE_2026-12-01.md", bare)
    assert not g.binds("docs/claude-code/EXAMPLE-SCOPE_2026-11-27.md", bare)
    # a brief dated before FROM that adds the table is held to it
    assert g.binds("docs/claude-code/EXAMPLE-SCOPE_2026-11-25.md", green)
    assert not g.binds("docs/claude-code/EXAMPLE-JOB_2026-11-28.md", bare)
    assert not g.binds("docs/outreach/EXAMPLE-SCOPE_2026-11-28.md", bare)


def test_the_command_exits_one_on_a_finding_and_zero_when_clean(capsys):
    g = _gate()
    v = str(FIX / "vocab.csv")
    assert g.main(["--vocab", v, str(FIX / "brief_bad_verbs.md")]) == 1
    out = capsys.readouterr().out
    assert "REFUSED" in out and "brief_bad_verbs.md:" in out
    assert g.main(["--vocab", v, str(FIX / "brief_green.md")]) == 0
    assert "clean" in capsys.readouterr().out


def test_the_command_reads_a_path_passed_whatever_its_date(tmp_path, capsys):
    g = _gate()
    old = tmp_path / "EXAMPLE-SCOPE_2026-01-01.md"
    old.write_text((FIX / "brief_no_link_kinds.md").read_text(encoding="utf-8"), encoding="utf-8")
    assert g.main(["--vocab", str(FIX / "vocab.csv"), str(old)]) == 1


def test_the_live_vocabulary_loads_its_active_labels():
    g = _gate()
    vocab = g.load_vocab()
    assert vocab["OWNS"][0] == "active"
    assert vocab["DIRECTOR_OF"][0] == "deprecated"


@pytest.mark.skipif(not ENERGY.is_file(), reason="the tracked scoping brief is not in this tree")
def test_the_energy_brief_before_section_13_fails_both_table_checks():
    g = _gate()
    text = ENERGY.read_text(encoding="utf-8")
    head = text.split("\n## 13.")[0]
    found = [msg for _n, msg in g.findings(head, g.load_vocab())]
    assert any("LINK KINDS" in m for m in found), found
    assert any("FtM or schema column" in m for m in found), found


@pytest.mark.skipif(not ENERGY.is_file(), reason="the tracked scoping brief is not in this tree")
def test_the_energy_brief_with_section_13_reads_green():
    g = _gate()
    text = ENERGY.read_text(encoding="utf-8")
    assert "\n## 13. Link kinds and schema" in text
    assert g.findings(text, g.load_vocab()) == []
    assert g.binds("docs/claude-code/SAMPLE-SCOPE_2026-11-25.md", text)


def _rc():
    return _load("remote_closeout", ROOT / "tools" / "remote_closeout.py")


def test_the_close_out_step_reads_scoping_briefs_and_passes_over_the_rest():
    rc = _rc()
    green = (FIX / "brief_green.md").read_text(encoding="utf-8")
    bad = (FIX / "brief_bad_verbs.md").read_text(encoding="utf-8")
    job = (FIX / "job_brief.md").read_text(encoding="utf-8")
    vocab = _vocab()
    p_ok, p_bad = "docs/claude-code/EXAMPLE-SCOPE_2026-11-28.md", "docs/claude-code/OTHER-SCOPE_2026-11-28.md"
    bad_lines, line = rc.scope_ontology_step([(p_ok, green), (p_bad, bad)], vocab)
    assert line.startswith("SCOPE ONTOLOGY: RED") and len(bad_lines) == 5
    assert all(b.startswith(p_bad + ":") for b in bad_lines)
    bad_lines, line = rc.scope_ontology_step([(p_ok, green), ("docs/claude-code/SAMPLE-ONTO_2026-11-28.md", job)],
                                             vocab)
    assert bad_lines == [] and line.startswith("SCOPE ONTOLOGY: GREEN  1 scoping brief")
    bad_lines, line = rc.scope_ontology_step([("tools/x.py", "x = 1\n")], vocab)
    assert bad_lines == [] and line.startswith("SCOPE ONTOLOGY: not read")


def test_the_close_out_runs_the_step_after_scope_and_before_the_suite():
    src = inspect.getsource(_rc().closeout)
    assert "scope_ontology_step(" in src
    # before the keyed step, which the public export scrubs away with everything up to the cycle row
    assert src.index("scope_verdict(") < src.index("scope_ontology_step(") < src.index(
        "run_suite(")
    assert "ontology_line" in src.split("render_pr(")[1]


# --------------------------------------------------------------------------- #
# the route check (SAMPLE-ONTO-2 2026-11-29, decision D1)
# --------------------------------------------------------------------------- #
def test_an_ftm_edge_cell_the_projector_does_not_emit_for_the_verb_is_refused_on_its_line():
    """OWNS routes to Ownership and HOLDS_POSITION to an office-holding schema, never the cells written here."""
    found = _found("brief_wrong_route.md")
    text = (FIX / "brief_wrong_route.md").read_text(encoding="utf-8").splitlines()
    by_line = {n: msg for n, msg in found}
    assert len(found) == 2, found
    for verb, cell, want in (("OWNS", "UnknownLink", "Ownership"), ("HOLDS_POSITION", "Ownership", "Directorship")):
        n = next(i for i, line in enumerate(text, 1) if "| %s |" % verb in line)
        assert n in by_line, (verb, found)
        msg = by_line[n]
        assert verb in msg and cell in msg and want in msg and "route" in msg, msg


def test_the_routes_for_a_verb_come_from_the_projector():
    g = _gate()
    assert g.routes_for("OWNS") >= {"Ownership"}
    assert {"Directorship", "Employment", "Occupancy", "Membership"} <= g.routes_for("HOLDS_POSITION")
    assert g.routes_for("ORGANIZER_OF") == {"UnknownLink"}


def test_the_court_party_verbs_route_to_court_case_party():
    """The grid holds a CourtCase endpoint, so a party-to-case verb reads the CourtCaseParty route the projector emits
    for a case target, and UnknownLink (the range guard off a case) is no route for it."""
    g = _gate()
    from wt.ftm_export import model_spec
    for verb in sorted(model_spec.COURT_PARTY_VERBS):
        assert g.routes_for(verb) == {"CourtCaseParty"}, verb


def test_an_ftm_edge_cell_names_its_schema_first():
    g = _gate()
    assert g.ftm_edge_schema("`Representation`") == "Representation"
    assert g.ftm_edge_schema("Directorship (an officer of a company)") == "Directorship"
    assert g.ftm_edge_schema("CryptoWallet:holder") == "CryptoWallet:holder"
    assert g.ftm_edge_schema("none until the verb lands") == ""


@pytest.mark.skipif(not ENERGY.is_file(), reason="the tracked scoping brief is not in this tree")
def test_the_energy_organizer_row_names_the_verb_and_its_route():
    g = _gate()
    text = ENERGY.read_text(encoding="utf-8")
    t = next(t for t in g.tables(text) if g._col(t["header"], "Link kind") is not None)
    ki, vi, fi = (g._col(t["header"], c) for c in ("Link kind", "Verb", "FtM edge"))
    row = next(cells for _n, cells in t["rows"] if cells[ki] == "organizer")
    assert row[vi].strip("`") == "ORGANIZER_OF"
    assert g.ftm_edge_schema(row[fi]) in g.routes_for("ORGANIZER_OF")
