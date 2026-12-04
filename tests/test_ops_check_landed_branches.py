"""ops_check content check for the branch-stranded-canon guard (2026-09-10).

Seven squash-merged remote-lane branches tripped the WARN at every orient although every id
their canon commits minted was already in HEAD (main lands remote PRs by squash, so the
ancestry test `HEAD..branch -- data/` never clears). The pure partition below lets the check
name only the real strands and list the landed branches as deletable. Root script -> load by
path (repo idiom)."""
import importlib.util
import pathlib

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)

DIFF = "\n".join([
    "diff --git a/data/nodes_v2.csv b/data/nodes_v2.csv",
    "--- a/data/nodes_v2.csv",
    "+++ b/data/nodes_v2.csv",
    "@@ -6880,3 +6880,5 @@",
    " O97403,Merrowgate Operations, S.A. de C.V.,Organization",
    "+O97404,Northmarch Telecom AG,Organization,telecom",
    "+O97405,\"Northmarch Telecom, Inc.\",Organization,telecom",
    "-O90301,Harbor Mobile,Organization,telecom,,old note",
    "+O90301,Harbor Mobile,Organization,telecom,,old note [STAMP]",
    "+E90084,O97405,O97404,REGISTERED_FARA_FOR",
    "+S90638,\"Northmarch Telecom, Inc.: FARA Supplemental Statement\",Document",
    "+id,name,schema",
    "+,blank id row",
])


def test_added_ids_in_diff_reads_plus_lines_with_an_id_first_field():
    assert oc.added_ids_in_diff(DIFF) == {"O97404", "O97405", "O90301", "E90084", "S90638"}
    assert oc.added_ids_in_diff("") == set()
    assert oc.added_ids_in_diff(None) == set()


def test_partition_landed_when_every_minted_id_is_in_head():
    head = {"O97404", "O97405", "E90084", "S90638", "O90301", "O1"}
    branch_added = {"origin/claude/x": (2, {"O97404", "O97405", "E90084", "S90638"})}
    landed, stranded = oc.partition_landed_branches(branch_added, head)
    assert landed == [("origin/claude/x", 2, 4)]
    assert stranded == []


def test_partition_stranded_when_any_minted_id_is_missing_from_head():
    head = {"O97404"}
    branch_added = {"origin/claude/y": (3, {"O97404", "O99999"})}
    landed, stranded = oc.partition_landed_branches(branch_added, head)
    assert landed == []
    assert stranded == [("origin/claude/y", 3)]


def test_stamp_only_branch_with_a_real_diff_cannot_be_proven_and_stays_stranded():
    # a stamped row shows as one removed + one added line of the same id: removed non-empty,
    # added present in HEAD (the id exists) -- but the stamp's TEXT may not be in HEAD
    rec = {"feat/stamps": (1, {"O1"}, {"O1"}, False)}
    landed, stranded = oc.partition_landed_branches(rec, {"O1"})
    assert landed == [] and stranded == [("feat/stamps", 1)]
    # a mint beside a stamp: the new id decides, the stamped id is not counted as a mint
    rec = {"feat/mint+stamp": (2, {"O1", "O9"}, {"O1"}, False)}
    landed, stranded = oc.partition_landed_branches(rec, {"O1", "O9"})
    assert landed == [("feat/mint+stamp", 2, 1)] and stranded == []
    # a diff whose rows carry no recognisable id (a fixture, a foreign layout) is NOT proven:
    # the short two-field form with no ids stays stranded, as does the full form with a
    # non-empty diff and no ids
    landed, stranded = oc.partition_landed_branches({"feat/noids": (1, set())}, {"O1"})
    assert landed == [] and stranded == [("feat/noids", 1)]
    landed, stranded = oc.partition_landed_branches({"feat/x": (1, set(), set(), False, False)}, {"O1"})
    assert landed == [] and stranded == [("feat/x", 1)]


def test_an_empty_merge_base_to_tip_canon_diff_is_landed():
    # a change and its revert on the branch, or a merge-back that left canon as main had it
    rec = {"origin/lane/netzero": (2, set(), set(), False, True)}
    landed, stranded = oc.partition_landed_branches(rec, {"O1"})
    assert landed == [("origin/lane/netzero", 2, 0)] and stranded == []


def test_identical_canon_to_head_is_landed_even_with_removed_rows_in_its_history():
    rec = {"origin/lane/merged-back": (1, set(), {"O5"}, True)}
    landed, stranded = oc.partition_landed_branches(rec, {"O1"})
    assert landed == [("origin/lane/merged-back", 1, 0)] and stranded == []


def test_removed_only_diff_with_no_identity_to_head_is_stranded():
    rec = {"feat/deletes": (2, set(), {"O5"}, False)}
    landed, stranded = oc.partition_landed_branches(rec, {"O1"})
    assert landed == [] and stranded == [("feat/deletes", 2)]


def test_removed_ids_in_diff():
    assert oc.removed_ids_in_diff(DIFF) == {"O90301"}
    assert oc.removed_ids_in_diff("") == set()


def test_partition_output_feeds_the_existing_report_unchanged():
    branch_added = {"b": (2, {"O1"}), "a": (1, set()), "c": (4, {"O2"})}
    landed, stranded = oc.partition_landed_branches(branch_added, {"O1", "O2"})
    assert landed == [("b", 2, 1), ("c", 4, 1)]
    flagged, msg = oc.stranded_canon_report("main", stranded)
    assert flagged == [("a", 1)] and "a (+1 canon commit)" in msg
