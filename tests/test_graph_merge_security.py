"""End-to-end tests for wt.graph.merge_security (Security-tier exact-normalized dedup).

the frozen-fixture rule: frozen synthetic fixtures only, defined inline below; tests never read
data/*.csv or any live canonical path. The script is run-on-execute,
so the harness patches wt.paths to tmp_path copies and executes the module via
runpy with run_name="__main__". The script writes whatever paths.NODES points
at, so every runpy call is guarded by assertions that the paths are patched.

Clusters are computed dynamically: nodes with schema=="Security" grouped by
norm(name); groups of >1 merge. Fixture names therefore control clustering
entirely. Survivor = highest core+leaf edge degree, tie -> lowest numeric id;
survivor renamed to the cleanest variant (fewest U+FFFD, then not-ALL-CAPS,
then shortest), even when the cleanest name belonged to a victim.
"""
import importlib
import runpy
import sys
from datetime import date

import pandas as pd
import pytest

from wt import paths

# Mirrors the module's FILL_COLS (note subtype_legacy is included here,
# unlike merge_safe).
FILL_COLS = ["classification", "ownership_context", "person_role",
             "jurisdiction", "nationality", "incorporationDate", "address",
             "address_normalized", "key_identifier", "leiCode", "taxNumber",
             "registrationNumber", "legalForm", "external_ids",
             "subtype_legacy"]
NODE_COLS = ["id", "name", "alias", "topics", "notes", "status", "schema",
             "canonical_node_id"] + FILL_COLS
EDGE_COLS = ["edge_id", "source", "target", "source_ids", "notes",
             "relationship_canonical"]

MERGED_DATE = date.today().isoformat()  # script stamps TODAY = date.today()


def _node(nid, name, schema="Security", **kw):
    r = {c: "" for c in NODE_COLS}
    r.update({"id": nid, "name": name, "schema": schema, "status": "active"})
    r.update(kw)
    return r


def _edge(eid, source, target, rel, source_ids="", notes=""):
    return {"edge_id": eid, "source": source, "target": target,
            "source_ids": source_ids, "notes": notes,
            "relationship_canonical": rel}


def _df(rows, cols):
    if rows:
        return pd.DataFrame(list(rows), dtype=str)[cols]
    return pd.DataFrame(columns=cols)


def _write(node_rows, core_rows=(), leaf_rows=()):
    """Lay down the scenario CSVs at the (already patched) canonical paths."""
    for path, rows, cols in [(paths.NODES, node_rows, NODE_COLS),
                             (paths.EDGES, core_rows, EDGE_COLS),
                             (paths.EDGES_LEAF, leaf_rows, EDGE_COLS)]:
        with open(path, "w", encoding="utf-8", newline="") as f:
            _df(rows, cols).to_csv(f, index=False)


@pytest.fixture
def patched(tmp_path, monkeypatch):
    """Point wt.paths at tmp_path and seed minimal synthetic CSVs."""
    monkeypatch.setattr(paths, "NODES", tmp_path / "nodes_v2.csv")
    monkeypatch.setattr(paths, "EDGES", tmp_path / "edges_v2.csv")
    monkeypatch.setattr(paths, "EDGES_LEAF", tmp_path / "edges_v2_leaf.csv")
    monkeypatch.chdir(tmp_path)
    _write([_node("O1", "Lone Security"),
            _node("O2", "Lone Security", schema="Organization")])
    return tmp_path


def _run(tmp_path):
    """Run the script under __main__ ONLY after proving paths are patched."""
    assert "data" not in (paths.NODES.parent.name,)
    assert str(paths.NODES).startswith(str(tmp_path))
    runpy.run_module("wt.graph.merge_security", run_name="__main__")


def _read(path):
    return pd.read_csv(str(path), dtype=str, keep_default_na=False)


def _row(df, value, key="id"):
    sub = df[df[key] == value]
    assert len(sub) == 1, f"{key}={value}: {len(sub)} rows"
    return sub.iloc[0]


def _erow(df, eid):
    return _row(df, eid, key="edge_id")


# ---------- 1. the package layout import guard ----------

