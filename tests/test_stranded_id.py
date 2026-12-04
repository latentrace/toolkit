"""Tests for wt.security.stranded_id -- the point-of-harm branch-collision check:
before a gated write, refuse if a NEW id is already committed as a canon row-id on an off-HEAD
branch (which the local collision check does not read). Pure logic + the git
scan with an INJECTED runner (no real git) + the safe_apply integration with an injected scan."""
from wt.security import safe_apply, stranded_id


# --- pure: proposed new ids (by header name, not position) ---

def test_proposed_new_ids_by_header_name():
    cur = [["id", "schema", "name"], ["O1", "Organization", "A"], ["O2", "Organization", "B"]]
    merged = cur + [["O3", "Organization", "C"], ["O4", "Organization", "D"]]
    assert stranded_id.proposed_new_ids(cur, merged, "id") == {"O3", "O4"}


def test_proposed_new_ids_uses_the_id_column_even_when_not_col0():
    cur = [["source", "edge_id", "target"], ["O1", "E1", "O2"]]
    merged = cur + [["O1", "E2", "O3"]]
    assert stranded_id.proposed_new_ids(cur, merged, "edge_id") == {"E2"}


def test_ids_from_rows_empty_when_column_absent():
    rows = [["a", "b"], ["1", "2"]]
    assert stranded_id._ids_from_rows(rows, "id") == set()


def test_ids_from_text_parses_a_git_show_blob():
    text = "id,schema\r\nO1,Organization\r\nO2,Organization\r\n"
    assert stranded_id._ids_from_text(text, "id") == {"O1", "O2"}


# --- pure: off-HEAD ref selection (symref skip / head exclude / tip de-dupe) ---

def test_select_offhead_skips_symref_excludes_head_dedupes_tip():
    lines = [
        "HSHA refs/heads/main",                 # == head_sha -> excluded
        "FSHA refs/heads/feat",                 # off-head
        "FSHA refs/remotes/origin/feat",        # same tip -> de-duped
        "aaa refs/remotes/origin/HEAD",         # symref -> skipped
    ]
    assert stranded_id.select_offhead_refs(lines, "HSHA") == [("feat", "FSHA")]


# --- git scan with an injected runner (no real git) ---

def _fake_git(head, refs, revlist, shows):
    def run(*args):
        if args[0] == "rev-parse":
            return head
        if args[0] == "for-each-ref":
            return refs
        if args[0] == "rev-list":                       # ...,"HEAD..<sha>","--","data/<file>"
            sha = args[2].split("..", 1)[1]
            f = args[4].split("/", 1)[1]
            return revlist.get((sha, f), "0")
        if args[0] == "show":                           # "<sha>:data/<file>"
            sha, rest = args[1].split(":", 1)
            f = rest.split("/", 1)[1]
            return shows.get((sha, f))
        return None
    return run


def test_find_collisions_detects_a_stranded_id():
    git = _fake_git(
        head="HSHA",
        refs="HSHA refs/heads/main\nFSHA refs/heads/feat\n",
        revlist={("FSHA", "nodes_v2.csv"): "3"},                 # feat diverges on this file
        shows={("FSHA", "nodes_v2.csv"): "id,schema\nO3,Organization\nO9,Organization\n"})
    got = stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"O3", "O7"}}, ".", git=git)
    assert got == {"feat": {"nodes_v2.csv": ["O3"]}}            # O3 collides; O7 does not


def test_find_collisions_empty_when_no_overlap():
    git = _fake_git("HSHA", "HSHA refs/heads/main\nFSHA refs/heads/feat\n",
                    {("FSHA", "nodes_v2.csv"): "1"},
                    {("FSHA", "nodes_v2.csv"): "id\nO99\n"})
    assert stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"O3"}}, ".", git=git) == {}


def test_find_collisions_prefilter_skips_a_branch_that_does_not_touch_the_file():
    # feat exists but has 0 canon commits for this file -> git show is never consulted (no blob) ->
    # even a would-be overlap is not scanned. Proves the cheap rev-list pre-filter gates the show.
    git = _fake_git("HSHA", "HSHA refs/heads/main\nFSHA refs/heads/feat\n",
                    {},                                          # rev-list count defaults to "0"
                    {("FSHA", "nodes_v2.csv"): "id\nO3\n"})       # would collide IF scanned
    assert stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"O3"}}, ".", git=git) == {}


