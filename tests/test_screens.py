"""Screens (wt.screens): the registry's rules, the three registered screens' SQL against the
frozen small canary and a synthetic canon, and the runner's artifacts. Never live canon; the live registry CSV is read because it is a ledger the screens stand on.
"""
import csv
from pathlib import Path

import pytest

from wt.screens import registry as R
from wt.screens import run as RUN
from wt.sqlite_export import build as sx

_ROOT = Path(__file__).resolve().parents[1]
FIX = _ROOT / "tests" / "fixtures" / "canary_small"

NODE_COLS = ["id", "name", "schema", "subtype_legacy", "classification", "status", "tier",
             "canonical_node_id", "alias", "notes"]
EDGE_COLS = ["edge_id", "source", "target", "relationship_canonical", "tier", "source_ids",
             "extraction_method", "notes"]
DOC_COLS = ["id", "name", "doc_type", "sourceUrl", "tier", "notes"]
DEAL_COLS = ["id", "name", "tier", "notes"]


def _csv(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])


def synthetic_canon(d):
    """A person with a public position who holds a fund that contracts with a public body, a
    ground_truth edge resting on a news article, and an edge with no source and no marker."""
    _csv(d / "nodes.csv", NODE_COLS, [
        dict(id="P1", name="Pat Official", schema="Person"),
        dict(id="O1", name="War Department", schema="Organization", classification="gov_entity"),
        dict(id="O2", name="Acme Fund LP", schema="Organization", classification="pe_fund"),
        dict(id="O3", name="Acme Shells Inc", schema="Organization", classification="contractor"),
        dict(id="S9", name="Acme Fund LP interest", schema="Security"),
        dict(id="O4", name="Quiet Corp", schema="Organization"),
    ])
    _csv(d / "edges_core.csv", EDGE_COLS, [
        dict(edge_id="E1", source="P1", target="O1", relationship_canonical="HOLDS_POSITION", tier="ground_truth", source_ids="D1", extraction_method="manual"),
        dict(edge_id="E2", source="P1", target="S9", relationship_canonical="HOLDS_ASSET", tier="lead", source_ids="D1", extraction_method="oge_parser"),
        dict(edge_id="E3", source="O3", target="O1", relationship_canonical="CONTRACTED_WITH", tier="corroborated", source_ids="D2", extraction_method="manual"),
        dict(edge_id="E4", source="P1", target="O4", relationship_canonical="ADVOCATED_FOR", tier="ground_truth", source_ids="D2", extraction_method="manual"),
        dict(edge_id="E5", source="P1", target="O4", relationship_canonical="RELATED_TO", tier="lead", source_ids="", extraction_method="web_research"),
        dict(edge_id="E6", source="O2", target="O3", relationship_canonical="PORTFOLIO_COMPANY_OF", tier="lead", source_ids="", extraction_method="derived"),
        dict(edge_id="E7", source="P1", target="O1", relationship_canonical="DEFENDANT", tier="ground_truth", source_ids="CL:123", extraction_method="courtlistener_api"),
    ])
    _csv(d / "edges_leaf.csv", EDGE_COLS, [
        dict(edge_id="L1", source="S9", target="O2", relationship_canonical="UNDERLYING_ASSET_OF", tier="lead", source_ids="D1", extraction_method="oge_parser"),
        dict(edge_id="L2", source="O2", target="O3", relationship_canonical="UNDERLYING_ASSET_OF", tier="lead", source_ids="D1", extraction_method="oge_parser"),
    ])
    _csv(d / "documents.csv", DOC_COLS, [
        dict(id="D1", name="OGE 278e", doc_type="official_filing", sourceUrl="https://example.gov/278e", tier="ground_truth"),
        dict(id="D2", name="A news story", doc_type="news_article", sourceUrl="https://example.org/story", tier="corroborated"),
    ])
    _csv(d / "deals.csv", DEAL_COLS, [])
    return d


