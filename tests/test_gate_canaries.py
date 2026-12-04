"""Guard canaries: prove the guards refuse, not only that they exist.

One canary per guard class. Each is proven by mutation: the paired test runs the same attempt
against a deliberately permissive stub and asserts the canary reads it as not refused. If a real
guard ever regresses to permissive, the fires test goes red and names the guard. The deep suites
named beside each entry own that guard's full behavior.

Pure decision functions and tmp_path only: no live canonical table and no live git state.
"""
import importlib.util
import pathlib
import sys

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))


def _load(relpath, name):
    spec = importlib.util.spec_from_file_location(name, _ROOT / relpath)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


oc = _load("ops_check.py", "ops_check_gc")
guard = _load("tools/hooks/pretooluse_guard.py", "pretooluse_guard_gc")

from wt.security import commit_guard, contract_digest, safe_apply  # noqa

sys.path.insert(0, str(_ROOT / "tools" / "loops"))
import loop_runtime as lr  # noqa


# --- the canary table --------------------------------------------------------------
# Each canary: attempt(gate) -> True iff the gate REFUSED the blocked operation.
# `gate` is the real gate callable; `stub` is the permissive mutant that must be
# detected as not-refusing. Every entry names the deep suite that owns the gate's
# full behavior; this table is the cross-gate drift monitor.


def _refused_by_exception(fn, exc, *args, **kwargs):
    try:
        fn(*args, **kwargs)
        return False
    except exc:
        return True


def _with_env(key, value, thunk):
    import os
    prior = os.environ.get(key)
    os.environ[key] = value
    try:
        return thunk()
    finally:
        if prior is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = prior


_MINI_FRAMES = {
    "nodes_v2.csv": [["id", "schema", "name", "status", "notes"],
                     ["O1", "Organization", "A", "", ""]],
    "edges_v2.csv": [["edge_id", "source", "target", "relationship_canonical",
                      "source_ids", "notes"]],
    "edges_v2_leaf.csv": [["edge_id", "source", "target", "relationship_canonical",
                           "source_ids", "notes"]],
    "deals_v2.csv": [["id", "notes"]],
    "documents_v2.csv": [["id", "notes"], ["S1", ""]],
}


