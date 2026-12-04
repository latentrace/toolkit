"""tools/corpus_map/folds: the fold ledger and its ordinary-word guard.

Brief the job's brief, section 6.3. The run fixture's labels carry the article's own
case: "Function Tonics" beside the ordinary noun "function" and an earlier name, "functional tonics labs".
guard_symbols.csv pins, by hand, what the guard does to each hard symbol (non-ASCII written <U+XXXX>, as the
the canary of an earlier job does), so a change of Python or of its Unicode tables shows here first. nodes.csv holds three
fictional rows in canon's columns. no live data: frozen fixtures, no canon read or written."""
import csv
import json
import re
import shutil
import unicodedata
from pathlib import Path

import pytest

from tools.corpus_map import __main__ as cli
from tools.corpus_map import folds as fd
from tools.corpus_map import labels as lb
from tools.corpus_map import units as un

FIX = Path(__file__).parent / "fixtures" / "mention_trace"
FOLDS = FIX / "folds.csv"
NODES = FIX / "nodes.csv"
_ESC = re.compile(r"<U\+([0-9A-F]{4,6})>")


def _unesc(cell):
    return _ESC.sub(lambda m: chr(int(m.group(1), 16)), cell)


@pytest.fixture
def run(tmp_path):
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-folds"
    shutil.copytree(FIX / "run", run_dir)
    lb.prompt(run_dir, units_path, "fixture-model")
    code, lines, _ = lb.check(run_dir)
    assert code == lb.EXIT_OK, lines
    return run_dir


def _folds(tmp_path, rows):
    path = tmp_path / "folds_variant.csv"
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fd.COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fd.COLUMNS})
    return path


def _row(raw, canonical, contexts="", action="fold"):
    return {"raw": raw, "canonical": canonical, "kind": "service", "action": action, "decided_by": "fixture desk",
            "decided_at": "2026-11-03", "reason": "test", "contexts_read": contexts}


# ---------------------------------------------------------------- the hard-symbol canary