def test_import_guard_raises_importerror(patched):
    sys.modules.pop("wt.graph.merge_security", None)
    with pytest.raises(ImportError, match="run-on-execute"):
        importlib.import_module("wt.graph.merge_security")


# ---------- 2. norm() equivalences, via clustering outcomes ----------

def test_case_and_comma_period_insensitive_clustering(patched):
    _write([_node("O1", "Acme Corp., 7% Notes"),
            _node("O2", "ACME CORP 7% NOTES")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1"]  # tie degree -> lowest numeric id
    r = _row(out, "O1")
    assert r["name"] == "Acme Corp., 7% Notes"  # not-ALL-CAPS variant kept
    assert r["alias"] == "ACME CORP 7% NOTES"
    assert f"[MERGED {MERGED_DATE}: absorbed O2" in r["notes"]


def test_unicode_dashes_and_replacement_char_collapse_to_hyphen(patched):
    variants = ["-", "–", "—", "−", "�"]  # en, em, minus, U+FFFD
    _write([_node(f"O{i+1}", f"Acme 2027{d}1 Notes")
            for i, d in enumerate(variants)])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1"]  # all five normalize identically
    r = _row(out, "O1")
    assert r["name"] == "Acme 2027-1 Notes"  # ASCII variant is moji-free
    assert len(r["alias"].split("|")) == 4   # four victim spellings preserved
    for v in ["O2", "O3", "O4", "O5"]:
        assert f"absorbed {v}" in r["notes"]


def test_whitespace_around_dash_and_multispace_collapse(patched):
    # Both normalize to "acme 2027-notes"; the survivor (O1, lowest id) is
    # renamed to the victim's name because it is shorter (clean_score len).
    _write([_node("O1", "Acme 2027 - Notes"),
            _node("O2", "Acme  2027-Notes")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1"]
    assert _row(out, "O1")["name"] == "Acme  2027-Notes"


def test_distinct_series_and_tranche_tokens_do_not_merge(patched):
    _write([_node("O1", "Acme Series A"), _node("O2", "Acme Series B"),
            _node("O3", "Acme Notes-1"), _node("O4", "Acme Notes-2")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1", "O2", "O3", "O4"]
    assert (out["notes"] == "").all()  # no MERGED provenance anywhere


# ---------- 3. schema gate: only Security clusters; singletons untouched ----------

def test_non_security_nodes_with_identical_names_never_clustered(patched):
    _write([_node("O1", "Acme Bond"),
            _node("O2", "Acme Bond", schema="Organization", notes="org-a"),
            _node("O3", "Acme Bond", schema="Organization", notes="org-b")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1", "O2", "O3"]
    assert _row(out, "O1")["notes"] == ""  # singleton Security group untouched
    assert _row(out, "O1")["name"] == "Acme Bond"
    assert _row(out, "O2")["notes"] == "org-a"
    assert _row(out, "O3")["notes"] == "org-b"


# ---------- 4./5. survivor selection and RENAME ----------

def test_survivor_is_highest_total_degree_core_plus_leaf(patched):
    # O1 has 1 core edge; O2 has 2 leaf edges. O2 wins only if leaf degree
    # counts, despite the higher id. Survivor then takes the victim's cleaner
    # (mixed-case) name; its old ALL-CAPS name drops to alias.
    _write([_node("O1", "Acme Bond"), _node("O2", "ACME BOND"),
            _node("O8", "Holder A", schema="Organization"),
            _node("O9", "Holder B", schema="Organization")],
           core_rows=[_edge("E1", "O1", "O9", "ISSUED_BY")],
           leaf_rows=[_edge("L1", "O9", "O2", "REFERENCES"),
                      _edge("L2", "O2", "O8", "REFERENCES")])
    _run(patched)
    out = _read(paths.NODES)
    assert "O1" not in out["id"].tolist()
    r = _row(out, "O2")
    assert r["name"] == "Acme Bond"      # cleanest name came from the victim
    assert r["alias"] == "ACME BOND"
    assert "absorbed O1; exact-normalized duplicate security of O2" in r["notes"]
    core = _read(paths.EDGES)
    assert _erow(core, "E1")["source"] == "O2"  # victim's edge rewired


def test_survivor_tie_breaks_on_lowest_numeric_id(patched):
    # No edges: degrees tie at 0. Numeric tie-break: num("O9")=9 < num("O10")=10
    # even though "O10" sorts first lexicographically (and sits first in the file).
    _write([_node("O10", "Foo Note"), _node("O9", "FOO NOTE")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O9"]
    assert _row(out, "O9")["name"] == "Foo Note"  # renamed from victim


def test_rename_fewest_replacement_chars_beats_mixed_case(patched):
    # clean_score orders by (moji, allcaps, len): a moji-free ALL-CAPS name is
    # "cleaner" than a mixed-case name containing U+FFFD.
    _write([_node("O1", "Acme 2027�Notes"),
            _node("O2", "ACME 2027-NOTES")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1"]
    r = _row(out, "O1")
    assert r["name"] == "ACME 2027-NOTES"
    assert r["alias"] == "Acme 2027�Notes"


# ---------- 6. fold semantics ----------

def test_fold_alias_topics_fill_cols_and_provenance(patched):
    _write([_node("O1", "ACME BOND", alias="AB", topics="finance|sanctions",
                  notes="sur-note", jurisdiction="US"),
            _node("O2", "Acme Bond", alias="Acme Bd|AB", topics="debt|finance",
                  notes="vic-note", status="dormant",
                  classification="Debt Instrument", jurisdiction="GB",
                  subtype_legacy="bond"),
            _node("O3", "Zed Note"), _node("O4", "ZED NOTE")])
    _run(patched)
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1", "O3"]
    r = _row(out, "O1")
    assert r["name"] == "Acme Bond"  # cleanest (mixed-case) variant
    # alias union, deduped, new survivor name excluded:
    assert r["alias"] == "AB|ACME BOND|Acme Bd"
    assert r["topics"] == "finance|sanctions|debt"
    # FILL_COLS fill-empty-only:
    assert r["classification"] == "Debt Instrument"  # was empty -> filled
    assert r["jurisdiction"] == "US"                 # populated -> NOT overwritten
    assert r["subtype_legacy"] == "bond"             # module-specific FILL col
    assert r["status"] == "active"                   # not a FILL col
    assert r["notes"] == (
        "sur-note [from O2] vic-note "
        f"[MERGED {MERGED_DATE}: absorbed O2; "
        "exact-normalized duplicate security of O1; victim_status=dormant]")
    # same-status cluster: no victim_status discrepancy clause, no [from] for
    # an empty victim note
    assert _row(out, "O3")["notes"] == (
        f"[MERGED {MERGED_DATE}: absorbed O4; "
        "exact-normalized duplicate security of O3]")


# ---------- 7. edge rewiring, drops, token remap, victim removal ----------

def test_edge_rewiring_token_remap_and_merge_created_drops(patched):
    # deg(O1)=5 (E1,E4,E5,E6 core + L2 leaf) > deg(O2)=4 (E2,E3,E4 + L1):
    # O1 survives, O2 is the victim.
    _write([_node("O1", "Acme Bond"), _node("O2", "ACME BOND"),
            _node("O8", "Alias Shell", schema="Organization",
                  canonical_node_id="O2"),
            _node("O9", "Third Org", schema="Organization",
                  notes="see O2", key_identifier="O2-ref")],
           core_rows=[
               _edge("E1", "O1", "O9", "ISSUED_BY"),
               _edge("E2", "O2", "O9", "ISSUED_BY", source_ids="S90001",
                     notes="victim dup edge"),
               _edge("E3", "O2", "O8", "MENTIONS", source_ids="O2;S90001",
                     notes="edge from O2 cfSO2"),
               _edge("E4", "O2", "O1", "DUPLICATE_OF"),
               _edge("E5", "O1", "O8", "PAD_A"),
               _edge("E6", "O8", "O1", "PAD_B")],
           leaf_rows=[
               _edge("L1", "O9", "O2", "LEAF_REF"),
               _edge("L2", "O1", "O9", "PAD_C")])
    _run(patched)
    out = _read(paths.NODES)
    assert "O2" not in out["id"].tolist()                    # victim row dropped
    assert _row(out, "O8")["canonical_node_id"] == "O1"      # pointer remapped
    assert _row(out, "O9")["notes"] == "see O1"              # third-party note remap
    assert _row(out, "O9")["key_identifier"] == "O1-ref"     # third-party id remap
    core = _read(paths.EDGES)
    assert sorted(core["edge_id"]) == ["E1", "E3", "E5", "E6"]
    # E2 dropped: rewired duplicate of untouched E1 (which inherits its
    # source_ids); E4 dropped: merge-created self-loop O1->O1.
    assert _erow(core, "E1")["source_ids"] == "S90001"  # unioned from dropped E2
    e3 = _erow(core, "E3")
    assert e3["source"] == "O1"                # rewired to survivor
    assert e3["source_ids"] == "O1;S90001"       # O-token remap inside source_ids
    assert e3["notes"] == "edge from O1 cfSO2" # remap is \b-bounded: SO2 intact
    leaf = _read(paths.EDGES_LEAF)
    assert sorted(leaf["edge_id"]) == ["L1", "L2"]
    assert _erow(leaf, "L1")["target"] == "O1"


def test_colliding_victim_edges_keep_one_survivor_with_unioned_source_ids(patched):
    # Corrected contract (Job 1b, finding #1): when two merge-touched edges
    # rewire onto the same (source|target|rel) key and no untouched edge
    # shares it, exactly ONE survives (lowest numeric edge_id); the dropped
    # twin's source_ids are unioned in. The relationship must NOT vanish.
    _write([_node("O1", "Acme Bond"), _node("O2", "ACME BOND"),
            _node("O3", "acme bond"),
            _node("O8", "Pad Org", schema="Organization"),
            _node("O9", "Third Org", schema="Organization")],
           core_rows=[
               _edge("E1", "O2", "O9", "LINKS", source_ids="S90101"),
               _edge("E2", "O3", "O9", "LINKS", source_ids="S90102"),
               _edge("E3", "O1", "O8", "PAD_A"),   # deg(O1)=2 > deg(O2)=deg(O3)=1
               _edge("E4", "O8", "O1", "PAD_B")])
    _run(patched)
    out = _read(paths.NODES)
    assert out[out["schema"] == "Security"]["id"].tolist() == ["O1"]
    core = _read(paths.EDGES)
    assert sorted(core["edge_id"]) == ["E1", "E3", "E4"]
    links = core[core["relationship_canonical"] == "LINKS"]
    assert len(links) == 1                     # exactly one survivor
    survivor = links.iloc[0]
    assert (survivor["edge_id"], survivor["source"], survivor["target"]) \
        == ("E1", "O1", "O9")
    assert survivor["source_ids"] == "S90101;S90102"  # dropped twin's ids unioned


# ---------- 8. outputs + backups at the patched paths ----------

def test_outputs_and_pre_dedup_backups_written(patched):
    nodes_rows = [_node("O1", "Acme Bond"), _node("O2", "ACME BOND"),
                  _node("O9", "Third Org", schema="Organization")]
    core_rows = [_edge("E1", "O1", "O9", "ISSUED_BY")]
    leaf_rows = [_edge("L1", "O9", "O2", "REFERENCES")]
    _write(nodes_rows, core_rows, leaf_rows)
    _run(patched)  # returning normally means the script's own verify passed
    for stem in ["nodes_v2.csv", "edges_v2.csv", "edges_v2_leaf.csv"]:
        assert (patched / f"{stem}.pre_dedup_security.bak").exists(), stem
    # backups are byte-for-byte the pre-merge fixtures
    bak_nodes = _read(patched / "nodes_v2.csv.pre_dedup_security.bak")
    pd.testing.assert_frame_equal(bak_nodes, _df(nodes_rows, NODE_COLS))
    bak_leaf = _read(patched / "edges_v2_leaf.csv.pre_dedup_security.bak")
    assert _erow(bak_leaf, "L1")["target"] == "O2"  # pre-rewire
    # outputs landed at the patched canonical paths
    assert paths.NODES == patched / "nodes_v2.csv"
    out = _read(paths.NODES)
    assert out["id"].tolist() == ["O1", "O9"]      # O2 folded into O1
    assert _erow(_read(paths.EDGES_LEAF), "L1")["target"] == "O1"
