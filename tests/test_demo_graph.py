"""The demo graph keeps the rules it teaches. Standard library only: this runs on a fresh clone with nothing
installed. demo/data/ is five invented CSVs and demo/CASE.md is the story they record. Every id sits in the
demo range, every reference resolves, the tiers and the 0.69 floor hold, and no identifier leaves the blocks
nobody can hold."""
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "demo" / "data"
CASE = ROOT / "demo" / "CASE.md"
SCHEMA = ROOT / "schema"
VOCAB = ROOT / "inputs" / "vocab" / "doc_type.csv"

FILES = ("nodes_v2.csv", "edges_v2.csv", "edges_v2_leaf.csv", "documents_v2.csv", "deals_v2.csv")
ID_COLUMN = {"nodes_v2.csv": "id", "edges_v2.csv": "edge_id", "edges_v2_leaf.csv": "edge_id",
             "documents_v2.csv": "id", "deals_v2.csv": "id"}
ID_FORM = {"nodes_v2.csv": r"[OP]9\d{4}", "edges_v2.csv": r"E9\d{4}", "edges_v2_leaf.csv": r"E9\d{4}",
           "documents_v2.csv": r"S9\d{4}", "deals_v2.csv": r"D9\d{4}"}
LADDER = ("lead", "tentative", "corroborated", "ground_truth")
SCHEMAS = {"Person", "Organization", "Security", "Position", "Event"}
FLOOR = 0.69
SPLIT = re.compile(r"[;, ]+")
URL = re.compile(r"https?://([^/\s;,\]\"')]+)", re.I)

# Each identifier column's reserved block. A value outside it could be somebody's.
RESERVED = {
    "leiCode": r"DEMO00GRAPH\d{9}",
    "taxNumber": r"0{6}\d{3}",
    "cikCode": r"99\d{5}",
    "uniqueEntityId": r"DEMOUEI\d{5}",
    "cageCode": r"0DEM\d",
    "vatCode": r"NL0{9}B\d{2}",
    "ticker": r"DEM[A-Z]",
    "wikidataId": r"Q9999\d{5}",
}
NO_RESERVED_BLOCK = ("giiNumber", "isin", "isinCode", "dunsCode", "innCode", "ogrnCode", "idNumber", "id_provenance")
TOKEN_VALUE = r"99\d+|0+\d{0,4}|80[15]-0+\d+|C99\d+"
TOKEN_SPLIT = re.compile(r"[;,]+")
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
CELL_CAP = 80       # the stubs' Sample heading states this cap


def rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def graph():
    return {name: rows(name) for name in FILES}


def header(name):
    with (DATA / name).open(encoding="utf-8", newline="") as fh:
        return next(csv.reader(fh))


def stub_columns(name):
    """The first column of the stub's Columns table."""
    text = (SCHEMA / name.replace(".csv", ".md")).read_text(encoding="utf-8")
    section = text.split("## Columns", 1)[1].split("## Sample", 1)[0]
    cells = [line.split("|")[1].strip() for line in section.splitlines() if line.startswith("| ")]
    return [c for c in cells if c != "column"]


def sample_rows(name):
    """The body rows of the stub's Sample table, as lists of cells. A pipe inside a cell is escaped."""
    section = (SCHEMA / name.replace(".csv", ".md")).read_text(encoding="utf-8").split("## Sample", 1)[1]
    lines = [line for line in section.splitlines() if line.startswith("| ")]
    return [[cell.strip() for cell in UNESCAPED_PIPE.split(line)[1:-1]] for line in lines[1:]]


def top_values(name, column):
    """The stub's top-values cell for a column, one value per list item, with any "(count)" removed."""
    section = (SCHEMA / name.replace(".csv", ".md")).read_text(encoding="utf-8").split("## Columns", 1)[1]
    for line in section.split("## Sample", 1)[0].splitlines():
        cells = [c.strip() for c in UNESCAPED_PIPE.split(line)]
        if len(cells) > 2 and cells[1] == column:
            return [re.sub(r" \(\d+\)$", "", v.strip()) for v in cells[5].split("; ") if v.strip()]
    raise AssertionError("no such column in the stub: %s" % column)


