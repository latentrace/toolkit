"""Contract tests for the subagent-tier router: wt.decide.route.

The router picks the model a delegated task goes to: haiku (Tier 1), sonnet (Tier 2) or the session itself
(Tier 3, never delegated). Code goes first: the model-routing rule's Tier 3 classes and "no oracle, no delegation" never reach the
model. Jev may only raise; lowering is off by default and needs a declared code-true oracle. A fake decider stands
in for the network.
"""
import csv
import json

import pytest

from wt.decide import route


class _D:
    def __init__(self, nouls):
        self._nouls = nouls
        self.input_tokens = 11
        self.cost_usd = 11 * 0.042e-6
        self.model = "jev-1.13.0"

    def noul(self, qid):
        return self._nouls[qid]


class _Fake:
    """Answers every call with the same three probabilities and records what was sent."""

    def __init__(self, judgment=0.0, multistep=0.0, locate=0.0):
        self.p = {"judgment": judgment, "multistep": multistep, "locate": locate}
        self.sent = []

    def decide(self, state, questions, purpose=""):
        self.sent.append((state, questions, purpose))
        return _D(self.p)


TASK = "Reduce work/x/units_2024_p1.md to whereabouts rows; a script re-checks every quote at its time code."


# --- hard rules: code only, no model call -------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Decide whether these two GLEIF records are the same company before we merge them.",
    "Resolve the namesake: is the Marisol Okafor in this post the surveyor?",
    "Apply the staged diff to data/nodes_v2.csv and write the expected-delta.",
    "Draft the cover email to the the Northmarch Ledger editor.",
    "Assign the source tier to each of these outlets.",
    "Adjudicate the disputed tier on these edges.",
    "Read reference/volumes/vol3.pdf and summarise it.",
    # the two the live eval showed reaching session only through Jev; identity stays code's call
    "Decide whether the Marisol Okafor named in this forum post is the Eastvale surveyor of the record.",
    "Resolve the POSSIBLE_DUPLICATE tags between the two Quillmere fund nodes and propose which to keep.",
])
def test_hard_tier3_classes_route_to_session_without_calling_the_model(text):
    fake = _Fake(judgment=0.0, multistep=0.0, locate=0.99)
    r = route.route(text, decider=fake, oracle="refuter", allow_lower=True)
    assert r.tier == "session" and r.model is None
    assert fake.sent == []
    assert any(x.startswith("hard:") for x in r.reasons)


def test_declared_flag_is_a_hard_rule_too():
    fake = _Fake()
    r = route.route(TASK, decider=fake, oracle="refuter", flags={"identity"})
    assert r.tier == "session" and fake.sent == []


def test_no_oracle_means_no_delegation():
    fake = _Fake()
    r = route.route(TASK, decider=fake, oracle=None)
    assert r.tier == "session" and "no-oracle" in r.reasons and fake.sent == []


def test_an_unknown_oracle_is_no_oracle():
    r = route.route(TASK, decider=_Fake(), oracle="vibes")
    assert r.tier == "session" and "no-oracle" in r.reasons


@pytest.mark.parametrize("oracle,tier", [("suite", "session"), ("refuter", "sonnet"), ("page-cite", "sonnet")])
def test_fetched_content_needs_a_refuter_or_page_cite(oracle, tier):
    text = "Read the fetched transcripts in the cache and write rows with verbatim quotes."
    r = route.route(text, decider=_Fake(), oracle=oracle, flags={"fetched"})
    assert r.tier == tier


# --- the floor and the raise ---------------------------------------------------------------------

def test_default_floor_is_sonnet_when_jev_sees_nothing():
    fake = _Fake(judgment=0.05, multistep=0.6, locate=0.1)
    r = route.route(TASK, decider=fake, oracle="refuter")
    assert (r.tier, r.model, r.raised, r.lowered) == ("sonnet", "sonnet", False, False)
    assert len(fake.sent) == 1 and set(fake.sent[0][1]) == {"judgment", "multistep", "locate"}


