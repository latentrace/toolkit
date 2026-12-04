"""The demo case's question file runs on the demo graph, and each verdict is pinned.

inputs/questions/harbor-street.csv holds the worked brief's three hypotheses as questions. One answers with rows, one
stops at a model gap, and one answers with nothing, which is the kill. The worked brief prints the runner's table, and
the table it prints is the table the runner writes. Its link kinds pass the scoping gate."""
import csv
import subprocess
import sys
from pathlib import Path

from wt import questions as wq

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "demo" / "data"
QUESTIONS = ROOT / "inputs" / "questions"
BRIEF = ROOT / "docs" / "worked_hypothesis_brief.md"
NAME = "harbor-street"
TOOLS = Path(wq.__file__).resolve().parents[2] / "tools"


def run():
    return {v.qid: v for v in wq.run(NAME, canon_dir=DATA, questions_dir=QUESTIONS)}


def rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_one_question_for_each_hypothesis_of_the_brief():
    questions = rows(QUESTIONS / f"{NAME}.csv")
    assert [q["id"] for q in questions] == ["H1", "H2", "H3"]
    text = BRIEF.read_text(encoding="utf-8")
    for q in questions:
        assert q["status"] == "active"
        assert q["source"] == f"docs/worked_hypothesis_brief.md Hypothesis {q['id'][1]}"
        assert f"## Hypothesis {q['id'][1]}: " in text
        assert q["query"] in wq.GENERIC, "the demo case binds generic queries only"


def test_every_set_member_is_a_node_of_the_demo_graph_under_its_own_name():
    nodes = {r["id"]: r for r in rows(DATA / "nodes_v2.csv")}
    sets = rows(QUESTIONS / f"{NAME}-sets.csv")
    assert {s["set"] for s in sets} == {"winner", "sponsor", "campaign"}
    for s in sets:
        assert s["status"] == "held"
        assert nodes[s["node_id"]]["name"] == s["name"]


def test_h1_answers_with_the_chairs_two_holdings():
    v = run()["H1"]
    assert v.head() == "answers: 2 rows"
    assert [(r["holder"], r["set"], r["vehicle"], r["verb"], r["edge_id"], r["tier"]) for r in v.rows] == [
        ("P90001", "sponsor", "O90101", "HOLDS_INTEREST_IN", "E90004", "ground_truth"),
        ("P90001", "winner", "O90003", "HOLDS_INTEREST_IN", "E90008", "corroborated"),
    ]


def test_h2_stops_at_the_model_gap_and_runs_no_query():
    v = run()["H2"]
    assert v.head() == "cannot answer: missing property (the subject of the meeting)"
    assert v.rows == []
    edges = rows(DATA / "edges_v2.csv")
    assert any(e["relationship_canonical"] == "MET_WITH" for e in edges), "the meeting itself is held"


def test_h3_answers_with_nothing_and_each_company_keeps_its_own_edge():
    v = run()["H3"]
    assert v.head() == "answers: 0 rows"
    edges = {e["edge_id"]: e for e in rows(DATA / "edges_v2.csv")}
    gift, contract = edges["E90075"], edges["E90077"]
    assert (gift["relationship_canonical"], gift["target"]) == ("DONATED_TO", "O90206")
    assert (contract["relationship_canonical"], contract["target"]) == ("CONTRACTED_WITH", "O90004")
    assert gift["source"] != contract["source"], "one node at both ends would be a shared company"


def test_h3_would_answer_if_one_company_stood_at_both_ends(tmp_path):
    """The zero is the query's, not an empty reach: move the contract to the donor's node and the query returns it."""
    for name in ("nodes_v2.csv", "edges_v2_leaf.csv", "documents_v2.csv", "deals_v2.csv"):
        (tmp_path / name).write_bytes((DATA / name).read_bytes())
    text = (DATA / "edges_v2.csv").read_text(encoding="utf-8")
    assert text.count("E90077,O90201,") == 1
    (tmp_path / "edges_v2.csv").write_text(text.replace("E90077,O90201,", "E90077,O90202,"), encoding="utf-8",
                                           newline="")
    v = {v.qid: v for v in wq.run(NAME, canon_dir=tmp_path, questions_dir=QUESTIONS)}["H3"]
    assert {(r["holder"], r["set"], r["edge_id"]) for r in v.rows} == {("O90202", "campaign", "E90075"),
                                                                        ("O90202", "winner", "E90077")}


def test_h3_wants_the_gift_into_the_campaign_and_the_contract_into_the_winner(tmp_path):
    """A company that contracts with the winner and gives to the sponsor's fund reaches two sets and gives nothing to
    the campaign, so it is no answer."""
    for name in ("nodes_v2.csv", "edges_v2_leaf.csv", "documents_v2.csv", "deals_v2.csv"):
        (tmp_path / name).write_bytes((DATA / name).read_bytes())
    text = (DATA / "edges_v2.csv").read_text(encoding="utf-8")
    assert text.count("E90077,O90201,") == 1 and text.count("E90075,O90202,O90206,") == 1
    text = text.replace("E90077,O90201,", "E90077,O90202,").replace("E90075,O90202,O90206,", "E90075,O90202,O90101,")
    (tmp_path / "edges_v2.csv").write_text(text, encoding="utf-8", newline="")
    v = {v.qid: v for v in wq.run(NAME, canon_dir=tmp_path, questions_dir=QUESTIONS)}["H3"]
    assert v.head() == "answers: 0 rows"


def test_the_brief_prints_the_table_the_runner_writes():
    table = wq.render(list(run().values()), fmt="md")
    assert table in BRIEF.read_text(encoding="utf-8")


def test_the_command_the_brief_gives_runs():
    out = subprocess.run([sys.executable, str(TOOLS / "questions.py"), "run", "--investigation", NAME, "--canon",
                          str(DATA), "--questions-dir", str(QUESTIONS), "--format", "md"],
                         capture_output=True, text=True, check=True).stdout
    assert out == wq.render(list(run().values()), fmt="md")
    assert f"tools/questions.py run --investigation {NAME} --canon demo/data --format md" in BRIEF.read_text(
        encoding="utf-8")


def test_the_briefs_link_kinds_pass_the_scoping_gate():
    out = subprocess.run([sys.executable, str(TOOLS / "scope_ontology_gate.py"), str(BRIEF)], capture_output=True,
                         text=True)
    assert out.returncode == 0, out.stdout