def primary_doc_types():
    with VOCAB.open(encoding="utf-8", newline="") as fh:
        return {r["pref_label"] for r in csv.DictReader(fh) if r["is_primary"] == "true"}


def split_ids(value):
    return [t for t in SPLIT.split(value or "") if t]


def lei_ok(value):
    """ISO 17442: the digits with each letter spelled out as its number, mod 97, leave 1."""
    digits = "".join(str(int(c, 36)) for c in value)
    return int(digits) % 97 == 1


def all_edges(g):
    return g["edges_v2.csv"] + g["edges_v2_leaf.csv"]


# ------------------------------------------------------------------------------ bytes and shape

def test_files_are_utf8_lf_with_a_final_newline():
    for name in FILES:
        data = (DATA / name).read_bytes()
        assert data, name
        assert b"\r" not in data, name
        assert not data.startswith(b"\xef\xbb\xbf"), name
        assert data.endswith(b"\n") and not data.endswith(b"\n\n"), name
        data.decode("utf-8")


def test_each_header_is_the_stubs_columns():
    for name in FILES:
        assert header(name) == stub_columns(name), name


def test_the_graph_is_about_the_size_the_page_says():
    g = graph()
    assert 45 <= len(g["nodes_v2.csv"]) <= 65
    assert 70 <= len(g["edges_v2.csv"]) <= 95
    assert 15 <= len(g["edges_v2_leaf.csv"]) <= 25
    assert 15 <= len(g["documents_v2.csv"]) <= 25
    assert 2 <= len(g["deals_v2.csv"]) <= 3


# ------------------------------------------------------------------------------ ids and references

def test_every_id_is_in_the_demo_range_and_unique():
    seen = set()
    for name in FILES:
        for r in rows(name):
            value = r[ID_COLUMN[name]]
            assert re.fullmatch(ID_FORM[name], value), (name, value)
            assert value not in seen, value
            seen.add(value)


def test_every_edge_end_resolves():
    g = graph()
    known = {r["id"] for r in g["nodes_v2.csv"] + g["documents_v2.csv"] + g["deals_v2.csv"]}
    for e in all_edges(g):
        assert e["source"] in known, (e["edge_id"], e["source"])
        assert e["target"] in known, (e["edge_id"], e["target"])


def test_every_cited_document_resolves_and_every_document_is_cited():
    g = graph()
    docs = {r["id"] for r in g["documents_v2.csv"]}
    cited = set()
    for e in all_edges(g):
        for sid in split_ids(e["source_ids"]):
            assert sid in docs, (e["edge_id"], sid)
            cited.add(sid)
    assert docs == cited, sorted(docs ^ cited)


def test_every_post_is_a_position_and_every_position_is_held():
    g = graph()
    positions = {r["id"] for r in g["nodes_v2.csv"] if r["schema"] == "Position"}
    posts = {e["post"] for e in g["edges_v2.csv"] if e["post"]}
    assert posts == positions, sorted(posts ^ positions)


def test_every_deal_is_wired_and_cites_a_document():
    g = graph()
    docs = {r["id"] for r in g["documents_v2.csv"]}
    ends = {e["source"] for e in g["edges_v2.csv"]} | {e["target"] for e in g["edges_v2.csv"]}
    for d in g["deals_v2.csv"]:
        assert d["id"] in ends, d["id"]
        assert set(re.findall(r"source_id=(S\d+)", d["notes"])) & docs, d["id"]


