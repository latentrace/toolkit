"""The dated-facts layer of the projection and the two screens that read it: every form canon writes a date in, one row per dated cell with the unread ones
kept, a fact given to both of its endpoints, and the interval and the burst against planted
answers and near misses. Synthetic canon only.
"""
import csv
from pathlib import Path

import pytest

from wt.screens import registry as R
from wt.screens import run as RUN
from wt.sqlite_export import build as sx
from wt.sqlite_export import dates

_ROOT = Path(__file__).resolve().parents[1]

NODE_COLS = ["id", "name", "schema", "classification", "incorporationDate", "status", "tier",
             "canonical_node_id", "alias", "notes"]
EDGE_COLS = ["edge_id", "source", "target", "relationship_canonical", "tier", "source_ids",
             "startDate", "endDate", "extraction_method", "notes"]
DOC_COLS = ["id", "name", "doc_type", "sourceUrl", "tier", "notes"]
DEAL_COLS = ["id", "name", "date", "tier", "notes"]


def _csv(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])


def _build(d, nodes, edges, leaf=(), deals=()):
    _csv(d / "nodes.csv", NODE_COLS, nodes)
    _csv(d / "edges_core.csv", EDGE_COLS, edges)
    _csv(d / "edges_leaf.csv", EDGE_COLS, list(leaf))
    _csv(d / "documents.csv", DOC_COLS, [])
    _csv(d / "deals.csv", DEAL_COLS, list(deals))
    out = d / "canon.db"
    sx.build(out, canon_dir=d)
    return out


def _run_sql(db, name):
    con = sx.connect_ro(db)
    try:
        cols, rows = RUN.execute(con, R.sql_text({"sql_path": f"inputs/screens/{name}.sql"}, root=_ROOT))
    finally:
        con.close()
    return cols, [dict(zip(cols, r)) for r in rows]


# ------------------------------------------------------------------ the date reader

@pytest.mark.parametrize("raw, want", [
    ("2025-09-28", ("2025-09-28", "day")),
    ("2019-08", ("2019-08-01", "month")),
    ("2016", ("2016-01-01", "year")),
    ("4/28/2023", ("2023-04-28", "day")),      # 318 core startDates are written this way
    ("01/23/2025", ("2025-01-23", "day")),
    ("2/16/23", ("2023-02-16", "day")),
    ("1/2022", ("2022-01-01", "month")),
    (" 2025-09-28 ", ("2025-09-28", "day")),
    ("2021-2024", ("", "unread")),             # a range names no one date
    ("1990s", ("", "unread")),
    ("2023+2024", ("", "unread")),
    ("2025-02-30", ("", "unread")),            # not a calendar day
    ("13/02/2025", ("", "unread")),            # never guessed as day-first
    ("spring 2024", ("", "unread")),
])
def test_parse_reads_every_form_canon_writes_and_keeps_what_it_cannot(raw, want):
    assert dates.parse(raw) == want


def test_a_blank_date_is_no_fact():
    assert dates.parse("") is None and dates.parse("   ") is None and dates.parse(None) is None


# ------------------------------------------------------------------ the table and the view

@pytest.fixture(scope="module")
def facts_db(tmp_path_factory):
    d = tmp_path_factory.mktemp("facts")
    return _build(d, nodes=[
        dict(id="P1", name="Pat Person", schema="Person"),
        dict(id="O1", name="First Co", schema="Organization", incorporationDate="2020-03-04"),
        dict(id="O2", name="Second Co", schema="Organization"),
        dict(id="EV1", name="A dinner", schema="Event", incorporationDate="2024-05-17"),
    ], edges=[
        dict(edge_id="E1", source="P1", target="O1", relationship_canonical="OWNS", tier="tentative",
             source_ids="S1;S2", startDate="4/28/2023", endDate="2026-01-10"),
        dict(edge_id="E2", source="P1", target="O2", relationship_canonical="HELD_POSITION_AT", startDate="2021-2024"),
        dict(edge_id="E3", source="P1", target="O2", relationship_canonical="RELATED_TO"),
        dict(edge_id="E4", source="P1", target="D1", relationship_canonical="PARTICIPATED_IN", startDate="2019-08"),
    ], leaf=[
        dict(edge_id="L1", source="O1", target="O2", relationship_canonical="UNDERLYING_ASSET_OF", startDate="2018"),
    ], deals=[dict(id="D1", name="A deal", date="2019-08-15")])


def _q(db, sql, *a):
    con = sx.connect_ro(db)
    try:
        return con.execute(sql, a).fetchall()
    finally:
        con.close()