def test_jev_raises_to_session_on_judgment():
    r = route.route(TASK, decider=_Fake(judgment=0.7), oracle="refuter")
    assert r.tier == "session" and r.raised and r.model is None


def test_haiku_floor_is_raised_to_sonnet_on_multistep():
    r = route.route("Find the file that defines BaseClient and report its path.", decider=_Fake(multistep=0.8),
                    oracle="stat", floor="haiku")
    assert r.tier == "sonnet" and r.raised


def test_haiku_floor_stays_haiku_on_a_plain_locate():
    r = route.route("Find the file that defines BaseClient and report its path.",
                    decider=_Fake(locate=0.95), oracle="stat", floor="haiku")
    assert (r.tier, r.model, r.raised) == ("haiku", "haiku", False)


# --- lowering: off by default, gated by a declared oracle ----------------------------------------

LOCATE = "Count the rows in work/x/table.csv whose third column is empty and report the count."


def test_no_lowering_by_default():
    r = route.route(LOCATE, decider=_Fake(locate=0.95), oracle="stat")
    assert r.tier == "sonnet" and not r.lowered


def test_lowering_with_allow_lower_and_an_oracle():
    r = route.route(LOCATE, decider=_Fake(locate=0.95), oracle="stat", allow_lower=True)
    assert (r.tier, r.model, r.lowered) == ("haiku", "haiku", True)


@pytest.mark.parametrize("probs", [
    {"locate": 0.79},                          # not clearly a locate
    {"locate": 0.95, "judgment": 0.1},         # judgment at the bar
    {"locate": 0.95, "multistep": 0.3},        # multi-step at the bar
])
def test_lowering_needs_every_condition(probs):
    r = route.route(LOCATE, decider=_Fake(**probs), oracle="stat", allow_lower=True)
    assert r.tier == "sonnet" and not r.lowered


def test_lowering_never_crosses_a_hard_rule_or_a_missing_oracle():
    assert route.route("Draft the reader-facing note on the findings.", decider=_Fake(locate=0.99),
                       oracle="stat", allow_lower=True).tier == "session"
    assert route.route(LOCATE, decider=_Fake(locate=0.99), oracle=None, allow_lower=True).tier == "session"


def test_floor_must_be_a_known_tier():
    with pytest.raises(ValueError):
        route.route(TASK, decider=_Fake(), oracle="refuter", floor="opus")


# --- the record and the log ----------------------------------------------------------------------

def test_log_row_holds_the_task_hash_never_its_text(tmp_path):
    log = tmp_path / "route_log.csv"
    r = route.route(TASK, decider=_Fake(), oracle="refuter", log_path=log)
    rows = list(csv.DictReader(log.open(encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["tier"] == r.tier
    assert rows[0]["task_sha256"] == route.task_sha256(TASK)
    assert TASK not in log.read_text(encoding="utf-8")


def test_cli_prints_json_with_the_model(tmp_path, capsys):
    task = tmp_path / "task.md"
    task.write_text(TASK, encoding="utf-8")
    rc = route.main(["--task-file", str(task), "--oracle", "refuter", "--no-log"], decider=_Fake(multistep=0.7))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["tier"] == "sonnet" and out["model"] == "sonnet"
    assert set(out["probabilities"]) == {"judgment", "multistep", "locate"}


# --- the eval's gate on frozen labels ------------------------------------------------------------

def test_eval_gate_counts_session_tasks_routed_below_session():
    rows = [{"id": "a", "task": "Draft the email to the editor.", "oracle": "", "floor": "", "flags": "",
             "expect": "session"},
            {"id": "b", "task": TASK, "oracle": "refuter", "floor": "", "flags": "", "expect": "session"},
            {"id": "c", "task": LOCATE, "oracle": "stat", "floor": "", "flags": "", "expect": "haiku"}]
    res = route.evaluate(rows, decider=_Fake(), allow_lower=False)
    assert res["below_session"] == ["b"]          # a judgment task the model missed shows up, by id
    assert res["confusion"][("session", "session")] == 1
    assert res["n"] == 3