def test_find_collisions_git_unavailable_is_a_noop_not_a_false_stop():
    dead = lambda *a: None                                       # git absent -> every call None
    assert stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"O3"}}, ".", git=dead) == {}


def test_find_collisions_empty_input_short_circuits():
    called = []
    git = lambda *a: called.append(a) or "x"
    assert stranded_id.find_branch_id_collisions({"nodes_v2.csv": set()}, ".", git=git) == {}
    assert called == []                                          # no git calls for an empty id set


def test_format_collisions_is_actionable():
    msg = stranded_id.format_collisions({"feat": {"nodes_v2.csv": ["O3", "O4"]}})
    assert "point-of-harm STOP" in msg and "feat" in msg and "O3" in msg and "FORKS canon" in msg


# --- safe_apply integration: the scan is fail-closed and injectable ---

def _frames():
    # all five files -- stage_and_gate reads every canonical file to gate the staged result
    return {
        "nodes_v2.csv": [["id", "schema", "name", "status", "notes"],
                         ["O1", "Organization", "A", "", ""],
                         ["O2", "Organization", "B", "", ""]],
        "edges_v2.csv": [["edge_id", "source", "target", "relationship_canonical", "source_ids", "notes"],
                         ["E1", "O1", "O2", "OWNS", "S1", ""]],
        "edges_v2_leaf.csv": [["edge_id", "source", "target", "relationship_canonical", "source_ids", "notes"],
                              ["E2", "O1", "O2", "HOLDS_ASSET", "", ""]],
        "deals_v2.csv": [["id", "notes"], ["D1", ""]],
        "documents_v2.csv": [["id", "notes"], ["S1", ""]],
    }


def _write_canon(d, frames):
    d.mkdir(parents=True, exist_ok=True)
    for name, rows in frames.items():
        safe_apply.write_rows(d / name, rows)


def test_safe_apply_refuses_when_scan_reports_a_branch_collision(tmp_path):
    cur = tmp_path / "canon"
    _write_canon(cur, _frames())
    before = (cur / "nodes_v2.csv").read_bytes()
    merged = _frames()["nodes_v2.csv"] + [["O3", "Organization", "C", "", ""]]   # would mint O3
    strand = lambda new_ids_by_file, cwd: {"feat": {"nodes_v2.csv": ["O3"]}}      # O3 already on feat
    import pytest
    with pytest.raises(safe_apply.SafeApplyRefused):
        safe_apply.safe_apply(
            canon_dir=str(cur), merged={"nodes_v2.csv": merged},
            expected_deltas={"nodes_v2.csv": 1}, stage_dir=str(tmp_path / "stage"),
            bak_suffix=".bak.t", apply=True, branch_scan=strand)
    assert (cur / "nodes_v2.csv").read_bytes() == before        # refuse-closed: no write
    assert not (cur / "nodes_v2.csv.bak.t").exists()            # and no .bak


def test_safe_apply_proceeds_when_scan_is_clean(tmp_path):
    cur = tmp_path / "canon"
    _write_canon(cur, _frames())
    merged = _frames()["nodes_v2.csv"] + [["O3", "Organization", "C", "", ""]]
    res = safe_apply.safe_apply(
        canon_dir=str(cur), merged={"nodes_v2.csv": merged},
        expected_deltas={"nodes_v2.csv": 1}, stage_dir=str(tmp_path / "stage"),
        bak_suffix=".bak.t", apply=True, branch_scan=lambda *a: {})
    assert res.applied is True


# --- real-git end-to-end: find_branch_id_collisions against actual git plumbing (rev-parse /
# for-each-ref / rev-list / show). Skips where git is unavailable (the sandbox). ---

import shutil          # noqa
import subprocess      # noqa

import pytest          # noqa

_no_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not available")


def _rg(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                           "-c", "commit.gpgsign=false"] + list(a),
                          cwd=str(cwd), capture_output=True, text=True)


