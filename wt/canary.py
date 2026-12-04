"""The small canary: one instance of everything the vocabularies and the FtM
export must handle, frozen under tests/fixtures/canary_small/, checked
by code, reported as three one-line verdicts. A session reads the verdicts; the
rows stay on disk.

    VOCAB:  every fixture value is a known label; the routing maps agree with the
            vocabulary files; the planted probes are caught (a sweep that
            catches nothing is void).
    EXPORT: the whole fixture projects to FtM byte-identical to the frozen golden.
    CQ:     five competency questions with fixed answers on the fixture.

Pure and read-only. `tools/canary_small.py` prints the verdicts; the suite asserts them.
"""
from __future__ import annotations

import json
from pathlib import Path

from wt import paths, vocab
from wt.dossier import classify
from wt.dossier.loader import CanonSource, Subgraph, _read, split_ids
from wt.ftm_export.project import load_position_nodes, project_subgraph

FIX = paths.ROOT / "tests" / "fixtures" / "canary_small"
ANCHOR = "P9" "0001"  # the demo graph's anchor, which the fixture is built from
ID_FIELDS = ("leiCode", "cikCode", "registrationNumber", "taxNumber", "uniqueEntityId", "isin", "external_ids")


# --------------------------------------------------------------------------- #
# loading: the WHOLE fixture as one Subgraph (not the anchor's hop)
# --------------------------------------------------------------------------- #
def load_fixture(d: Path = FIX) -> Subgraph:
    src = CanonSource.from_dir(d)
    nodes = {n["id"]: n for n in _read(src.nodes)}
    core = _read(src.edges)
    leaf = _read(src.edges_leaf)
    docs = {x["id"]: x for x in _read(src.documents)}
    deals = {x["id"]: x for x in _read(src.deals)} if src.deals.exists() else {}
    return Subgraph(anchor=ANCHOR, subject=nodes[ANCHOR], nodes=nodes, deals=deals,
                    documents=docs, core_edges=core, leaf_edges=leaf)


def probes(d: Path = FIX) -> list:
    return _read(d / "probes.csv")


# --------------------------------------------------------------------------- #
# VOCAB
# --------------------------------------------------------------------------- #
def vocab_findings(sg: Subgraph, indexes: dict) -> list:
    f = []
    f += vocab.check_rows("edges", sg.core_edges + sg.leaf_edges, indexes)
    f += vocab.check_rows("documents", list(sg.documents.values()), indexes)
    f += vocab.check_rows("nodes", list(sg.nodes.values()), indexes)
    return f


def probe_findings(rows: list, indexes: dict) -> dict:
    """probes.csv: kind,id,field,value,expect. Returns probe id -> [findings]."""
    out = {}
    for p in rows:
        fake = {"edge_id": p["id"], "id": p["id"], p["field"]: p["value"]}
        out[p["id"]] = vocab.check_rows(p["kind"], [fake], indexes)
    return out


def map_agreement(indexes: dict) -> list:
    """The code's routing maps against the vocabulary files (the drift check).
    Returns human-readable disagreement lines; [] means they agree."""
    out = []
    dt = indexes["doc_type"]
    code_primary = set()
    for v in classify.PRIMARY_DOC_TYPES:
        p, _, _ = dt.resolve(v)
        if p is None:
            out.append(f"PRIMARY_DOC_TYPES has {v!r}, not in doc_type vocabulary")
        else:
            code_primary.add(p)
    file_primary = {r["pref_label"] for r in dt.rows if r["is_primary"] == "true"}
    for x in sorted(code_primary - file_primary):
        out.append(f"code says primary, file says not: {x}")
    for x in sorted(file_primary - code_primary):
        out.append(f"file says primary, code says not: {x}")
    rv = indexes["relationship_canonical"]
    for verb, ct in classify.VERB_CLAIM_TYPE.items():
        p, row, _ = rv.resolve(verb)
        if p is None:
            out.append(f"VERB_CLAIM_TYPE has {verb!r}, not in verb vocabulary")
        elif verb not in classify.OFFICE_HOLDING_VERBS and row["claim_type"] != ct:
            out.append(f"claim_type disagrees for {verb}: code {ct} file {row['claim_type']}")
    return out


def code_gap(indexes: dict) -> list:
    """Active verbs the vocabulary types but the code map does not (adoption owed)."""
    rv = indexes["relationship_canonical"]
    known = set(classify.VERB_CLAIM_TYPE) | set(classify.OFFICE_HOLDING_VERBS)
    return sorted(r["pref_label"] for r in rv.rows
                  if r["status"] == "active" and r["claim_type"] and r["pref_label"] not in known)


