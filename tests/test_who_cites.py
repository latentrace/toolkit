"""What rests on one source id (tools/who_cites.py).

Frozen fixture only: tests/fixtures/who_cites/ holds a two-row edge file per edge type, a
nodes file with one redirect, a claims file, a quotes file and a small package, each citing the
planted id S99001 once, and one package that is not UTF-8. The test discredits S99001 and asserts
that every planted dependent and the one "Not read" line come back. The quotes file's hashes are
placeholders: the query joins a quote to its id through the package's chips and never re-checks a
binding (wt.checkers.quotes does that).
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools import who_cites as wc

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "who_cites"
TOOL = ROOT / "tools" / "who_cites.py"
PLANTED = "S99001"


def _paths(**over):
    kw = dict(edges=FIX / "edges_v2.csv", edges_leaf=FIX / "edges_v2_leaf.csv",
              nodes=FIX / "nodes_v2.csv", documents=FIX / "documents_v2.csv",
              claims_dirs=[FIX / "claims"], package_roots=[FIX / "packages"])
    kw.update(over)
    return kw


def _tree_hash():
    h = hashlib.sha256()
    for p in sorted(FIX.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(FIX).as_posix().encode("utf-8"))
            h.update(p.read_bytes())
    return h.hexdigest()


# ---------------------------------------------------------------- encodings

# Every form the 2026-10-28 count found in canon's source_ids (both edge files): a bare id
# (5,753 core rows, 32,690 leaf), a semicolon list of two to six ids with the id first, between
# or last, and a list that mixes S-ids with node ids (O97366;S90584) or KEY:value pointers
# (CL:90000017). No row carries commas, brackets, quotes or whitespace; every S-id has three
# digits, so a longer or shorter id is a different id.
@pytest.mark.parametrize("value", [
    "S99001",
    "S99001;S90035",
    "S90002;S99001",
    "S90279;S99001;S90428",
    "S90520;S90521;S90522;S90523;S90524;S99001",
    "O97366;S99001",
    "S90583;O97366;S99001",
    "CL:90000017;S99001",
])
def test_every_canon_encoding_of_the_id_matches(value):
    assert wc.cites(value, PLANTED)


@pytest.mark.parametrize("value", ["", "S9" "90010", "S90900", "S1" "99001", "S90100;S9" "90010", "CL:90000017"])
def test_a_longer_shorter_or_absent_id_does_not_match(value):
    assert not wc.cites(value, PLANTED)


@pytest.mark.parametrize("chip, parser_reads", [
    ("[Secondary, S99001]", True),
    ("[Primary, S99001 and S99002]", False),
    ("[Primary, the minutes (S99001) and the registration extract (S99002)]", False),
])
def test_every_chip_form_in_the_packages_is_found(chip, parser_reads):
    """The three forms delivered packages use for a canon id. wt.dossier.ledger_claims.parse_chips
    reads the first only; the query finds all three and says which the parser misses."""
    hits = wc.chip_hits("A sentence. " + chip + "\n", PLANTED)
    assert [(h["line"], h["parser_reads"]) for h in hits] == [(1, parser_reads)]


def test_a_chip_naming_a_longer_id_is_not_a_hit():
    assert wc.chip_hits("A sentence. [Primary, S90010]\n", PLANTED) == []


def test_a_quote_on_a_table_row_joins_through_that_rows_chip():
    """Half the quote rows in the delivered bindings sit on table lines, which the sentence
    reader skips; the chip on the quote's own line ties it to its id."""
    text = ("# Annex\n\n| Claim | Source |\n|---|---|\n"
            "| The register says \"a table passage\". | [Primary, S99001] |\n")
    rows = [{"quote": "a table passage", "line": 5}, {"quote": "elsewhere", "line": 1}]
    assert [r for r, _via in wc.quote_hits(text, rows, PLANTED)] == [0]


# ---------------------------------------------------------------- the discredit test

