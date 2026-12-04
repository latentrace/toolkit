"""Tests for ops_check.stranded_canon_report -- the pure flag/exclude/format core of the
branch-stranded-canon orient guard (canon
committed on a feature branch the working tree is not on is invisible to HEAD, and a
re-apply on the stale base forks canon). The git plumbing in check_stranded_canon() is the
thin IO shell; this locks the pure decision. Root script -> load by path (repo idiom)."""
import importlib.util
import pathlib

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


def test_nothing_stranded_returns_no_message():
    assert oc.stranded_canon_report("main", []) == ([], None)
    assert oc.stranded_canon_report("main", [("origin/main", 0), ("feat", 0)]) == ([], None)


def test_one_stranded_branch_flags_and_messages():
    flagged, msg = oc.stranded_canon_report("main", [("cloud/x", 3)])
    assert flagged == [("cloud/x", 3)]
    assert msg is not None
    assert "cloud/x" in msg and "data/*.csv" in msg and "NOT merged" in msg


def test_current_branch_never_self_flags():
    # a branch equal to the current ref is excluded even if the count is >0 (defensive)
    flagged, msg = oc.stranded_canon_report("main", [("main", 5), ("feat", 2)])
    assert flagged == [("feat", 2)]
    assert "feat" in msg and "main (" not in msg


def test_sorted_desc_by_count_then_name():
    flagged, _ = oc.stranded_canon_report("main", [("b", 2), ("a", 2), ("c", 9)])
    assert flagged == [("c", 9), ("a", 2), ("b", 2)]


def test_singular_vs_plural_commit_wording():
    _, one = oc.stranded_canon_report("main", [("x", 1)])
    _, many = oc.stranded_canon_report("main", [("x", 2)])
    assert "+1 canon commit)" in one    # singular
    assert "+2 canon commits)" in many  # plural


def test_more_than_six_branches_truncates_with_more():
    counts = [("b%02d" % i, i + 1) for i in range(8)]  # 8 stranded branches
    flagged, msg = oc.stranded_canon_report("main", counts)
    assert len(flagged) == 8
    assert "... +2 more" in msg     # shows 6, notes the remaining 2
    assert "8 branch(es)" in msg


def test_zero_count_branches_excluded_even_when_some_positive():
    flagged, _ = oc.stranded_canon_report("main", [("a", 0), ("b", 4), ("c", 0)])
    assert flagged == [("b", 4)]


# --- select_branch_refs: the enumeration/skip/de-dupe core (origin/HEAD is a symref of a
# branch and is not counted a second time) ---

def test_select_skips_origin_head_symref():
    # for-each-ref renders refs/remotes/origin/HEAD with SHORT name "origin"; filtering on the
    # FULL refname's /HEAD suffix is what catches it (a short-name endswith('/HEAD') misses).
    lines = ["aaa refs/remotes/origin/HEAD", "bbb refs/remotes/origin/main"]
    assert oc.select_branch_refs(lines, "zzz") == [("origin/main", "bbb")]


def test_select_excludes_head_sha_and_dedupes_same_tip():
    lines = [
        "HSHA refs/heads/main",                # == head_sha -> excluded (current branch)
        "FSHA refs/heads/claude/x",            # stranded
        "FSHA refs/remotes/origin/claude/x",   # same tip as the local twin -> de-duped
        "GSHA refs/remotes/origin/claude/y",   # distinct tip -> kept
    ]
    assert oc.select_branch_refs(lines, "HSHA") == [("claude/x", "FSHA"),
                                                    ("origin/claude/y", "GSHA")]


def test_select_short_name_derivation():
    lines = ["s1 refs/heads/main", "s2 refs/remotes/origin/feat"]
    assert oc.select_branch_refs(lines, "head") == [("main", "s1"), ("origin/feat", "s2")]


def test_select_ignores_blank_and_malformed_lines():
    lines = ["", "   ", "noSpaceLine", "s1 refs/heads/x"]
    assert oc.select_branch_refs(lines, "head") == [("x", "s1")]