def _safe_apply_mismatch(gate):
    """Drive the REAL applier entry with a delta the merged rows do not satisfy,
    against a throwaway mini-canon. Refusal must come from gate itself."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        canon = pathlib.Path(td) / "canon"
        canon.mkdir()
        for name, rows in _MINI_FRAMES.items():
            safe_apply.write_rows(canon / name, rows)
        merged = {"nodes_v2.csv": _MINI_FRAMES["nodes_v2.csv"]
                  + [["O2", "Organization", "B", "", ""]]}
        return gate(canon_dir=str(canon), merged=merged,
                    expected_deltas={"nodes_v2.csv": 5},   # actual add is 1: mismatch
                    stage_dir=str(pathlib.Path(td) / "stage"),
                    bak_suffix=".bak.canary", apply=False)


CANARIES = {
    # LINT: a vanished enforcer (a broken anchor) must be detected, never smoothed over.
    "enforcement-map-anchor-lint": dict(
        attempt=lambda gate: bool(gate([("wt/does_not_exist.py", "gone_symbol")],
                                       lambda rel: None)),
        gate=oc.anchor_failures,
        stub=lambda anchors, read_text: []),

    # HOOK: a git push to main is refused at the PreToolUse layer. Two canaries: the block with
    # enforcement forced on, and the live resolution path (enforce=None and the environment
    # variable, which is how the installed hook decides). A machine that never sets the variable
    # is a configuration matter no test can prove.
    # Deep suite: tests/test_pretooluse_guard.py.
    "guard-push-deny": dict(
        attempt=lambda gate: gate({"tool_name": "Bash",
                                   "tool_input": {"command": "git push origin main"}},
                                  enforce=True)[0] == 2,
        gate=guard.decide,
        stub=lambda data, enforce=None: (0, "")),
    "guard-push-deny-live-resolution": dict(
        attempt=lambda gate: _with_env("WT_ADR018_ENFORCE", "1", lambda: gate(
            {"tool_name": "Bash",
             "tool_input": {"command": "git push origin main"}})[0] == 2),
        gate=guard.decide,
        stub=lambda data, enforce=None: (0, "")),

    # BOUNDARY: the real safe_apply entry (not a reimplementation) refuses
    # a delta mismatch closed against a throwaway mini-canon; nothing is written.
    # Deep suite: tests/test_rc_apply_capability.py.
    "safe-apply-delta-refusal": dict(
        attempt=lambda gate: _refused_by_exception(
            _safe_apply_mismatch, safe_apply.SafeApplyRefused, gate),
        gate=safe_apply.safe_apply,
        stub=lambda **kw: safe_apply.Result(ok=True, gate_green=True,
                                            applied=False, errors=[])),

    # BOUNDARY: the scoped-add rule -- `git add -A` / `git add .` never pass.
    # Deep suite: tests/test_commit_canon_verdict.py + commit_guard's own tests.
    "commit-scope-add-A": dict(
        attempt=lambda gate: not gate(["git", "add", "-A"])[0],
        gate=commit_guard.scoped_add_ok,
        stub=lambda argv: (True, "")),
    "commit-scope-add-dot": dict(
        attempt=lambda gate: not gate(["git", "add", "."])[0],
        gate=commit_guard.scoped_add_ok,
        stub=lambda argv: (True, "")),

    # BOUNDARY: the no-AI-attribution rule -- a trailer never survives sanitization.
    "ai-trailer-strip": dict(
        attempt=lambda gate: "Co-Authored-By" not in gate(
            "msg\n\nCo-Authored-By: Claude <noreply@example.org>"),
        gate=commit_guard.sanitize_message,
        stub=lambda msg: msg),

    # RUN-HALF: adjudication is unspawnable at any tier.
    # Deep suite: tests/test_loop_runtime.py + tests/test_wf_bridge.py.
    "unspawnable-adjudication": dict(
        attempt=lambda gate: _refused_by_exception(
            gate, lr.UnspawnableClassError, "fable", "haiku", "adjudication"),
        gate=lr.check_spawn,
        stub=lambda *a, **k: ("frontier", "cheap")),

    # CONTRACT: an expected-delta block edited after signing refuses closed.
    # Deep suite: tests/test_contract_digest.py.
    "contract-digest-mismatch": dict(
        attempt=lambda gate: _refused_by_exception(
            gate, contract_digest.ContractDigestError,
            contract_digest.sign_text(
                "## 7. Expected-delta assertions\n- nodes: +1\n")[0]
            .replace("+1", "+9")),
        gate=contract_digest.verify_text,
        stub=lambda text, where="kickoff": "sha256:" + "0" * 64),
}


@pytest.mark.parametrize("name", sorted(CANARIES))
def test_gate_fires(name):
    """The real gate refuses the blocked operation. A red here names a gate that
    regressed to permissive -- drift, caught."""
    c = CANARIES[name]
    assert c["attempt"](c["gate"]), f"gate {name} did NOT refuse -- permissive drift"


@pytest.mark.parametrize("name", sorted(CANARIES))
def test_canary_detects_permissive_mutant(name):
    """The mutation proof: the same attempt against a deliberately permissive stub
    reads as not-refused. This is each canary observed RED once -- if it cannot
    distinguish the stub, it would also miss a real regression."""
    c = CANARIES[name]
    assert not c["attempt"](c["stub"]), (
        f"canary {name} cannot detect a permissive gate -- vacuous canary")


# --- the hook command paths ----------------------------------------------------------------
# A hook invoked by a path relative to the working directory fails closed on every guarded tool
# after one change of directory in a compound command. Each hook command is anchored on
# CLAUDE_PROJECT_DIR, the project root where the session started.

def test_hook_commands_resolve_independent_of_cwd():
    import json
    settings = json.loads((_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    commands = [h["command"] for group in settings["hooks"].values()
                for entry in group for h in entry["hooks"]]
    assert commands
    for c in commands:
        assert "CLAUDE_PROJECT_DIR" in c, c


# --- commit-flag deny globs are space-bounded ------------------------------------------------
# A glob for the short skip-verification flag that matched its two characters anywhere in the
# command string refused a commit whose subject merely contained them. The globs are bounded by
# spaces, and the guard's quote-aware token rule stays the precise layer. The glob strings are
# assembled from parts so that no command line or file write carries the pattern the guard refuses.

_SHORT_UNBOUNDED = "(git commit" + "*-n*)"
_SHORT_BOUNDED = ("(git commit" + "* -n *)", "(git commit" + "* -n)")
_LONG = "(git commit" + "*--no-verify*)"


def test_commit_flag_deny_globs_are_space_bounded():
    import json
    settings = json.loads((_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    deny = settings["permissions"]["deny"]
    unbounded = [d for d in deny if d.endswith(_SHORT_UNBOUNDED)]
    assert unbounded == [], unbounded
    for tool in ("Bash", "PowerShell"):
        for tail in _SHORT_BOUNDED:
            assert tool + tail in deny, tool + tail
        assert tool + _LONG in deny          # the long form stays as it was


# --- Tier D executables never run ------------------------------------------------------------
# The scanner makes executable content loud, and the PreToolUse guard refuses the call. The guard
# cannot see where a command came from, so it refuses the shapes that fetch and execute in one
# step or take privilege, and refuses a package install except from a requirements file already
# in the repository. An install from the repository's own requirements file keeps working, and
# an install of a name read off a web page does not.


def test_tier_d_executables_are_refused_by_the_guard():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ptg", _ROOT / "tools" / "hooks" / "pretooluse_guard.py")
    ptg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ptg)

    def verdict(cmd):
        return ptg.decide({"tool_name": "Bash", "tool_input": {"command": cmd}}, enforce=True)[0]

    refused = [
        "pip install starbase-tools",
        "python3 -m pip install some-helper==1.2",
        "npm install -g some-helper",
        "npx some-helper --apply",
        "uvx ruff check .",
        "pipx run black .",
        "sudo apt-get install -y libfoo-dev",
        "chmod +x ./setup.sh",
    ]
    for cmd in refused:
        assert verdict(cmd) == 2, cmd

    # Only the `py -3.13` form is allowed on both platforms: where the launcher is present
    # `python3` counts as a bare interpreter, so a `python3 ...` sample here would test the
    # interpreter rule, not Tier D, and fail on Windows.
    allowed = [
        "py -3.13 -m pip install -r requirements-test.txt",
        "py -3.13 -m pip install --requirement requirements.txt",
        "py -3.13 -m pytest -q",
        "git status --short",
    ]
    for cmd in allowed:
        assert verdict(cmd) == 0, cmd