@pytest.fixture(scope="module")
def canary_db(tmp_path_factory):
    out = tmp_path_factory.mktemp("sc") / "canary.db"
    sx.build(out, canon_dir=FIX)
    return out


@pytest.fixture(scope="module")
def synthetic_db(tmp_path_factory):
    d = synthetic_canon(tmp_path_factory.mktemp("syn"))
    out = d / "syn.db"
    sx.build(out, canon_dir=d)
    return out


def _run_sql(db, name):
    con = sx.connect_ro(db)
    try:
        cols, rows = RUN.execute(con, R.sql_text({"sql_path": f"inputs/screens/{name}.sql"}, root=_ROOT))
    finally:
        con.close()
    return cols, [dict(zip(cols, r)) for r in rows]


# ------------------------------------------------------------------ the registry

def test_the_live_registry_validates():
    header, rows = R.load()
    assert R.validate(header, rows) == []
    assert {r["name"] for r in rows} >= {"asset-held-while-deciding", "secondary-only-ties", "tier-outranks-record"}
    assert all(r["baseline"].strip() for r in rows)


def _row(**kw):
    r = {"name": "a-screen", "contrast_type": "absence", "grain": "actor", "status": "live",
         "baseline": "what expected means, in one line", "sql_path": "inputs/screens/secondary-only-ties.sql",
         "catalogue_row": "canon", "derived_table": "", "registered": "2026-10-03", "notes": ""}
    r.update(kw)
    return r


def test_registry_vocabularies_are_closed_and_a_baseline_is_required():
    for field in ("contrast_type", "grain", "status"):
        assert any(field in p for p in R.validate(R.FIELDS, [_row(**{field: "maybe"})], root=_ROOT))
    assert ["a-screen: no baseline, not a screen"] == R.validate(R.FIELDS, [_row(baseline=" ")], root=_ROOT)
    assert any("backlog screen names" in p for p in R.validate(R.FIELDS, [_row(status="backlog")], root=_ROOT))
    assert any("catalogue_row" in p for p in R.validate(R.FIELDS, [_row(catalogue_row="somewhere")], root=_ROOT))
    assert R.validate(R.FIELDS, [_row(catalogue_row="INFL-03")], root=_ROOT) == []


def test_sql_must_exist_and_be_one_read_only_statement(tmp_path):
    assert any("is not a file" in p for p in R.validate(R.FIELDS, [_row(sql_path="inputs/screens/nope.sql")], root=_ROOT))
    (tmp_path / "inputs" / "screens").mkdir(parents=True)
    bad = tmp_path / "inputs" / "screens" / "bad.sql"
    bad.write_text("DELETE FROM nodes", encoding="utf-8")
    assert any("not one read-only SELECT" in p for p in R.validate(R.FIELDS, [_row(sql_path="inputs/screens/bad.sql")], root=tmp_path))
    bad.write_text("SELECT 1; DROP TABLE nodes", encoding="utf-8")
    assert any("not one read-only SELECT" in p for p in R.validate(R.FIELDS, [_row(sql_path="inputs/screens/bad.sql")], root=tmp_path))
    assert R.is_read_only_select("-- a comment\nWITH x AS (SELECT 1) SELECT * FROM x;")
    assert not R.is_read_only_select("PRAGMA writable_schema = 1")
    assert not R.is_read_only_select("")


# ------------------------------------------------------------------ the three screens

def test_every_live_screen_runs_on_the_canary_and_returns_a_score_column(canary_db):
    header, rows = R.load()
    for r in rows:
        if r["status"] != "live":
            continue
        cols, _ = _run_sql(canary_db, r["name"])
        assert "score" in cols, r["name"]


def test_asset_screen_finds_the_planted_chain_through_the_leaf_layer(synthetic_db):
    cols, rows = _run_sql(synthetic_db, "asset-held-while-deciding")
    assert len(rows) == 1
    hit = rows[0]
    assert hit["person_id"] == "P1" and hit["score"] == 1 and hit["same_body"] == 1
    assert "Acme Shells Inc" in hit["organizations"] and "E3" in hit["contract_edges"]


