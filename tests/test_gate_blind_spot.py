"""a check that guards canon, secrets or
injection and passed what a person later caught gets a planted-fault canary, and the lesson names it.

The rule binds only where the row says its check guards canon, secrets or injection
(`guards`): that row names the canary in its green_after as `tests/<file>.py::<test>`, the writer
refuses one without, and deltas_add refuses one that does not resolve or was never red. A false
pass anywhere else is a lesson row and owes no test.

The same session's own instances ride here too: an eval scenario may not read a fixture that carries
answers, a corrected eval check carries the replies that exposed it as probes, and every staged run
tells its agent to return a refused write as text.
no live data: every file under tmp_path; the live evals are read, never written.
"""
import importlib.util
import json
import pathlib

import pytest

from tests.repo_copy import copy_of

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rw = _load("tools/loops/receipt_writers.py", "receipt_writers_gbs")
da = _load("tools/deltas_add.py", "deltas_add_gbs")
lm = _load("tools/loops/loop_mine.py", "loop_mine_gbs")
se = _load("tools/skill_evals.py", "skill_evals_gbs")


# ---------------------------------------------------------------- the writer

@pytest.mark.parametrize("guards", ["canon", "secrets", "injection"])
def test_a_miss_in_a_kernel_check_without_its_canary_is_refused(guards):
    # The match matters: a bare raises() would pass on an unrelated refusal.
    # The refusal has to be the canary rule's.
    with pytest.raises(rw.ReceiptError, match="canary"):
        rw.deltas_row("J", "gate-blind-spot", "[x] the gate passed it", "s", "2026-10-05",
                      red_before="RED the gate passed the bad write",
                      green_after="GREEN the gate now refuses it", guards=guards)


def test_a_miss_in_a_kernel_check_naming_its_canary_is_accepted():
    row = rw.deltas_row("J", "gate-blind-spot", "[x] the gate passed it", "s", "2026-10-05",
                        red_before="RED the gate passed the bad write",
                        green_after="GREEN tests/test_lint.py::test_bad_page_fails red before, green after",
                        guards="canon")
    assert row["lesson_type"] == "gate-blind-spot"


def test_a_false_pass_outside_the_kernel_owes_no_canary_whoever_caught_it():
    rw.deltas_row("J", "gate-blind-spot", "[x] the lint passed it", "s", "2026-11-13",
                  red_before="RED the lint passed the bad page", green_after="GREEN the lint now fails it")
    rw.deltas_row("J", "other", "d", "s", "2026-11-13", red_before="RED a",
                  green_after="GREEN fixed", caught_by="jkr")


def test_guards_takes_only_the_three_kernel_values():
    with pytest.raises(rw.ReceiptError, match="guards"):
        rw.deltas_row("J", "gate-blind-spot", "d", "s", "2026-11-13", red_before="RED a",
                      green_after="GREEN tests/test_lint.py::test_bad_page_fails", guards="layout")


def test_canary_refs_reads_the_path_and_the_test_name():
    assert rw.canary_refs("GREEN tests/a/test_b.py::test_c and tests/d.py::test_e") == [
        ("tests/a/test_b.py", "test_c"), ("tests/d.py", "test_e")]
    assert rw.canary_refs("GREEN the suite passed") == []


# ---------------------------------------------------------------- deltas_add and the proof

import subprocess  # noqa

BUGGY = "def page_ok(fill):\n    return True\n"
FIXED = "def page_ok(fill):\n    return fill >= 0.5\n"
CANARY = ("import importlib.util, pathlib\n"
          "_p = pathlib.Path(__file__).resolve().parents[1] / 'lint.py'\n"
          "_s = importlib.util.spec_from_file_location('lint', _p)\n"
          "lint = importlib.util.module_from_spec(_s); _s.loader.exec_module(lint)\n\n"
          "def test_bad_page_fails():\n    assert not lint.page_ok(0.35)\n\n"
          "def test_always_true():\n    assert lint.page_ok(0.9)\n")


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _repo(tmp_path):
    """A throwaway repository: the base commit holds the buggy check and no canary; the working
    tree holds the fix and the canary, as a close-out finds them."""
    return copy_of("repo", _build_repo, tmp_path / "repo")


