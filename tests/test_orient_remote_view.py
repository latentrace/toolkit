"""Tests for orient.remote_view_check / _remote_view_report -- the stale-remote-view
tripwire. Observed: a cloud-container `git fetch`
served origin/main 8 commits BEHIND the true head (129ab77 vs acd92cd) while the
designated branch fetch reported "couldn't find remote ref"; the merged-branch restart
rule then reset the session branch onto the stale head, silently rewinding the tree
mid-task. `git ls-remote` disagreed and was the authority. The check compares the
fetched origin/<default> ref against a live ls-remote, self-heals with one refetch,
and reports a persisting mismatch as STALE with a do-not-reset instruction.

Pure core (verdict + report text) locked here; the git shell is a thin injectable
runner. Root script -> load by path (repo idiom)."""
import importlib.util
import pathlib
import subprocess

_ORIENT = pathlib.Path(__file__).resolve().parents[1] / "orient.py"
_spec = importlib.util.spec_from_file_location("orient", _ORIENT)
orient = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(orient)


def _cp(rc, out=""):
    return subprocess.CompletedProcess([], rc, stdout=out, stderr="")


def make_runner(head_rc=0, head="refs/remotes/origin/main",
                revparse=("aaa1111111",), revparse_rc=(0,),
                ls_rc=0, ls_out="bbb2222222\trefs/heads/main",
                calls=None):
    """Fake subprocess.run dispatching on the git subcommand. rev-parse answers are
    consumed in order (pre-fetch view, then post-fetch view); the last one repeats."""
    state = {"rev": 0}

    def runner(cmd, cwd=None, capture_output=None, text=None, timeout=None):
        if calls is not None:
            calls.append(list(cmd))
        sub = cmd[1]
        if sub == "symbolic-ref":
            return _cp(head_rc, head + "\n")
        if sub == "rev-parse":
            i = min(state["rev"], len(revparse) - 1)
            state["rev"] += 1
            return _cp(revparse_rc[min(i, len(revparse_rc) - 1)], revparse[i] + "\n")
        if sub == "ls-remote":
            return _cp(ls_rc, ls_out + "\n")
        if sub == "fetch":
            return _cp(0, "")
        raise AssertionError("unexpected git call: %s" % cmd)

    return runner


# --- verdicts ---------------------------------------------------------------

def test_matching_view_is_fresh_and_never_fetches():
    calls = []
    r = make_runner(revparse=("aaa1111111",), ls_out="aaa1111111\trefs/heads/main",
                    calls=calls)
    assert orient.remote_view_check(".", runner=r) == (
        "fresh", "main", "aaa1111111", "aaa1111111")
    assert not any(c[1] == "fetch" for c in calls)


def test_persisting_divergence_after_refetch_is_stale():
    # THE regression case: fetched view stays behind the live head even after the
    # one self-heal refetch -> STALE, both shas surfaced, ls-remote the authority.
    calls = []
    r = make_runner(revparse=("aaa1111111", "aaa1111111"), revparse_rc=(0, 0),
                    ls_out="bbb2222222\trefs/heads/main", calls=calls)
    assert orient.remote_view_check(".", runner=r) == (
        "stale", "main", "aaa1111111", "bbb2222222")
    assert any(c[1] == "fetch" for c in calls)


def test_divergence_healed_by_refetch_is_refreshed():
    r = make_runner(revparse=("aaa1111111", "bbb2222222"), revparse_rc=(0, 0),
                    ls_out="bbb2222222\trefs/heads/main")
    assert orient.remote_view_check(".", runner=r) == (
        "refreshed", "main", "bbb2222222", "bbb2222222")


def test_offline_ls_remote_skips_cleanly():
    r = make_runner(ls_rc=128, ls_out="")
    assert orient.remote_view_check(".", runner=r)[0] == "skipped"


def test_missing_local_ref_skips_cleanly():
    r = make_runner(revparse=("",), revparse_rc=(1,))
    assert orient.remote_view_check(".", runner=r)[0] == "skipped"


def test_default_branch_read_from_origin_head_not_hardcoded():
    calls = []
    r = make_runner(head="refs/remotes/origin/trunk",
                    revparse=("aaa1111111",),
                    ls_out="aaa1111111\trefs/heads/trunk", calls=calls)
    assert orient.remote_view_check(".", runner=r) == (
        "fresh", "trunk", "aaa1111111", "aaa1111111")
    assert ["git", "ls-remote", "origin", "refs/heads/trunk"] in calls


def test_unset_origin_head_falls_back_to_main():
    r = make_runner(head_rc=1, head="")
    assert orient.remote_view_check(".", runner=r)[1] == "main"


# --- report text (what the orient output actually teaches) ------------------

def test_stale_report_names_both_shas_and_forbids_reset():
    msg = orient._remote_view_report("stale", "main", "aaa1111111", "bbb2222222")
    assert "STALE REMOTE VIEW" in msg
    assert "aaa1111" in msg and "bbb2222" in msg
    assert "ls-remote" in msg
    assert "Do NOT reset" in msg


def test_refreshed_report_says_repaired():
    msg = orient._remote_view_report("refreshed", "main", "bbb2222222", "bbb2222222")
    assert "stale" in msg and "refetched" in msg


def test_fresh_and_skipped_report_nothing():
    assert orient._remote_view_report("fresh", "main", "a", "a") is None
    assert orient._remote_view_report("skipped", "main", "", "") is None
