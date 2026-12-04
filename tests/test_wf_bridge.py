"""Canaries for the wf_bridge CLI (OPENPLANTER adoption residual, first live wiring
2026-07-22). The bridge is how a NON-Python wrapper (a dynamic-workflow JS script, a
bash loop) routes through the loop_runtime primitives cross-process, so these canaries
exercise the real contract: a subprocess per call, distinct exit codes per failure
class, state on disk under a throwaway dir (never a live path — the frozen-fixture rule fixtures rule).

Exit-code contract (the wrapper branches on these):
  0 ok · 2 fail-closed input / tier / class violation · 3 write-claim conflict ·
  4 repeat-blocked
"""
import json
import subprocess
import sys
from pathlib import Path

BRIDGE = str(Path(__file__).resolve().parents[1] / "tools" / "loops" / "wf_bridge.py")


def run(*args):
    return subprocess.run([sys.executable, BRIDGE, *args],
                          capture_output=True, text=True, encoding="utf-8")


# --- tag ---

def test_tag_plain(tmp_path):
    r = run("tag", "--step", "1", "--total", "10", "--remaining", "0.8")
    assert r.returncode == 0
    assert r.stdout.strip() == "[step 1/10 | context 80% remaining]"


def test_tag_deliver_escalation_passes_through():
    r = run("tag", "--step", "9", "--total", "10", "--remaining", "0.2")
    assert r.returncode == 0
    assert "WRITE THE DELIVERABLE NOW" in r.stdout


def test_tag_bad_step_fails_closed():
    r = run("tag", "--step", "0", "--total", "10", "--remaining", "0.8")
    assert r.returncode == 2
    assert "outside" in r.stderr


# --- spawn-check ---

def test_spawn_down_ok():
    r = run("spawn-check", "--spawner", "fable", "--child", "sonnet",
            "--job-class", "repo-native-code")
    assert r.returncode == 0
    assert "spawn-ok frontier -> mid" in r.stdout


def test_spawn_up_blocked():
    r = run("spawn-check", "--spawner", "sonnet", "--child", "fable",
            "--job-class", "repo-native-code")
    assert r.returncode == 2
    assert "delegation UP is blocked" in r.stderr


def test_spawn_without_job_class_is_refused_at_this_surface():
    # In-process check_spawn may take job_class=None; the cross-process surface must
    # not -- omission here would be a silent the autonomy boundary bypass.
    r = run("spawn-check", "--spawner", "fable", "--child", "haiku")
    assert r.returncode == 2


def test_adjudication_unspawnable_at_any_tier():
    r = run("spawn-check", "--spawner", "fable", "--child", "haiku",
            "--job-class", "adjudication")
    assert r.returncode == 2
    assert "the autonomy boundary" in r.stderr


def test_unknown_model_fails_closed():
    r = run("spawn-check", "--spawner", "fable", "--child", "gpt9",
            "--job-class", "mechanical")
    assert r.returncode == 2
    assert "unknown tier/model" in r.stderr


# --- claim (lockfile-per-claim; atomic first-writer-wins on POSIX and Windows) ---

def test_first_claim_wins_and_is_idempotent(tmp_path):
    d, p = str(tmp_path / "claims"), str(tmp_path / "out.csv")
    assert run("claim", "--dir", d, "--path", p, "--owner", "agentA").returncode == 0
    again = run("claim", "--dir", d, "--path", p, "--owner", "agentA")
    assert again.returncode == 0
    assert "already held" in again.stdout


def test_second_owner_conflicts_naming_both(tmp_path):
    d, p = str(tmp_path / "claims"), str(tmp_path / "out.csv")
    run("claim", "--dir", d, "--path", p, "--owner", "agentA")
    r = run("claim", "--dir", d, "--path", p, "--owner", "agentB")
    assert r.returncode == 3
    assert "agentA" in r.stderr and "agentB" in r.stderr


def test_aliased_spellings_of_one_path_collide(tmp_path):
    d = str(tmp_path / "claims")
    p = tmp_path / "sub" / ".." / "out.csv"
    canonical = tmp_path / "out.csv"
    run("claim", "--dir", d, "--path", str(canonical), "--owner", "agentA")
    r = run("claim", "--dir", d, "--path", str(p), "--owner", "agentB")
    assert r.returncode == 3


def test_empty_owner_fails_closed(tmp_path):
    r = run("claim", "--dir", str(tmp_path), "--path", str(tmp_path / "x"),
            "--owner", "  ")
    assert r.returncode == 2


# --- repeat-check / repeat-record ---

def test_third_identical_failed_run_blocked(tmp_path):
    state = str(tmp_path / "repeat.json")
    cmd = "pytest -q tests/test_x.py"
    assert run("repeat-check", "--state", state, "--command", cmd).returncode == 0
    run("repeat-record", "--state", state, "--command", cmd, "--failed")
    assert run("repeat-check", "--state", state, "--command", cmd).returncode == 0
    run("repeat-record", "--state", state, "--command", cmd, "--failed")
    blocked = run("repeat-check", "--state", state, "--command", cmd)
    assert blocked.returncode == 4
    assert "no third" in blocked.stderr


def test_success_resets_counter(tmp_path):
    state = str(tmp_path / "repeat.json")
    cmd = "build"
    run("repeat-record", "--state", state, "--command", cmd, "--failed")
    run("repeat-record", "--state", state, "--command", cmd, "--failed")
    run("repeat-record", "--state", state, "--command", cmd, "--ok")
    assert run("repeat-check", "--state", state, "--command", cmd).returncode == 0