def test_discrediting_the_planted_source_finds_every_dependent():
    before = _tree_hash()
    rep = wc.report(PLANTED, **_paths())
    assert _tree_hash() == before                       # read-only

    assert rep["document"]["name"] == "Planted filing later found to be the wrong year"
    edges = [(e["file"], e["edge_id"]) for e in rep["edges"]]
    assert edges == [("core", "E1"), ("leaf", "E10")]  # E2 cites it in notes only; E11 is S90010
    assert rep["edges"][0]["redirect"] == []
    assert rep["edges"][1]["redirect"] == ["source O3"]

    assert [c["claim_id"] for c in rep["claims"]] == ["PK-CLM0001"]
    assert rep["claims"][0]["package"] == "pkg"

    assert [(Path(q["file"]).name, q["row"], q["pages"]) for q in rep["quotes"]] == [
        ("pkg.quotes.json", 1, "4")]

    assert [(Path(c["file"]).name, c["line"]) for c in rep["chips"]] == [("pkg.md", 3)]

    assert [Path(n["file"]).name for n in rep["not_read"]] == ["broken.md"]
    assert "UTF-8" in rep["not_read"][0]["why"]


def test_an_unrelated_id_finds_only_its_own_dependents():
    rep = wc.report("S90100", **_paths())
    assert [e["edge_id"] for e in rep["edges"]] == ["E1", "E2"]
    assert [c["claim_id"] for c in rep["claims"]] == ["PK-CLM0002"]
    assert [q["row"] for q in rep["quotes"]] == [2]
    assert [c["line"] for c in rep["chips"]] == [5]


def test_a_missing_claims_folder_is_listed_as_not_read():
    """A zero with no ledger behind it says so, rather than reading as nothing."""
    rep = wc.report(PLANTED, **_paths(claims_dirs=[FIX / "no_such_folder"]))
    assert rep["claims"] == []
    assert any("no_such_folder" in n["file"] and "no claim ledger" in n["why"] for n in rep["not_read"])


def test_cli_prints_each_section_with_its_count_in_ascii():
    out = subprocess.run(
        [sys.executable, str(TOOL), PLANTED,
         "--edges", str(FIX / "edges_v2.csv"), "--edges-leaf", str(FIX / "edges_v2_leaf.csv"),
         "--nodes", str(FIX / "nodes_v2.csv"), "--documents", str(FIX / "documents_v2.csv"),
         "--claims-dir", str(FIX / "claims"), "--packages", str(FIX / "packages")],
        capture_output=True, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    text = out.stdout.decode("ascii")                   # raises on any non-ASCII byte
    for line in ("Edges: 2", "Ledger claims: 1", "Quote bindings: 1", "Package chips: 1", "Not read: 1"):
        assert line in text
    assert "source_ids only" in text
    assert "[redirect: source O3]" in text


def test_cli_json_matches_the_report():
    out = subprocess.run(
        [sys.executable, str(TOOL), PLANTED, "--json",
         "--edges", str(FIX / "edges_v2.csv"), "--edges-leaf", str(FIX / "edges_v2_leaf.csv"),
         "--nodes", str(FIX / "nodes_v2.csv"), "--documents", str(FIX / "documents_v2.csv"),
         "--claims-dir", str(FIX / "claims"), "--packages", str(FIX / "packages")],
        capture_output=True, cwd=str(ROOT))
    assert out.returncode == 0
    data = json.loads(out.stdout.decode("utf-8"))
    assert {k: len(data[k]) for k in ("edges", "claims", "quotes", "chips", "not_read")} == {
        "edges": 2, "claims": 1, "quotes": 1, "chips": 1, "not_read": 1}


def test_cli_refuses_an_id_that_is_not_a_document_id():
    out = subprocess.run([sys.executable, str(TOOL), "O90001"], capture_output=True, cwd=str(ROOT))
    assert out.returncode == 2