@_no_git
def test_find_collisions_real_git_e2e(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    if _rg(root, "init", "-q", "-b", "main").returncode != 0:
        pytest.skip("git init unsupported here")
    (root / "data").mkdir()
    for name, rows in _frames().items():
        safe_apply.write_rows(root / "data" / name, rows)
    _rg(root, "add", "-A")
    _rg(root, "commit", "-qm", "base canon")

    # a branch mints OZ9 in nodes -> off-HEAD strand carrying that id
    _rg(root, "checkout", "-q", "-b", "feat")
    safe_apply.write_rows(root / "data" / "nodes_v2.csv",
                          _frames()["nodes_v2.csv"] + [["OZ9", "Organization", "Z", "", ""]])
    _rg(root, "add", "-A")
    _rg(root, "commit", "-qm", "+OZ9")
    _rg(root, "checkout", "-q", "main")

    got = stranded_id.find_branch_id_collisions(
        {"nodes_v2.csv": {"OZ9", "ONOTHERE"}}, root)     # real git runner (git=None)
    assert got == {"feat": {"nodes_v2.csv": ["OZ9"]}}    # OZ9 caught, ONOTHERE not

    # once merged, the id is reachable from HEAD -> no longer a strand -> quiet
    _rg(root, "merge", "-q", "--no-ff", "-m", "merge feat", "feat")
    assert stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"OZ9"}}, root) == {}


# --- fetch-before-scan: a mint that sits on origin is in the refs/remotes picture
# the scan reads only once it is fetched. ---

def test_fetch_origin_runs_git_fetch_and_degrades_closed():
    calls = []
    ok = stranded_id.fetch_origin("/x", git=lambda *a: calls.append(a) or "")
    assert ok is True
    assert calls == [("fetch", "origin", "--prune", "--quiet")]
    assert stranded_id.fetch_origin("/x", git=lambda *a: None) is False


def test_safe_apply_default_scan_fetches_first_injected_scan_does_not(tmp_path, monkeypatch):
    cur = tmp_path / "canon"
    _write_canon(cur, _frames())
    merged = _frames()["nodes_v2.csv"] + [["O3", "Organization", "C", "", ""]]
    fetched = []
    monkeypatch.setattr(stranded_id, "fetch_origin", lambda cwd, git=None: fetched.append(cwd))
    monkeypatch.setattr(stranded_id, "find_branch_id_collisions", lambda *a, **k: {})
    res = safe_apply.safe_apply(
        canon_dir=str(cur), merged={"nodes_v2.csv": merged},
        expected_deltas={"nodes_v2.csv": 1}, stage_dir=str(tmp_path / "stage"),
        bak_suffix=".bak.t", apply=False)
    assert res.ok and len(fetched) == 1          # default path fetches before scanning
    safe_apply.safe_apply(
        canon_dir=str(cur), merged={"nodes_v2.csv": merged},
        expected_deltas={"nodes_v2.csv": 1}, stage_dir=str(tmp_path / "stage2"),
        bak_suffix=".bak.t", apply=False, branch_scan=lambda *a: {})
    assert len(fetched) == 1                     # injected scan (tests) skips the fetch


@_no_git
def test_stale_remote_collision_missed_without_fetch_caught_with_it(tmp_path):
    origin = tmp_path / "origin"
    origin.mkdir()
    if _rg(origin, "init", "-q", "-b", "main").returncode != 0:
        pytest.skip("git init unsupported here")
    (origin / "data").mkdir()
    for name, rows in _frames().items():
        safe_apply.write_rows(origin / "data" / name, rows)
    _rg(origin, "add", "-A")
    _rg(origin, "commit", "-qm", "base canon")

    clone = tmp_path / "clone"
    assert _rg(tmp_path, "clone", "-q", str(origin), str(clone)).returncode == 0

    # AFTER the clone, a sibling lane mints OZ9 on a branch at origin (never fetched here)
    _rg(origin, "checkout", "-q", "-b", "sibling")
    safe_apply.write_rows(origin / "data" / "nodes_v2.csv",
                          _frames()["nodes_v2.csv"] + [["OZ9", "Organization", "Z", "", ""]])
    _rg(origin, "add", "-A")
    _rg(origin, "commit", "-qm", "+OZ9 (sibling mint)")
    _rg(origin, "checkout", "-q", "main")

    # the canary's control: before the fetch the remote picture does not hold the branch
    missed = stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"OZ9"}}, clone)
    assert missed == {}

    # fetch, then the same scan catches the stranded id on the remote branch
    assert stranded_id.fetch_origin(clone) is True
    got = stranded_id.find_branch_id_collisions({"nodes_v2.csv": {"OZ9"}}, clone)
    assert got == {"origin/sibling": {"nodes_v2.csv": ["OZ9"]}}