def test_unrelated_command_does_not_reset(tmp_path):
    state = str(tmp_path / "repeat.json")
    run("repeat-record", "--state", state, "--command", "a", "--failed")
    run("repeat-record", "--state", state, "--command", "b", "--ok")
    run("repeat-record", "--state", state, "--command", "a", "--failed")
    assert run("repeat-check", "--state", state, "--command", "a").returncode == 4


def test_corrupt_state_fails_closed_never_resets(tmp_path):
    state = tmp_path / "repeat.json"
    state.write_text("{not json", encoding="utf-8")
    r = run("repeat-check", "--state", str(state), "--command", "a")
    assert r.returncode == 2
    assert "corrupt" in r.stderr.lower()


def test_state_file_round_trips_utf8(tmp_path):
    state = str(tmp_path / "repeat.json")
    cmd = "py -3.13 -m wt.sources.gleif.driver --name Ærø"
    run("repeat-record", "--state", state, "--command", cmd, "--failed")
    data = json.loads(Path(state).read_text(encoding="utf-8"))
    assert data["fails"][cmd] == 1


# --- hardening canaries: the exit-code contract ---
# On every path below the exit-code contract is
# 0/2/3/4 and NOTHING may escape as a bare traceback exit 1.

def _claim_lock_files(claims_dir):
    return list(Path(claims_dir).glob("*.claim"))


def test_zero_byte_lock_is_conflict_not_input_error(tmp_path):
    # A crashed winner leaves a 0-byte lock: the lock HOLDS (exit 3, not 2), and the
    # message names the exact file to repair -- no permanent unexplained poisoning.
    d, p = str(tmp_path / "claims"), str(tmp_path / "out.csv")
    run("claim", "--dir", d, "--path", p, "--owner", "agentA")
    lock = _claim_lock_files(d)[0]
    lock.write_text("", encoding="utf-8")
    r = run("claim", "--dir", d, "--path", p, "--owner", "agentB")
    assert r.returncode == 3
    assert str(lock) in r.stderr and "repair deliberately" in r.stderr


def test_foreign_lock_without_owner_is_conflict(tmp_path):
    d, p = str(tmp_path / "claims"), str(tmp_path / "out.csv")
    run("claim", "--dir", d, "--path", p, "--owner", "agentA")
    _claim_lock_files(d)[0].write_text("{}", encoding="utf-8")
    r = run("claim", "--dir", d, "--path", p, "--owner", "agentA")
    assert r.returncode == 3
    assert "no owner field" in r.stderr


def test_state_at_directory_fails_closed_not_traceback(tmp_path):
    r = run("repeat-check", "--state", str(tmp_path), "--command", "a")
    assert r.returncode == 2
    assert "Traceback" not in r.stderr


def test_claim_dir_at_existing_file_fails_closed(tmp_path):
    blocker = tmp_path / "claims"
    blocker.write_text("i am a file", encoding="utf-8")
    r = run("claim", "--dir", str(blocker), "--path", str(tmp_path / "x"),
            "--owner", "agentA")
    assert r.returncode == 2
    assert "Traceback" not in r.stderr


def test_empty_command_refused_by_check_and_record(tmp_path):
    state = str(tmp_path / "repeat.json")
    assert run("repeat-check", "--state", state, "--command", " ").returncode == 2
    assert run("repeat-record", "--state", state, "--command", "",
               "--failed").returncode == 2


def test_missing_subcommand_exits_2():
    assert run().returncode == 2


def test_concurrent_double_claim_exactly_one_winner(tmp_path):
    # The pre-hardening bridge misclassified 52% of contended rounds as exit 2 (live
    # race probe). Post-hardening: every round resolves to exactly one 0 and one 3.
    for i in range(10):
        d = str(tmp_path / "claims")
        p = str(tmp_path / f"out{i}.csv")
        procs = [subprocess.Popen(
            [sys.executable, BRIDGE, "claim", "--dir", d, "--path", p,
             "--owner", owner], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for owner in ("agentA", "agentB")]
        codes = sorted(pr.wait() for pr in procs)
        assert codes == [0, 3], f"round {i}: {codes}"


def test_repeat_record_creates_missing_parent_dirs(tmp_path):
    state = str(tmp_path / "deep" / "nested" / "repeat.json")
    r = run("repeat-record", "--state", state, "--command", "a", "--failed")
    assert r.returncode == 0
    assert json.loads(Path(state).read_text(encoding="utf-8"))["fails"]["a"] == 1


def test_repeat_ok_on_never_seen_command_is_clean_noop(tmp_path):
    state = str(tmp_path / "repeat.json")
    r = run("repeat-record", "--state", state, "--command", "new", "--ok")
    assert r.returncode == 0
    assert json.loads(Path(state).read_text(encoding="utf-8"))["fails"] == {}


def test_symlinked_alias_of_one_path_collides(tmp_path):
    # realpath in the ONE normalizer (loop_runtime._key): a symlinked spelling of a
    # claimed file is the same claim. POSIX-only; Windows symlinks need privilege.
    if sys.platform.startswith("win"):
        return
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "alias"
    link_dir.symlink_to(real_dir, target_is_directory=True)
    d = str(tmp_path / "claims")
    run("claim", "--dir", d, "--path", str(real_dir / "out.csv"), "--owner", "agentA")
    r = run("claim", "--dir", d, "--path", str(link_dir / "out.csv"), "--owner", "agentB")
    assert r.returncode == 3