def _symbol_rows():
    with open(FIX / "guard_symbols.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


@pytest.mark.parametrize("row", _symbol_rows(), ids=lambda r: r["case"])
def test_the_guard_does_what_the_hand_written_file_says_to_each_hard_symbol(row):
    got = fd.word_case(_unesc(row["raw"]), [_unesc(row["text"])])
    assert got == (row["status"], int(row["lower_mid"]), int(row["capital_mid"])), row["note"]


def test_the_canary_still_carries_every_hard_symbol():
    text = _unesc((FIX / "guard_symbols.csv").read_text(encoding="utf-8"))
    for cp in (0x130, 0x131, 0x301, 0x200D, 0x410, 0x6DF1):
        assert chr(cp) in text, "lost U+%04X" % cp
    assert unicodedata.normalize("NFC", text) != text


def test_python_still_lowers_the_dotted_capital_to_two_code_points():
    # the reason the guard never lowers a whole name; if this changes, re-read guard_symbols.csv
    assert len("İ".lower()) == 2 and "ı".upper() == "I"


# ---------------------------------------------------------------- the article's case

def test_folding_function_into_function_health_without_contexts_is_refused(run, tmp_path):
    path = _folds(tmp_path, [_row("Function Tonics", "Function Tonics"), _row("function", "Function Tonics")])
    refusals, md = fd.write_ledger(run, path, NODES)
    assert md is None and len(refusals) == 1
    assert "'function' is an ordinary word here (3 lowercase, 3 capitalized inside a sentence)" in refusals[0]
    assert not (run / "ledger.csv").exists()


def test_with_contexts_read_the_fold_is_accepted_and_recorded(run, tmp_path):
    path = _folds(tmp_path, [_row("Function Tonics", "Function Tonics"),
                             _row("function", "Function Tonics", contexts="2 read, 2 the brand")])
    refusals, md = fd.write_ledger(run, path, NODES)
    assert refusals == [] and "function (2)" in md
    receipt = json.loads((run / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["folds_sha256"] == lb.sha256_file(path)


def test_a_case_only_fold_needs_no_contexts(run, tmp_path):
    path = _folds(tmp_path, [_row("magnesium", "Magnesium")])
    refusals, _ = fd.write_ledger(run, path, NODES)
    assert refusals == []


def test_the_fixture_folds_build_the_ledger_with_absorbs_shares_and_namesakes(run):
    refusals, md = fd.write_ledger(run, FOLDS, NODES)
    assert refusals == []
    rows = {r["canonical"]: r for r in csv.DictReader(open(run / "ledger.csv", encoding="utf-8"))}
    fh = rows["Function Tonics"]
    assert (fh["mentions"], fh["units"], fh["records"], fh["share"]) == ("4", "4", "2", "44.4")
    assert fh["absorbs"] == "Function Tonics (3); functional tonics labs (1)" and fh["namesake"] == "O99101"
    mg = rows["Magnesium"]
    assert (mg["mentions"], mg["units"], mg["absorbs"], mg["namesake"]) == ("3", "3", "magnesium (2); Magnesium (1)",
                                                                            "O99102")
    assert rows["function"]["excluded"] == "yes" and rows["function"]["mentions"] == "2"
    assert "lead only, not linked: O99101" in md and "Excluded raw names (counted nowhere): function (2)" in md
    assert "share of 9 units of 60 seconds (1 empty window left out" in md and un.MULTI_LABEL in md  # m0007: both


def test_an_unfolded_variant_is_counted_apart(run, tmp_path):
    path = _folds(tmp_path, [_row("Magnesium", "Magnesium")])
    fd.write_ledger(run, path, NODES)
    names = [r["canonical"] for r in csv.DictReader(open(run / "ledger.csv", encoding="utf-8"))]
    assert "magnesium" in names and "Magnesium" in names


def test_the_cutoff_line_appears_when_names_exceed_the_view(run):
    _, md = fd.write_ledger(run, FOLDS, NODES, top=1)
    assert "Showing the top 1 of 2 canonical names by mention count. Names below the cutoff were not reviewed" in md
    assert md.count("\n| Function Tonics |") == 1 and "\n| Magnesium |" not in md
    _, md_all = fd.write_ledger(run, FOLDS, NODES)
    assert "Showing the top" not in md_all


# ---------------------------------------------------------------- suggestions fold nothing

@pytest.mark.parametrize("a,b,why", [("Café", "Café", "Unicode form"), ("magnesium", "Magnesium", "case"),
                                     ("omega-3s", "omega-3", "plural"),
                                     ("Tonics Function", "Function Tonics", "word order")])
def test_a_pair_is_suggested_with_its_reason(a, b, why):
    assert fd.why_pair(a, b) == why


def test_nfc_and_nfd_are_suggested_and_never_merged():
    canon = fd.canonical_map([])
    assert canon("Café") != canon("Café")
    assert fd.suggest(["Café", "Café"]) == [("Café", "Café", "Unicode form")]


def test_suggest_leaves_out_a_pair_already_folded(run):
    raws = [i["raw"] for i in fd.instances(run)]
    assert ("Magnesium", "magnesium", "case") in fd.suggest(raws)
    assert ("Magnesium", "magnesium", "case") not in fd.suggest(raws, fd.read_folds(FOLDS))


# ---------------------------------------------------------------- contexts and the negatives by canonical name

def test_the_contexts_draw_is_seeded_and_marks_each_span(run):
    path = fd.draw_contexts(run, "function", k=6)
    first = path.read_bytes()
    assert fd.draw_contexts(run, "function", k=6).read_bytes() == first
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    assert [r["unit_id"] for r in rows] == ["ep1.m0003", "ep1.m0004"]
    # the marked span is the label's quote, the evidence for the instance
    assert [re.search(r"\[\[(.*?)\]\]", r["context"]).group(1) for r in rows] == [
        "That function matters for recovery", "the liver does its function"]
    assert all(r["verdict"] == "" for r in rows)


def test_negatives_by_canonical_name_leave_out_every_absorbed_raw(run):
    canon = fd.canonical_map(fd.read_folds(FOLDS))
    sheet = lb.draw_negatives(run, "Function Tonics", k=8, canonical_of=canon)
    ids = {r["unit_id"] for r in csv.DictReader(open(sheet, encoding="utf-8"))}
    assert ids == {"ep1.m0000", "ep1.m0001", "ep1.m0004", "ep1.m0005", "ep1.m0008"}


# ---------------------------------------------------------------- folds.csv itself

@pytest.mark.parametrize("bad,match", [({"action": "merge"}, "fold or exclude"), ({"decided_by": ""}, "decided_by"),
                                       ({"canonical": ""}, "canonical name")])
def test_a_bad_fold_row_is_refused(tmp_path, bad, match):
    row = dict(_row("function", "Function Tonics"), **bad)
    with pytest.raises(ValueError, match=match):
        fd.read_folds(_folds(tmp_path, [row]))


def test_a_raw_name_with_two_rows_is_refused(tmp_path):
    with pytest.raises(ValueError, match="already has a row"):
        fd.read_folds(_folds(tmp_path, [_row("function", "Function Tonics"), _row("function", "Function")]))


# ---------------------------------------------------------------- the command line

def test_the_command_line_builds_refuses_and_suggests(run, tmp_path, capsys):
    assert cli.main(["folds", "ledger", "--run", str(run), "--folds", str(FOLDS), "--nodes", str(NODES)]) == 0
    assert "# Fold ledger, run fx-folds" in capsys.readouterr().out
    bad = _folds(tmp_path, [_row("function", "Function Tonics")])
    assert cli.main(["folds", "ledger", "--run", str(run), "--folds", str(bad), "--nodes", str(NODES)]) == 1
    assert "REFUSED: 1 fold(s); nothing written" in capsys.readouterr().out
    assert cli.main(["folds", "suggest", "--run", str(run)]) == 0
    assert "'Magnesium' ~ 'magnesium'  (case)" in capsys.readouterr().out
    assert cli.main(["labels", "negatives", "--run", str(run), "--label", "Function Tonics", "--folds", str(FOLDS)]) == 0