def vocab_verdict(d: Path = FIX) -> tuple:
    """(line, ok). GREEN only if: no fixture findings, no integrity findings, the
    maps agree, and EVERY probe is caught."""
    idx = vocab.load_indexes()
    sg = load_fixture(d)
    integ = [x for s in idx.values() for x in vocab.integrity(s)]
    fix = vocab_findings(sg, idx)
    pf = probe_findings(probes(d), idx)
    missed = [k for k, v in pf.items() if not v]
    dis = map_agreement(idx)
    gap = code_gap(idx)
    problems = len(integ) + len(fix) + len(missed) + len(dis)
    extra = (f"fixture {len(sg.core_edges)}e/{len(sg.nodes)}n/{len(sg.documents)}d clean, "
             f"probes {len(pf) - len(missed)}/{len(pf)} caught, maps agree, "
             f"{len(gap)} verbs typed in vocab and untyped in code")
    if problems:
        detail = "; ".join([x.line() for x in integ + fix] + [f"probe missed {k}" for k in missed] + dis)
        return f"VOCAB: RED {problems} problem(s): {detail}", False
    return f"VOCAB: GREEN {extra}", True


# --------------------------------------------------------------------------- #
# EXPORT
# --------------------------------------------------------------------------- #
def export_entities(sg: Subgraph, d: Path = FIX) -> list:
    src = CanonSource.from_dir(d)
    post_ids = {(e.get("post") or "").strip() for e in sg.core_edges if (e.get("post") or "").strip()}
    pos = load_position_nodes(src, post_ids)
    res = project_subgraph(sg, pos, True)
    return sorted(res.entities, key=lambda e: (e["schema"], e["id"]))


def export_verdict(d: Path = FIX) -> tuple:
    sg = load_fixture(d)
    got = export_entities(sg, d)
    want = json.loads((d / "expected_entities.json").read_text(encoding="utf-8"))
    if got == want:
        schemas = sorted({e["schema"] for e in got})
        return f"EXPORT: GREEN {len(got)} entities byte-identical to golden ({len(schemas)} FtM schemata)", True
    gi = {e["id"] for e in got}; wi = {e["id"] for e in want}
    return (f"EXPORT: RED golden mismatch: +{len(gi - wi)} -{len(wi - gi)} ids, "
            f"{sum(1 for a, b in zip(got, want) if a != b)} differing rows"), False


# --------------------------------------------------------------------------- #
# CQ: five competency questions with fixed answers
# --------------------------------------------------------------------------- #
def _cited(e):
    return [s for s in split_ids(e.get("source_ids")) if s.startswith("S")]


def cq_answers(sg: Subgraph) -> dict:
    ents = export_entities(sg)
    by_id = {e["id"]: e for e in ents}
    hold = ("HOLDS_ASSET", "FORMER_BENEFICIAL_OWNER", "SPOUSE_HOLDS_ASSET", "HOLDS_INTEREST_IN", "OWNS")
    q1 = sorted(f"{e['target']}:{e['tier']}" for e in sg.core_edges
                if e["source"] == ANCHOR and e["relationship_canonical"] in hold)
    q2 = sorted(f"{e['target']}:{e['relationship_canonical']}:{e.get('startDate','')}:{e.get('endDate','')}"
                for e in sg.core_edges if e["source"] == ANCHOR
                and e["relationship_canonical"] in ("HOLDS_POSITION", "HELD_POSITION_AT"))
    reps = sorted(f"agent={r['properties'].get('agent', [''])[0]} client={r['properties'].get('client', [''])[0]}"
                  for r in ents if r["schema"] == "Representation")
    structural = {r["pref_label"] for r in vocab.load("relationship_canonical") if r["layer"] == "structural"}
    q4 = sorted(e["edge_id"] for e in sg.core_edges
                if e["relationship_canonical"] not in structural
                and _cited(e) and all(not classify.is_primary_doc(sg.documents[s]["doc_type"])
                                     for s in _cited(e) if s in sg.documents))
    q5 = sorted(n["id"] for n in sg.nodes.values()
                if n["schema"] == "Organization" and not any((n.get(f) or "").strip() for f in ID_FIELDS))
    return {
        "cq1_subject_holdings_with_tier": q1,
        "cq2_subject_positions_with_dates": q2,
        "cq3_representation_polarity": reps,
        "cq4_edges_resting_only_on_secondary": q4,
        "cq5_name_only_organizations": q5,
    }


def cq_verdict(d: Path = FIX) -> tuple:
    sg = load_fixture(d)
    got = cq_answers(sg)
    want = json.loads((d / "cq_expected.json").read_text(encoding="utf-8"))
    bad = [k for k in want if got.get(k) != want[k]]
    if bad:
        return f"CQ: RED {len(want) - len(bad)}/{len(want)} ({', '.join(bad)} differ)", False
    return f"CQ: GREEN {len(want)}/{len(want)}", True


def all_verdicts(d: Path = FIX) -> list:
    return [vocab_verdict(d), export_verdict(d), cq_verdict(d)]