def test_secondary_only_ties_scores_the_canary_subject_with_a_news_only_tie(canary_db):
    cols, rows = _run_sql(canary_db, "secondary-only-ties")
    p001 = next(r for r in rows if r["subject_id"] == "P90001")
    assert p001["score"] == 4          # four of the chair's ties rest on press, trade or a letter and nothing else
    assert p001["ties"] >= 5 and 0 < p001["share"] < 1
    assert 0 <= p001["corpus_share"] <= 1


def test_tier_screen_flags_the_two_planted_breaches_and_treats_a_docket_as_primary(synthetic_db):
    cols, rows = _run_sql(synthetic_db, "tier-outranks-record")
    by_edge = {r["edge_id"]: r for r in rows}
    assert set(by_edge) == {"E4", "E5"}
    assert by_edge["E4"]["reason"] == "ground_truth with no primary record cited"
    assert by_edge["E5"]["reason"] == "no source_ids and no derivation marker"
    assert all(r["score"] == 1 for r in rows)


def test_tier_screen_finds_the_canarys_one_real_candidate(canary_db):
    # One edge sits at ground_truth on a single press report and two cite no record: the true candidates
    # the demo graph carries, and the screen's known-answer probe.
    cols, rows = _run_sql(canary_db, "tier-outranks-record")
    assert [r["edge_id"] for r in rows] == ["E90082", "E90019", "E90059"]
    assert rows[0]["reason"] == "ground_truth with no primary record cited"


# ------------------------------------------------------------------ the runner

def test_runner_writes_the_shortlist_and_logs_the_run(synthetic_db, tmp_path):
    root = tmp_path / "root"
    (root / "inputs" / "screens").mkdir(parents=True)
    for src in (_ROOT / "inputs" / "screens").iterdir():
        if src.name != "runs.csv":
            (root / "inputs" / "screens" / src.name).write_bytes(src.read_bytes())
    lines = []
    rc = RUN.run("asset-held-while-deciding", db=synthetic_db, root=root, shortlists=root / "work" / "screens",
                 out=lines.append)
    assert rc == 0, lines
    runs = R.load_runs(root / "inputs" / "screens" / "runs.csv")
    assert len(runs) == 1 and runs[0]["screen"] == "asset-held-while-deciding" and runs[0]["n_candidates"] == "1"
    assert len(runs[0]["canon_fingerprint"]) == 12
    shortlist = root / runs[0]["shortlist_path"]
    assert shortlist.exists()
    got = list(csv.DictReader(open(shortlist, encoding="utf-8", newline="")))
    assert got[0]["person"] == "Pat Official"
    assert any("0 earlier run(s)" in ln for ln in lines)
    rc = RUN.run("asset-held-while-deciding", db=synthetic_db, root=root, shortlists=root / "work" / "screens",
                 out=lines.append)
    assert rc == 0 and len(R.load_runs(root / "inputs" / "screens" / "runs.csv")) == 2
    assert any("1 earlier run(s)" in ln for ln in lines)