def test_a_redirect_points_at_a_survivor_and_nothing_else_touches_it():
    g = graph()
    by_id = {r["id"]: r for r in g["nodes_v2.csv"]}
    redirects = [r for r in g["nodes_v2.csv"] if r["status"] == "redirect"]
    assert redirects
    for r in redirects:
        assert by_id[r["canonical_node_id"]]["status"] == "active", r["id"]
        touching = [e for e in all_edges(g) if r["id"] in (e["source"], e["target"])]
        assert [e["relationship_canonical"] for e in touching] == ["NODE_REDIRECT_OF"], r["id"]
        assert touching[0]["target"] == r["canonical_node_id"], r["id"]


# ------------------------------------------------------------------------------ tiers

def test_every_schema_and_every_tier_appears():
    g = graph()
    assert {r["schema"] for r in g["nodes_v2.csv"]} == SCHEMAS
    assert {e["tier"] for e in g["edges_v2.csv"]} == set(LADDER)
    for e in all_edges(g):
        assert e["tier"] in LADDER, e["edge_id"]


def test_ground_truth_clears_the_floor_and_rests_on_a_primary_document():
    g = graph()
    primary = primary_doc_types()
    doc_type = {r["id"]: r["doc_type"] for r in g["documents_v2.csv"]}
    seen = 0
    for e in all_edges(g):
        if e["tier"] != "ground_truth":
            continue
        seen += 1
        assert float(e["confidence_score"]) >= FLOOR, e["edge_id"]
        # An attribution rests on the artifact itself: "X published Y" is proved by holding Y.
        if e["role"] != "attribution":
            assert {doc_type[s] for s in split_ids(e["source_ids"])} & primary, e["edge_id"]
    assert seen


def test_an_inferred_edge_stops_below_ground_truth_and_says_so():
    g = graph()
    inferred = [e for e in all_edges(g) if e["extraction_method"] == "inferred"]
    assert inferred
    for e in inferred:
        assert e["tier"] in ("lead", "tentative", "corroborated"), e["edge_id"]
        assert "[INFERRED" in e["notes"], e["edge_id"]


def test_an_edge_with_no_document_is_a_lead_or_an_explicit_inference():
    g = graph()
    for e in all_edges(g):
        if not e["source_ids"]:
            assert e["tier"] == "lead" or e["extraction_method"] == "inferred", e["edge_id"]


def test_money_is_a_whole_number_string_with_its_currency():
    g = graph()
    for e in g["edges_v2.csv"] + g["deals_v2.csv"]:
        amount = e["amountUsd"]
        if amount:
            assert amount.isdigit() and e["currency"] == "USD", e.get("edge_id") or e["id"]
        else:
            assert not e["currency"], e.get("edge_id") or e["id"]
    for d in g["deals_v2.csv"]:
        for col in ("value_usd_low", "value_usd_high"):
            assert not d[col] or d[col].isdigit(), d["id"]


# ------------------------------------------------------------------------------ nothing anyone can hold

def test_no_identifier_is_outside_its_reserved_block():
    for n in rows("nodes_v2.csv"):
        for col, form in RESERVED.items():
            assert not n[col] or re.fullmatch(form, n[col]), (n["id"], col, n[col])
        for col in NO_RESERVED_BLOCK:
            assert not n[col], (n["id"], col)
        if n["leiCode"]:
            assert lei_ok(n["leiCode"]), (n["id"], n["leiCode"])
        for col in ("registrationNumber", "external_ids"):
            for token in TOKEN_SPLIT.split(n[col]):
                if token:
                    value = re.split(r"[:=]", token, maxsplit=1)[1]
                    assert re.fullmatch(TOKEN_VALUE, value), (n["id"], col, token)
    for d in rows("documents_v2.csv"):
        assert not d["contentHash"] or re.fullmatch(r"0{60}\d{4}", d["contentHash"]), d["id"]


def test_every_url_is_on_a_reserved_host_and_every_address_is_an_example():
    for name in FILES:
        for r in rows(name):
            for value in r.values():
                for host in URL.findall(value or ""):
                    assert host.lower() == "example.org", (name, r[ID_COLUMN[name]], host)
    for n in rows("nodes_v2.csv"):
        assert not n["address"] or "Example" in n["address"], n["id"]