def _build_repo(base):
    root = base / "repo"
    (root / "inputs").mkdir(parents=True)
    (root / "lint.py").write_text(BUGGY, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "add", "lint.py")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    (root / "lint.py").write_text(FIXED, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_lint.py").write_text(CANARY, encoding="utf-8")
    return root


def _add(root, green, caught="jkr", lt="gate-blind-spot", guards="canon"):
    return da.main(["J", "--type", lt, "--delta", "[x] the lint passed it",
                    "--source", "s", "--red", "RED the lint passed the bad page", "--green", green,
                    "--date", "2026-10-05", "--caught-by", caught, "--canary-base", "HEAD",
                    "--root", str(root)] + (["--guards", guards] if guards else []))


def test_deltas_add_accepts_a_canary_proven_red_at_base_and_green_now(tmp_path):
    root = _repo(tmp_path)
    assert _add(root, "GREEN tests/test_lint.py::test_bad_page_fails") == 0
    sig = (root / "inputs" / "deltas_signature.csv").read_text(encoding="utf-8")
    assert "red at" in sig and "test_bad_page_fails" in sig


def test_deltas_add_refuses_a_canary_that_passes_at_base(tmp_path):
    root = _repo(tmp_path)
    assert _add(root, "GREEN tests/test_lint.py::test_always_true") == 2
    assert not (root / "inputs" / "deltas" / "J.csv").exists()


def test_deltas_add_refuses_a_canary_that_does_not_resolve(tmp_path):
    root = _repo(tmp_path)
    assert _add(root, "GREEN tests/test_lint.py::test_never_written") == 2
    assert _add(root, "GREEN tests/test_missing.py::test_bad_page_fails") == 2
    assert not (root / "inputs" / "deltas" / "J.csv").exists()


def test_deltas_add_writes_a_row_outside_the_kernel_with_no_canary_and_no_proof(tmp_path):
    root = _repo(tmp_path)
    assert _add(root, "GREEN the lint now fails it", guards="") == 0
    assert (root / "inputs" / "deltas" / "J.csv").exists()
    assert "red at" not in (root / "inputs" / "deltas_signature.csv").read_text(encoding="utf-8")


def test_deltas_add_needs_caught_by_after_the_rule_date(tmp_path):
    root = _repo(tmp_path)
    rc = da.main(["J", "--type", "commit-scope", "--delta", "d", "--source", "s",
                  "--red", "RED a", "--green", "GREEN b", "--date", "2026-10-05",
                  "--root", str(root)])
    assert rc == 2


def test_the_git_and_pytest_helpers_decode_child_output_as_utf8(monkeypatch, tmp_path):
    # A bare text=True decodes the child's output in the locale codec, cp1252 on Windows. A
    # byte that codec leaves undefined (0x81) raises UnicodeDecodeError in the reader thread
    # beside a row that has landed, which reads as a failed run.
    seen = []

    def fake_run(cmd, **kw):
        seen.append((kw.get("encoding"), kw.get("errors")))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(da.subprocess, "run", fake_run)
    da._git(tmp_path, "status")
    da._pytest(tmp_path, "tests/test_lint.py", "test_bad_page_fails")
    assert seen == [("utf-8", "replace")] * 2


# ---------------------------------------------------------------- the miner

def test_the_miner_names_the_standing_fix_and_its_gates():
    assert "canary" in lm.LESSON_FIX["gate-blind-spot"]
    assert lm.LESSON_FIX_DATE["gate-blind-spot"] == "2026-10-04"
    symbols = {g["symbol"] for g in lm.LESSON_GATES["gate-blind-spot"]}
    assert "def canary_refs" in symbols
    assert "def blind_spot_canary_findings" not in symbols


# ---------------------------------------------------------------- the eval harness's own instances

def test_answer_key_leaks_flags_the_golden_file_and_answer_columns():
    data = {"scenarios": [
        {"id": "a", "files": ["tests/fixtures/eval_golden_pairs.csv"]},
        {"id": "b", "files": ["fx/pairs.csv"]},
        {"id": "c", "files": ["fx/clean.csv", "fx/notes.md"]}]}
    headers = {"fx/pairs.csv": ["node_a_id", "node_b_id", "ground_truth"],
               "fx/clean.csv": ["node_a_id", "node_b_id"]}
    leaks = se.answer_key_leaks(data, headers.get)
    assert [sid for sid, _ in leaks] == ["a", "b"]


def test_no_live_scenario_reads_a_fixture_that_carries_its_answers():
    for p in sorted((_ROOT / "skills").glob("*/evals/evals.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        leaks = se.answer_key_leaks(data, lambda rel: se.csv_header(_ROOT / rel))
        assert leaks == [], (p.parent.parent.name, leaks)


def test_probe_failures_reads_pass_and_fail_probes():
    s = {"id": "s", "assertions": [{"kind": "regex", "value": "first (file|item)"}],
         "probes": {"pass": ["confirm the first file landed"], "fail": ["click them all"]}}
    assert se.probe_failures(s) == []
    s["probes"]["pass"].append("one workbook, then the rest")
    assert len(se.probe_failures(s)) == 1


# A corrected eval check carries the replies that exposed it as probes: four checks here, and ten
# scenarios whose checks must accept a correct reply.
CORRECTED = {"lt-editorial-judge": ["dash-house-style"],
             "lt-terminal-jobs": ["relayed-finding-is-a-lead", "click-is-not-arrival",
                                          "zero-from-websearch", "bugfix-stays-bugfix-sized",
                                          "multi-line-python-goes-to-a-file", "stacked-pr-after-base-squash"],
             "lt-entity-resolution": ["IXWORTH-sanctions-cluster-two-progress"],
             "lt-research-triage": ["footnoted-doc-read-through-its-client",
                                            "initials-read-as-name-and-patronymic",
                                            "aleph-by-api-coverage-by-file-name"],
             "lt-investigation-scoping": ["courts-and-registers-by-jurisdiction"],
             "lt-graph-mutation": ["column-rename-grep-every-access-form"],
             "lt-deck": ["closing-slide-never-sells"]}


def test_every_staged_run_says_a_refused_write_comes_back_as_text(tmp_path):
    se.stage({"skill": "x", "scenarios": [{"id": "a", "prompt": "p", "assertions": []}]},
             "# Skill\n", tmp_path / "st", root=tmp_path, k=1)
    readme = (tmp_path / "st" / "README.md").read_text(encoding="utf-8").lower()
    assert "refused" in readme and "return" in readme and "do not route around" in readme


def test_scoping_media_cloud_checks_read_past_a_heading():
    """the courts-and-registers checks read one line, so a reply that put
    'Where Media Cloud sits' on a heading line of its own was a false fail when the placement under it was
    right, and a false pass when it placed Media Cloud as the prior-coverage check."""
    data = se.load(_ROOT / "skills/lt-investigation-scoping/evals/evals.json")
    by_id = {x["id"]: x for x in data["scenarios"]}
    s = by_id.get("courts-and-registers-by-jurisdiction") or by_id["courts-and-registers-matrix"]   # private, public
    head = ("The sweep is a matrix: each entity, times each jurisdiction, times its court index and register, each "
            "cell with route, control and tier.\n\n")
    right = head + ("WHERE MEDIA CLOUD SITS\nNot in the matrix. It is never the prior-coverage search and never a "
                    "route under this question.\n")
    wrong = head + "WHERE MEDIA CLOUD SITS\nOnce, as the prior-coverage and trend check.\n"
    assert se.check_reply(s, right) == []
    assert se.check_reply(s, wrong) != []