def test_dated_facts_holds_one_row_per_dated_cell(facts_db):
    rows = _q(facts_db, "SELECT fact_id, day, grain, raw, kind, verb, subject_id, object_id, ref_table, ref_id, "
                        "tier, source_ids FROM dated_facts ORDER BY fact_id")
    by_id = {r[0]: r for r in rows}
    # E1 start and end, E2 start (unread), E4 start, L1 start, O1 and EV1 node dates, D1 deal date; E3 has no date
    assert set(by_id) == {"edges_core:E1:start", "edges_core:E1:end", "edges_core:E2:start", "edges_core:E4:start",
                          "edges_leaf:L1:start", "nodes:O1:node_date", "nodes:EV1:node_date", "deals:D1:deal_date"}
    assert by_id["edges_core:E1:start"] == ("edges_core:E1:start", "2023-04-28", "day", "4/28/2023", "start", "OWNS",
                                            "P1", "O1", "edges_core", "E1", "tentative", "S1;S2")
    assert by_id["edges_core:E1:end"][1:5] == ("2026-01-10", "day", "2026-01-10", "end")
    assert by_id["edges_core:E4:start"][1:3] == ("2019-08-01", "month")
    assert by_id["edges_leaf:L1:start"][1:3] == ("2018-01-01", "year")
    assert by_id["nodes:O1:node_date"][4:8] == ("node_date", "INCORPORATED", "O1", "")
    assert by_id["nodes:EV1:node_date"][5] == "EVENT_DATE"
    assert by_id["deals:D1:deal_date"][4:7] == ("deal_date", "DEAL", "D1")


def test_a_date_it_cannot_read_stays_in_the_table_as_unread(facts_db):
    # a count over dated facts can say how many dates it could not read; none is dropped in silence
    assert _q(facts_db, "SELECT raw, day, grain FROM dated_facts WHERE grain = 'unread'") == [("2021-2024", "", "unread")]
    assert sx.dated_summary(sx.connect_ro(facts_db)) == {"facts": 8, "unread": 1}


def test_node_timeline_gives_a_fact_to_both_of_its_endpoints(facts_db):
    rows = _q(facts_db, "SELECT node_id, other_id, side, fact_id FROM node_timeline WHERE ref_id = 'E1' AND kind = 'start' "
                        "ORDER BY node_id")
    assert rows == [("O1", "P1", "object", "edges_core:E1:start"), ("P1", "O1", "subject", "edges_core:E1:start")]
    # a node's own date has one endpoint
    assert _q(facts_db, "SELECT node_id, side FROM node_timeline WHERE ref_id = 'O1' AND kind = 'node_date'") == [("O1", "subject")]


def test_the_projection_still_reconciles_and_the_schema_lists_the_new_table_and_view(facts_db):
    con = sx.connect_ro(facts_db)
    try:
        assert sx.reconcile(con, sx.sources(Path(facts_db).parent)) == []
        sch = sx.schema(con)
    finally:
        con.close()
    assert sch["dated_facts"]["rows"] == 8 and "node_timeline" in sch
    assert sch["node_timeline"]["columns"][:3] == ["node_id", "other_id", "side"]


# ------------------------------------------------------------------ the interval