# ------------------------------------------------------------------------------ the cases the graph pins

def test_a_subsidiarys_contract_is_not_its_parents():
    g = graph()
    lei = {r["id"]: r["leiCode"] for r in g["nodes_v2.csv"]}
    core = g["edges_v2.csv"]
    found = 0
    for link in (e for e in core if e["relationship_canonical"] == "SUBSIDIARY_OF"):
        child, parent = link["source"], link["target"]
        if not (lei[child] and lei[parent]):
            continue
        assert lei[child] != lei[parent], link["edge_id"]
        for held in (e for e in core if e["relationship_canonical"] == "CONTRACTED_WITH" and e["source"] == child):
            credited = [e for e in core if e["relationship_canonical"] == "CONTRACTED_WITH"
                        and e["source"] == parent and e["target"] == held["target"]]
            if credited:
                assert held["tier"] == "ground_truth" and credited[0]["tier"] == "lead", link["edge_id"]
                found += 1
    assert found


def test_one_name_two_leis_stays_two_nodes_and_one_id_two_names_waits_for_a_person():
    nodes = rows("nodes_v2.csv")
    by_name, by_key = {}, {}
    for n in nodes:
        by_name.setdefault(n["name"], []).append(n)
        for col in ("leiCode", "cikCode"):
            if n[col]:
                by_key.setdefault((col, n[col]), []).append(n)
    same_name = [v for v in by_name.values() if len(v) > 1]
    assert same_name and all(len({n["leiCode"] for n in v}) == len(v) for v in same_name)
    shared = [v for v in by_key.values() if len(v) > 1]
    assert shared
    for pair in shared:
        statuses = {n["status"] for n in pair}
        if "redirect" not in statuses:
            assert all("POSSIBLE_DUPLICATE" in n["notes"] for n in pair), [n["id"] for n in pair]


def test_a_stubs_sample_rows_are_the_demos_own_rows():
    for name in FILES:
        by_id = {r[ID_COLUMN[name]]: r for r in rows(name)}
        columns = stub_columns(name)
        samples = sample_rows(name)
        assert len(samples) >= 3, name
        for cells in samples:
            assert cells[0] in by_id, (name, cells[0])
            row = by_id[cells[0]]
            want = [row[c][:CELL_CAP].strip().replace("|", "\\|") for c in columns]
            assert cells == want, (name, cells[0], [(c, a, b) for c, a, b in zip(columns, cells, want) if a != b])


def test_every_id_a_stub_prints_is_in_the_demo():
    g = graph()
    known = {r[ID_COLUMN[name]] for name in FILES for r in g[name]}
    for name in FILES:
        text = (SCHEMA / name.replace(".csv", ".md")).read_text(encoding="utf-8")
        named = set(re.findall(r"\b[POESD]9\d{4}\b", text))
        assert named and named <= known, (name, sorted(named - known))


def test_every_identifier_a_stub_prints_sits_on_a_demo_row():
    nodes = rows("nodes_v2.csv")
    for column in ("leiCode", "taxNumber", "cikCode", "uniqueEntityId", "vatCode", "cageCode", "ticker", "wikidataId"):
        held = {n[column] for n in nodes}
        values = top_values("nodes_v2.csv", column)
        assert values and set(values) <= held, (column, sorted(set(values) - held))


def test_the_case_page_names_only_rows_that_exist_and_says_it_is_invented():
    text = CASE.read_text(encoding="utf-8")
    assert b"\r" not in CASE.read_bytes()
    g = graph()
    known = {r[ID_COLUMN[name]] for name in FILES for r in g[name]}
    named = set(re.findall(r"\b[POESD]9\d{4}\b", text))
    assert named, "the page names no row"
    assert named <= known, sorted(named - known)
    assert "every name, number and event is invented" in text.lower()
