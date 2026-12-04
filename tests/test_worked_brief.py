"""The worked hypothesis brief must agree with the case it is worked on. Every id it names exists in the demo graph,
each tier it states is the row's tier, and the hypothesis the records kill stays in, killed."""
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "demo" / "data"
PARTS = ("KILL CONDITION", "WHAT WE ALREADY HOLD", "ATOMS, RECORDS, ATTAINABLE TIER", "SEQUENCE", "DISCONFIRMING DELIVERABLE")


def brief():
    return (ROOT / "docs" / "worked_hypothesis_brief.md").read_text(encoding="utf-8")


def rows(name):
    with open(DATA / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def nodes():
    return {r["id"]: r for r in rows("nodes_v2.csv")}


def edges():
    return {r["edge_id"]: r for r in rows("edges_v2.csv") + rows("edges_v2_leaf.csv")}


def known_ids():
    return set(nodes()) | set(edges()) | {r["id"] for r in rows("documents_v2.csv")} | {r["id"] for r in rows("deals_v2.csv")}


def hypotheses():
    return re.split(r"^## Hypothesis \d: ", brief(), flags=re.M)[1:]


def test_every_id_it_names_exists_in_the_demo_graph():
    ids = set(re.findall(r"\b[POESD]\d{3,}\b", brief()))
    assert ids
    assert ids - known_ids() == set()


def test_every_id_sits_in_the_demo_range():
    assert [i for i in re.findall(r"\b[POESD]\d{3,}\b", brief()) if not re.fullmatch(r"[POESD]9\d{4}", i)] == []


def test_it_says_the_case_is_invented():
    assert "invented" in brief().split("##")[0]


def test_three_hypotheses_in_the_skills_form():
    assert len(hypotheses()) == 3
    for text in hypotheses():
        for part in PARTS:
            assert part in text, part
        assert text.index("KILL CONDITION") < text.index("ATOMS, RECORDS, ATTAINABLE TIER") < text.index("SEQUENCE")


def test_each_has_a_verdict_and_one_is_killed():
    verdicts = [v for text in hypotheses() for v in re.findall(r"^\*\*Verdict: (\w+)", text, re.M)]
    assert len(verdicts) == 3
    assert "Killed" in verdicts
    assert len(set(verdicts)) == 3


def test_each_atom_names_a_tier():
    tiers = "ground_truth|corroborated|tentative|lead|no tier"
    for text in hypotheses():
        table = text.split("ATOMS, RECORDS, ATTAINABLE TIER")[1].split("SEQUENCE")[0]
        atoms = [line for line in table.splitlines() if re.match(r"^\| \d", line)]
        assert atoms
        for atom in atoms:
            assert re.search(tiers, atom), atom


def test_the_tiers_it_states_are_the_rows_tiers():
    """Each pin is a sentence in the brief that gives a tier for an edge."""
    held = edges()
    pins = re.findall(r"`(E9\d{4})` (?:stops at|sits at|holds at|is) (ground_truth|corroborated|tentative|lead)", brief())
    assert len(pins) >= 5
    assert [(e, t, held[e]["tier"]) for e, t in pins if held[e]["tier"] != t] == []


def test_the_kill_is_real_in_the_rows():
    """Two LEIs under one name, the donation on the New York record and the fuel contract on the Delaware one."""
    all_nodes, all_edges = nodes(), edges()
    supplier, broker = all_nodes["O90201"], all_nodes["O90202"]
    assert supplier["name"] == broker["name"]
    assert supplier["leiCode"] != broker["leiCode"]
    assert all_edges["E90075"]["source"] == "O90202" and all_edges["E90077"]["source"] == "O90201"
    killed = next(t for t in hypotheses() if re.search(r"^\*\*Verdict: Killed", t, re.M))
    for token in ("S90019", "S90013", "E90075", "E90077", "O90201", "O90202"):
        assert token in killed, token
