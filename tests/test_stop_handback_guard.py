"""The Stop hook's hand-back check (tools/hooks/stop_handback_guard.py), chained from the commit-claim guard.

The close-out gate reads the stanza; this reads the reply. Synthetic replies only. The allow cases are
the tasks that are a person's by risk or capability, and the replies that say nothing waits on one.
"""
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

HOOKS = pathlib.Path(__file__).resolve().parents[1] / "tools" / "hooks"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HOOKS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


guard = _load("stop_handback_guard")
commit = _load("stop_commit_claim_guard")


FIRE = [
    "Done. These open items are waiting on you: the desk register change and the scrub rows.",
    "Yes, we're done here. Open items waiting on you:\n1. Update the desk register.",
    "The job is complete; the only thing left for you is the suite run on a local machine.",
    "You'll need to run `py -3.13 tools/x.py probe` to confirm the keys.",
    "Once you merge the PR, the next session can start.",
    "Action items for you: re-run the export checks and fix the four scrub rows.",
    "Over to you for the merge.",
    "This is on your end now.",
    "the maintainer runs the probe on a local machine.",
    "I can't run it here, so it waits on you.",
    "The helper refactor needs your decision before it lands.",
    "When you get a chance, apply the patch and rerun the tests.",
    "It's ready for you to apply.",
]

ALLOW = [
    "Nothing is waiting on you.",
    "No action needed on your end.",
    "Everything is landed; nothing is left for you.",
    "The canon write waits on your go.",
    "Whether the memo goes to the partner is waiting on you.",
    "The PACER pull costs money, so it waits on you.",
    "Rotating the FEC key is yours: it needs you, since it is a credential.",
    "Applying it needs your go: tools/hooks/ is root of trust.",
    "GitHub Actions billing needs you: it is an account admin setting.",
    "OpenAI's identity verification needs you.",
    "The memo's lead is an editorial call, so page one waits on you.",
    "I ran the suite, fixed the two reds, pushed, and set auto-merge.",
    "> waiting on you\n\nThat was your phrase; I did the work instead.",
    "Here is the command:\n```\n# once you run this, it is waiting on you\npy -3.13 tools/x.py\n```\nI ran it.",
    # quoted phrases are mentioned, not asserted: the reply that reported this hook live was stopped on both
    'When I fed it a "Yes, done. Open items waiting on you" reply, it blocked it.',
    'If a reply says something like "waiting on you", "you\'ll need to run" or "done, open items for you" '
    "without one of those reasons, it gets stopped once.",
    "You called it “waiting on you” when it was machine work.",
]

QUOTED_BUT_ASSERTED = [
    'The "export" step is waiting on you.',
    'Done with the "cleanup"; open items waiting on you: the register.',
]


@pytest.mark.parametrize("reply", QUOTED_BUT_ASSERTED)
def test_a_quote_elsewhere_in_the_sentence_does_not_hide_the_hand_back(reply):
    assert guard.decide_text(reply)[0] == 2, reply


@pytest.mark.parametrize("reply", FIRE)
def test_a_hand_back_of_machine_work_is_stopped(reply):
    code, msg = guard.decide_text(reply)
    assert code == 2, reply
    assert "Machine work belongs to the session" in msg and "not done" in msg


@pytest.mark.parametrize("reply", ALLOW)
def test_a_task_that_is_his_or_no_task_is_allowed(reply):
    assert guard.decide_text(reply) == (0, ""), reply


def test_an_empty_reply_is_allowed():
    assert guard.decide_text("") == (0, "")
    assert guard.decide_text(None) == (0, "")


# ---- the chain: the commit guard's main runs it, once, fail-open --------------------------------------------

def _user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def _asst(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def _run(tmp_path, records, active=False, hook=None):
    tp = tmp_path / "t.jsonl"
    tp.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    payload = json.dumps({"transcript_path": str(tp), "stop_hook_active": active})
    return subprocess.run([sys.executable, str(hook or HOOKS / "stop_commit_claim_guard.py")], input=payload,
                          capture_output=True, text=True)


def test_the_commit_guard_runs_the_hand_back_check(tmp_path):
    p = _run(tmp_path, [_user("are you done?"), _asst("Yes. Open items waiting on you: the register change.")])
    assert p.returncode == 2 and "hand-back" in p.stderr


def test_a_continuation_after_a_block_is_allowed(tmp_path):
    p = _run(tmp_path, [_user("are you done?"), _asst("Yes. Open items waiting on you.")], active=True)
    assert p.returncode == 0 and p.stderr == ""


def test_the_commit_check_speaks_first_and_alone(tmp_path):
    p = _run(tmp_path, [_user("status?"), _asst("The edits are uncommitted and waiting on you.")])
    assert p.returncode == 2 and "commit-state claim" in p.stderr and "hand-back" not in p.stderr


def test_a_clean_reply_passes_the_chain(tmp_path):
    p = _run(tmp_path, [_user("are you done?"), _asst("Yes. Suite green, pushed, auto-merge set; nothing waits on you.")])
    assert p.returncode == 0 and p.stderr == ""


def test_the_chain_fails_open_without_the_module(tmp_path):
    lone = tmp_path / "hooks" / "stop_commit_claim_guard.py"
    lone.parent.mkdir()
    lone.write_text((HOOKS / "stop_commit_claim_guard.py").read_text(encoding="utf-8"), encoding="utf-8")
    p = _run(tmp_path, [_user("are you done?"), _asst("Yes. Open items waiting on you.")], hook=lone)
    assert p.returncode == 0 and p.stderr == ""


def test_decide_is_unchanged_by_the_chain():
    """The commit check's pure core still answers only for commit state."""
    assert commit.decide([_user("x"), _asst("Open items waiting on you.")], False) == (0, "")