def test_runner_refuses_unknown_and_backlog_screens(synthetic_db, tmp_path):
    root = tmp_path / "root"
    (root / "inputs" / "screens").mkdir(parents=True)
    (root / "inputs" / "screens" / "x.sql").write_text("SELECT 1 AS score", encoding="utf-8")
    with open(root / "inputs" / "screens" / "screens.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=R.FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerow(_row(name="waiting", status="backlog", derived_table="derived_x", sql_path="inputs/screens/x.sql"))
    lines = []
    assert RUN.run("nope", db=synthetic_db, root=root, shortlists=root / "work", out=lines.append) == 3
    assert RUN.run("waiting", db=synthetic_db, root=root, shortlists=root / "work", out=lines.append) == 3
    assert not (root / "inputs" / "screens" / "runs.csv").exists()


def test_runner_requires_a_score_column(synthetic_db, tmp_path):
    root = tmp_path / "root"
    (root / "inputs" / "screens").mkdir(parents=True)
    (root / "inputs" / "screens" / "x.sql").write_text("SELECT name FROM nodes", encoding="utf-8")
    with open(root / "inputs" / "screens" / "screens.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=R.FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerow(_row(name="no-score", sql_path="inputs/screens/x.sql"))
    lines = []
    assert RUN.run("no-score", db=synthetic_db, root=root, shortlists=root / "work", out=lines.append) == 2


# ---------------------------------------------------------------- the run row's shortlist_path (2026-10-05)

def test_shortlist_path_is_written_in_posix_form_on_every_os():
    from pathlib import PurePosixPath, PureWindowsPath
    win_root = PureWindowsPath(r"C:" r"\Users\x\Toolkit")
    win_short = win_root / "work" / "screens" / "s" / "s-20261004T220236Z" / "shortlist.csv"
    # a Windows run logs work\screens\...\shortlist.csv; the log is read on POSIX too
    assert RUN.shortlist_rel(win_short, win_root) == "work/screens/s/s-20261004T220236Z/shortlist.csv"
    posix_root = PurePosixPath("/home/user/toolkit")
    assert RUN.shortlist_rel(posix_root / "work" / "screens" / "s" / "r" / "shortlist.csv", posix_root) == "work/screens/s/r/shortlist.csv"
    # a shortlist outside the root keeps its own path, still POSIX
    assert RUN.shortlist_rel(PureWindowsPath(r"D:" r"\elsewhere\shortlist.csv"), win_root) == "D:" "/elsewhere/shortlist.csv"
    assert "\\" not in RUN.shortlist_rel(win_short, win_root)


# ---------------------------------------------------------------- the fingerprint and the shortlist flag

def _fingerprint(db):
    con = sx.connect_ro(db)
    try:
        return RUN.canon_fingerprint(con)
    finally:
        con.close()


def _inputs_with_runs(d, n_runs):
    (d / "screens").mkdir(parents=True)
    with open(d / "screens" / "runs.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(R.RUN_FIELDS)
        for i in range(n_runs):
            w.writerow([f"r{i}", "s", "2026-10-05T00:00:00Z", "x", "1", "p", "{}", ""])
    return d


def test_canon_fingerprint_moves_with_canon_and_never_with_the_desk_ledgers(tmp_path):
    # the fingerprint hashed the ledgers' build_log rows too, so a
    # logged run changed the fingerprint of the next one on the same canon
    canon = tmp_path / "canon"
    canon.mkdir()
    synthetic_canon(canon)
    bare, one_run, two_runs = tmp_path / "bare.db", tmp_path / "one.db", tmp_path / "two.db"
    sx.build(bare, canon_dir=canon)
    sx.build(one_run, canon_dir=canon, inputs_dir=_inputs_with_runs(tmp_path / "in1", 1))
    sx.build(two_runs, canon_dir=canon, inputs_dir=_inputs_with_runs(tmp_path / "in2", 2))
    assert _fingerprint(bare) == _fingerprint(one_run) == _fingerprint(two_runs)
    with open(canon / "nodes.csv", "a", encoding="utf-8", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerow(["O9", "A new node", "Organization"])
    moved = tmp_path / "moved.db"
    sx.build(moved, canon_dir=canon, inputs_dir=tmp_path / "in1")
    assert _fingerprint(moved) != _fingerprint(one_run)


def test_cli_takes_a_shortlist_directory_and_a_dry_run_logs_nothing(synthetic_db, tmp_path, capsys):
    before = R.RUNS_PATH.read_bytes() if R.RUNS_PATH.exists() else None
    out_dir = tmp_path / "shortlists"
    rc = RUN.main(["asset-held-while-deciding", "--db", str(synthetic_db), "--shortlists", str(out_dir), "--no-log"])
    assert rc == 0, capsys.readouterr().out
    assert len(list((out_dir / "asset-held-while-deciding").glob("*/shortlist.csv"))) == 1
    assert (R.RUNS_PATH.read_bytes() if R.RUNS_PATH.exists() else None) == before