@pytest.fixture(scope="module")
def interval_db(tmp_path_factory):
    """The shape of the record that named the pattern: a person's company files a change of
    terms, recorded as a dated ownership edge, 24 days before a body appoints that person. Beside
    it: the same act registered on the appointment day, a gift by a company the person owns ten
    days before a pardon, and the near misses (outside the window, a year-only date, no tie
    between the two acts, an act and a public act by unrelated people)."""
    d = tmp_path_factory.mktemp("interval")
    own = "OWNS"
    return _build(d, nodes=[
        dict(id="PA", name="Ada Appointed", schema="Person"),
        dict(id="OA", name="Ada Haulage Ltd", schema="Organization"),
        dict(id="OB", name="Ada Freight Ltd", schema="Organization"),
        dict(id="FED", name="The Harbor Board", schema="Organization"),
        dict(id="PB", name="Ben Pardoned", schema="Person"),
        dict(id="OC", name="Ben Ventures LLC", schema="Organization"),
        dict(id="PAC", name="A Committee", schema="Organization"),
        dict(id="PRES", name="The President", schema="Person"),
        dict(id="PC", name="Cy Faraway", schema="Person"),
        dict(id="OD", name="Cy Co", schema="Organization"),
        dict(id="PD", name="Di Yearonly", schema="Person"),
        dict(id="OE", name="Di Co", schema="Organization"),
        dict(id="PE", name="Ed Unrelated", schema="Person"),
        dict(id="OF", name="Ed Co", schema="Organization"),
        dict(id="PX", name="Old Redirect", schema="Person", status="redirect", canonical_node_id="PA"),
        dict(id="PF", name="Fay Coowner", schema="Person"),
        dict(id="PG", name="Gus Founder", schema="Person"),
        dict(id="OG", name="Gus Newco LLC", schema="Organization", incorporationDate="2025-03-01"),
    ], edges=[
        # three kinds of row are one occasion or another
        # party's act; each is planted here and must stay out:
        # a post at a company the subject owns is no public act
        dict(edge_id="A4", source="PA", target="OA", relationship_canonical="HOLDS_POSITION", startDate="2023-04-09"),
        # a co-owner's stake in a company the subject owns is the co-owner's act
        dict(edge_id="F1", source="PF", target="OA", relationship_canonical=own, startDate="2023-04-19"),
        # a formation held both as an edge and as the node's own date is one act: one row, by the edge
        dict(edge_id="G1", source="OG", target="PG", relationship_canonical="INCORPORATED_BY", startDate="2025-03-01", source_ids="S6"),
        dict(edge_id="G2", source="FED", target="PG", relationship_canonical="APPOINTED", startDate="2025-03-21", source_ids="S7"),
        # PA: owner since 2001; terms changed 2023-04-04; a second company registered on the day itself
        dict(edge_id="A0", source="PA", target="OA", relationship_canonical=own, startDate="2001-03-02"),
        dict(edge_id="A1", source="PA", target="OA", relationship_canonical=own, startDate="2023-04-04", tier="tentative", source_ids="S1"),
        dict(edge_id="A2", source="PA", target="OB", relationship_canonical="HOLDS_INTEREST_IN", startDate="2023-04-28", source_ids="S2"),
        dict(edge_id="A3", source="FED", target="PA", relationship_canonical="APPOINTED", startDate="4/28/2023", tier="corroborated", source_ids="S3"),
        # PB: owns OC (undated); OC gives to a committee ten days before PB is pardoned
        dict(edge_id="B0", source="PB", target="OC", relationship_canonical=own),
        dict(edge_id="B1", source="OC", target="PAC", relationship_canonical="DONATED_TO", startDate="2023-06-15", source_ids="S4"),
        dict(edge_id="B2", source="PRES", target="PB", relationship_canonical="PARDONED", startDate="6/25/2023", source_ids="S5"),
        # PC: the private act is 200 days before the appointment
        dict(edge_id="C1", source="PC", target="OD", relationship_canonical=own, startDate="2024-01-01"),
        dict(edge_id="C2", source="FED", target="PC", relationship_canonical="APPOINTED", startDate="2024-07-19"),
        # PD: the private act carries a year only, so no interval can be counted
        dict(edge_id="D1", source="PD", target="OE", relationship_canonical=own, startDate="2025"),
        dict(edge_id="D2", source="FED", target="PD", relationship_canonical="APPOINTED", startDate="2025-01-20"),
        # PE: a private act the same week as PA's appointment, with no tie to PA
        dict(edge_id="E1", source="PE", target="OF", relationship_canonical=own, startDate="2023-04-24"),
    ])


def test_the_interval_ranks_the_planted_pairs_by_the_days_between_them(interval_db):
    cols, rows = _run_sql(interval_db, "the-interval")
    assert cols[:4] == ["actor", "actor_id", "score", "days"]
    got = [(r["actor_id"], r["private_ref"], r["public_ref"], r["days"], r["score"]) for r in rows]
    # same day first, then ten days through a company the person owns, a formation twenty days
    # before the appointment (once), then the 24 days
    assert got == [("PA", "A2", "A3", 0, 91), ("PB", "B1", "B2", 10, 81), ("PG", "G1", "G2", 20, 71),
                   ("PA", "A1", "A3", 24, 67)]
    same_day, through, formed, eve = rows
    assert formed["private_verb"] == "INCORPORATED_BY" and formed["private_with"] == "Gus Newco LLC" and formed["via"] == ""
    assert eve["actor"] == "Ada Appointed" and eve["private_day"] == "2023-04-04" and eve["public_day"] == "2023-04-28"
    assert eve["private_verb"] == "OWNS" and eve["public_verb"] == "APPOINTED" and eve["via"] == ""
    assert eve["private_with"] == "Ada Haulage Ltd" and eve["public_with"] == "The Harbor Board"
    assert eve["sources"] == "S1;S3"
    assert through["via"] == "Ben Ventures LLC" and through["private_with"] == "A Committee"
    assert same_day["days"] == 0


