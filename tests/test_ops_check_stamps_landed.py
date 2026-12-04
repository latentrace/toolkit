"""ops_check: a stamp-only branch that landed by squash is proven landed cell by cell (2026-10-05).

The content check proves a squash-merged branch landed through the ids it MINTED; a
branch that only stamped existing rows mints none, and without this proof it would stay in the WARN
after it landed. A stamp is a removed and an
added line of one id; it has landed when every cell the stamp changed holds the stamped value on
HEAD. Cells HEAD changed later that the stamp never touched do not count against it. A row the branch deleted has landed when HEAD
lacks it. Anything that cannot be parsed stays unproven, so the WARN still fires."""
import contextlib
import importlib.util
import io
import pathlib
import shutil
import subprocess

import pytest

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


def _diff(*lines, f="nodes_v2.csv"):
    return "\n".join([f"diff --git a/data/{f} b/data/{f}", f"--- a/data/{f}", f"+++ b/data/{f}",
                      "@@ -1,3 +1,3 @@", *lines])


HEAD = {"nodes_v2.csv": {"P1": ["P1", "Ann", "123", "note v2"], "P2": ["P2", "Bob", "", ""]}}


def test_stamp_whose_changed_cell_matches_head_has_landed():
    d = _diff("-P1,Ann,,note v1", "+P1,Ann,123,note v1")
    assert oc.stamps_landed(d, HEAD) is True


def test_stamp_whose_changed_cell_differs_on_head_is_unproven():
    d = _diff("-P2,Bob,,", "+P2,Bob,999,")
    assert oc.stamps_landed(d, HEAD) is False


def test_head_changing_a_cell_the_stamp_never_touched_does_not_count():
    # the stamp set column 2; HEAD later rewrote column 3 (the notes): still landed
    d = _diff("-P1,Ann,,note v1", "+P1,Ann,123,note v1")
    assert HEAD["nodes_v2.csv"]["P1"][3] != "note v1"
    assert oc.stamps_landed(d, HEAD) is True


def test_stamped_row_missing_from_head_is_unproven():
    d = _diff("-P9,Zed,,", "+P9,Zed,1,")
    assert oc.stamps_landed(d, HEAD) is False


def test_deleted_row_absent_from_head_has_landed_and_present_is_unproven():
    assert oc.stamps_landed(_diff("-P7,Gone,,"), HEAD) is True
    assert oc.stamps_landed(_diff("-P2,Bob,,"), HEAD) is False


def test_nothing_to_prove_returns_none():
    assert oc.stamps_landed(_diff("+P8,New,,"), HEAD) is None
    assert oc.stamps_landed("", HEAD) is None


def test_a_column_count_change_is_unproven():
    d = _diff("-P1,Ann,,note v1", "+P1,Ann,123,note v1,extra")
    assert oc.stamps_landed(d, HEAD) is False


def test_quoted_commas_parse_as_one_cell():
    head = {"nodes_v2.csv": {"O1": ["O1", "Acme, Inc.", "X"]}}
    d = _diff('-O1,"Acme, Inc.",', '+O1,"Acme, Inc.",X')
    assert oc.stamps_landed(d, head) is True


def test_rows_are_checked_against_their_own_file():
    head = {"nodes_v2.csv": {"E1": ["E1", "a"]}, "edges_v2.csv": {"E1": ["E1", "b"]}}
    d = _diff("-E1,", "+E1,b", f="edges_v2.csv")
    assert oc.stamps_landed(d, head) is True
    d = _diff("-E1,", "+E1,a", f="edges_v2.csv")
    assert oc.stamps_landed(d, head) is False


def test_partition_stamp_only_branch_proven_landed():
    rec = {"claude/id-fill": (4, {"P1"}, {"P1"}, False, False, True)}
    landed, stranded = oc.partition_landed_branches(rec, {"P1"})
    assert landed == [("claude/id-fill", 4, 0)] and stranded == []


def test_partition_stamp_only_branch_unproven_stays_stranded():
    for proof in (False, None):
        rec = {"claude/stamps": (1, {"P1"}, {"P1"}, False, False, proof)}
        landed, stranded = oc.partition_landed_branches(rec, {"P1"})
        assert landed == [] and stranded == [("claude/stamps", 1)]


def test_partition_mint_rule_is_unchanged_by_the_stamp_proof():
    rec = {"claude/mint": (2, {"P1", "P9"}, {"P1"}, False, False, False)}
    landed, stranded = oc.partition_landed_branches(rec, {"P1", "P9"})
    assert landed == [("claude/mint", 2, 1)] and stranded == []


# --- end to end: a stamp squash-merged onto main, then main edits another cell of the row -------

def _git(cwd, *args):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
                          + list(args), cwd=str(cwd), capture_output=True, text=True)


def _canon(root, nodes):
    d = root / "data"
    d.mkdir(exist_ok=True)
    for f in oc.CANONICAL:
        (d / f).write_text(nodes if f == "nodes_v2.csv" else "id,val\n", encoding="utf-8", newline="")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_squash_merged_stamp_branch_is_landed_end_to_end(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    if _git(root, "init", "-q", "-b", "main").returncode != 0:
        pytest.skip("git init unsupported here")
    monkeypatch.setattr(oc, "ROOT", root)
    monkeypatch.setattr(oc, "warnings", [])
    _canon(root, "id,name,idNumber,notes\nP1,Ann,,v1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "checkout", "-q", "-b", "claude/stamp")
    _canon(root, "id,name,idNumber,notes\nP1,Ann,123,v1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "stamp P1")
    _git(root, "checkout", "-q", "main")
    _canon(root, "id,name,idNumber,notes\nP1,Ann,123,v1\n")       # the squash merge
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "squash: stamp P1 (#1)")
    _canon(root, "id,name,idNumber,notes\nP1,Ann,123,v2 corrected\n")  # a later note fix on main
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "note fix")

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        oc.check_stranded_canon()
    assert oc.warnings == []
    assert "claude/stamp" in buf.getvalue() and "landed by content" in buf.getvalue()

    # the same branch with a stamp main never received stays stranded
    _git(root, "checkout", "-q", "claude/stamp")
    _canon(root, "id,name,idNumber,notes\nP1,Ann,456,v1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "restamp P1")
    _git(root, "checkout", "-q", "main")
    with contextlib.redirect_stdout(io.StringIO()):
        oc.check_stranded_canon()
    assert len(oc.warnings) == 1 and "claude/stamp" in oc.warnings[0]