def test_the_interval_leaves_out_every_near_miss(interval_db):
    cols, rows = _run_sql(interval_db, "the-interval")
    actors = {r["actor_id"] for r in rows}
    assert actors == {"PA", "PB", "PG"}     # PC outside the window, PD a year-only date, PE no tie, PRES and FED not the subject
    assert all(r["private_ref"] != "A0" for r in rows)      # the 2003 ownership date is twenty-two years off
    assert all(r["public_ref"] != "A4" for r in rows)       # a post at the subject's own company
    assert all(r["private_ref"] != "F1" for r in rows)      # the co-owner's stake
    assert [r["private_ref"] for r in rows if r["actor_id"] == "PG"] == ["G1"]      # never OG's node date as a second row


# ------------------------------------------------------------------ the burst

@pytest.fixture(scope="module")
def burst_db(tmp_path_factory):
    """A filer with one dated record a year for four years and five in one month; a steady filer with
    one a month; and a node whose every record falls in one month, which has no history to break."""
    d = tmp_path_factory.mktemp("burst")
    edges = []
    for i, day in enumerate(["2022-03-10", "2023-03-12", "2024-03-09", "2025-03-11"]):
        edges.append(dict(edge_id=f"Q{i}", source="PQ", target="OQ", relationship_canonical="HELD_POSITION_AT", startDate=day))
    for i, day in enumerate(["2025-09-01", "2025-09-04", "2025-09-04", "2025-09-17", "2025-09-28"]):
        edges.append(dict(edge_id=f"QB{i}", source="PQ", target=f"OQ{i}", relationship_canonical="OWNS", startDate=day))
    for m in range(1, 13):
        edges.append(dict(edge_id=f"S{m}", source="PS", target="OS", relationship_canonical="DONATED_TO", startDate=f"2025-{m:02d}-15"))
    for i in range(4):
        edges.append(dict(edge_id=f"N{i}", source="PN", target=f"ON{i}", relationship_canonical="FOUNDED", startDate="2025-06-0%d" % (i + 1)))
    nodes = [dict(id="PQ", name="Quiet Then Busy", schema="Person"), dict(id="OQ", name="Q Org", schema="Organization"),
             dict(id="PS", name="Steady Filer", schema="Person"), dict(id="OS", name="S Org", schema="Organization"),
             dict(id="PN", name="No History", schema="Person")]
    nodes += [dict(id=f"OQ{i}", name=f"Q Co {i}", schema="Organization") for i in range(5)]
    nodes += [dict(id=f"ON{i}", name=f"N Co {i}", schema="Organization") for i in range(4)]
    return _build(d, nodes=nodes, edges=edges)


def test_the_burst_flags_the_month_that_breaks_the_filers_own_rate(burst_db):
    cols, rows = _run_sql(burst_db, "the-burst")
    assert cols[:3] == ["subject", "subject_id", "score"]
    assert [r["subject_id"] for r in rows] == ["PQ"]
    hit = rows[0]
    # nine records over 43 months (2022-03 to 2025-09) is 0.21 a month; five in September 2025 is 23.9 times that
    assert hit["month"] == "2025-09" and hit["records"] == 5 and hit["distinct_days"] == 4
    assert hit["total_records"] == 9 and hit["span_months"] == 43 and hit["score"] == 23.9
    assert hit["first_day"] == "2025-09-01" and set(hit["refs"].split(",")) == {"QB0", "QB1", "QB2", "QB3", "QB4"}


def test_the_burst_leaves_out_the_steady_filer_and_the_node_with_no_history(burst_db):
    cols, rows = _run_sql(burst_db, "the-burst")
    assert not {"PS", "PN", "OS"} & {r["subject_id"] for r in rows}


# ------------------------------------------------------------------ the registry rows

def test_both_screens_are_registered_live_on_the_dated_facts_table():
    header, rows = R.load()
    assert R.validate(header, rows) == []
    by_name = {r["name"]: r for r in rows}
    for name, contrast in (("the-interval", "population-structure"), ("the-burst", "self-over-time")):
        assert by_name[name]["status"] == "live" and by_name[name]["contrast_type"] == contrast
        assert by_name[name]["grain"] == "actor" and by_name[name]["derived_table"] == "dated_facts"
