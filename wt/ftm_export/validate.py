"""Validator: (a) every emitted Schema:property validates against the INSTALLED
followthemoney model; (b) a parity report reconciling entity/edge counts +
external-ID coverage across canon <-> FtM (<-> Neo4j, injected).

Both halves write nothing. Model validation degrades gracefully: with no
followthemoney env it falls back to the schema-map spec (model_spec) and records
the installed-model check as BLOCKED -- a finding, never a silent pass.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from wt.ftm_export import model_spec
from wt.ftm_export.idfields import parse_node_ids


# --------------------------------------------------------------------------- #
# (a) model validation
# --------------------------------------------------------------------------- #
@dataclass
class ModelValidation:
    available: bool
    model_source: str
    n_entities: int = 0
    n_props_checked: int = 0
    offenders: list = field(default_factory=list)   # (entity_id, schema, prop, why)
    # range check, REPORT-ONLY: an entity reference whose target's
    # schema is not the property's range in the installed model. Never changes `ok`.
    n_refs_checked: int = 0
    range_offenders: list = field(default_factory=list)  # (entity_id, schema, prop, why)

    @property
    def ok(self) -> bool:
        return self.available and not self.offenders

    def text(self) -> str:
        if not self.available:
            return (f"MODEL VALIDATION: BLOCKED -- {self.model_source}. Emitted "
                    "Schema:property NOT checked against the installed model "
                    "(checked against the signed schema-map spec instead). "
                    "Re-run inside the Docker env (or host ICU-degraded).\n")
        head = (f"MODEL VALIDATION: {'PASS' if self.ok else 'FAIL'} -- "
                f"{self.n_entities} entities, {self.n_props_checked} props checked "
                f"against {self.model_source}; {len(self.offenders)} offenders\n")
        rng = (f"RANGE CHECK (report-only): {self.n_refs_checked} entity references "
               f"checked, {len(self.range_offenders)} outside their property's range\n")
        return head + "".join(
            f"  [BAD] {eid} {sch}:{prop} -- {why}\n"
            for eid, sch, prop, why in self.offenders[:50]) + rng + "".join(
            f"  [RANGE] {eid} {sch}:{prop} -- {why}\n"
            for eid, sch, prop, why in self.range_offenders[:50])


def _installed_model():
    try:
        import importlib.metadata as md
        from followthemoney import model
        try:
            ver = md.version("followthemoney")
        except Exception:
            ver = "?"
        return model, f"followthemoney=={ver}"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _spec_props() -> dict:
    """schema -> set(prop) from the signed map (fallback reference)."""
    d: dict = {}
    for sch, prop in model_spec.GATE_PROPS:
        d.setdefault(sch, set()).add(prop)
    # endpoints + role/proof that the projector emits
    for sch, (s, t) in model_spec.EDGE_ENDPOINTS.items():
        d.setdefault(sch, set()).update({s, t, "startDate", "endDate", "date",
                                         "proof", "role", "amount", "currency",
                                         "status",
                                         # C3 (Ownership only emits it)
                                         "sharesValue"})
    for sch in ("Company", "Organization", "PublicBody", "Person", "Position",
                "Security", "BankAccount", "RealEstate", "Asset", "Event"):
        d.setdefault(sch, set()).update({"name", "alias", "proof", "jurisdiction",
                                         "incorporationDate", "leiCode", "cikCode",
                                         "irsCode", "taxNumber", "uniqueEntityId",
                                         "registrationNumber", "ticker", "organization",
                                         # native 1:1 identifier props
                                         "vatCode", "cageCode", "wikidataId",
                                         "dunsCode", "isin", "giiNumber", "isinCode",
                                         # descriptive LegalEntity props
                                         "classification", "legalForm", "status",
                                         # Tier C node props (C1/C2)
                                         "country", "amountUsd"})
    d.setdefault("Document", set()).update({"title", "sourceUrl", "publishedAt",
                                            "contentHash"})
    return d


def validate_entities(entities: list) -> ModelValidation:
    model, src = _installed_model()
    if model is None:
        # fall back to the spec; record installed-model as blocked
        spec = _spec_props()
        offenders = []
        nprop = 0
        for e in entities:
            sch = e["schema"]
            allowed = spec.get(sch)
            for prop in e.get("properties", {}):
                nprop += 1
                if allowed is not None and prop not in allowed:
                    offenders.append((e["id"], sch, prop, "not in schema-map spec"))
        mv = ModelValidation(False, src, len(entities), nprop, offenders)
        return mv

    offenders = []
    nprop = 0
    for e in entities:
        sch_obj = model.get(e["schema"])
        if sch_obj is None:
            offenders.append((e["id"], e["schema"], "*", "schema not in model"))
            continue
        for prop, vals in e.get("properties", {}).items():
            nprop += 1
            if prop not in sch_obj.properties:
                offenders.append((e["id"], e["schema"], prop, "prop not on schema"))
    nref, range_bad = _range_check(model, entities)
    return ModelValidation(True, src, len(entities), nprop, offenders, nref, range_bad)


def _range_check(model, entities: list):
    """(references checked, offenders): every entity-typed value whose target is in the
    export, against the property's range in the installed model. A reference to an entity
    outside the export is not checked (it has no schema here)."""
    schema_of = {e["id"]: e["schema"] for e in entities}
    nref, bad = 0, []
    for e in entities:
        sch_obj = model.get(e["schema"])
        if sch_obj is None:
            continue
        for prop, vals in e.get("properties", {}).items():
            p = sch_obj.properties.get(prop)
            rng = getattr(p, "range", None) if p is not None else None
            if rng is None or getattr(p.type, "name", "") != "entity":
                continue
            for v in vals:
                ts = schema_of.get(v)
                t_obj = model.get(ts) if ts else None
                if t_obj is None:
                    continue
                nref += 1
                if not t_obj.is_a(rng.name):
                    bad.append((e["id"], e["schema"], prop, f"range {rng.name} <- {ts} ({v})"))
    return nref, bad


# --------------------------------------------------------------------------- #
# (b) parity report  (canon <-> FtM <-> Neo4j)
# --------------------------------------------------------------------------- #
@dataclass
class ParityReport:
    rows: dict
    text_report: str


_ID_KEYS = ("leiCode", "registrationNumber", "taxNumber", "external_ids")


def _org_is_id_keyable(node: dict) -> bool:
    if (node.get("leiCode") or "").strip():
        return True
    if (node.get("taxNumber") or "").strip():
        return True
    ids = parse_node_ids(node)
    if ids["cik"] or ids["uei"] or ids["ein"] or ids["lei"]:
        return True
    if ids.get("native"):     # a dedicated native identifier (vat/cage/wikidata/...)
        return True
    # an authority-issued id (CRD/SEC#/FEC/PFID/SoS) -> bare registrationNumber + Identification
    return bool(ids["idents"])


def ftm_node_schemas() -> frozenset:
    """The FtM schemata the parity report counts as node entities: every schema the
    projector gates (an emitted schema must be in GATE_SCHEMATA, which the live gate checks),
    less the edge schemata and the Document and Identification entities the report counts on
    lines of their own. Derived, not listed, so a node schema the projector learns to emit
    joins the count with it; a hand-written set would have to be kept in step by hand."""
    return frozenset(model_spec.GATE_SCHEMATA) - set(model_spec.EDGE_ENDPOINTS) - {
        "Document", "Identification"}


def build_parity(sg, export, neo4j_counts: dict | None = None) -> ParityReport:
    """sg: dossier Subgraph (canon side). export: ExportResult (FtM side).
    neo4j_counts: optional dict injected from a live read-only Cypher run."""
    neo4j_counts = neo4j_counts or {}

    canon_node_mix = Counter(n["schema"] for n in sg.nodes.values())
    ftm_mix = Counter(e["schema"] for e in export.entities)

    orgs = [n for n in sg.nodes.values() if n["schema"] == "Organization"]
    id_keyable = [n for n in orgs if _org_is_id_keyable(n)]
    name_only = [n for n in orgs if not _org_is_id_keyable(n)]

    # fidelity check #8: name-only orgs must export WITHOUT an id-match prop.
    name_only_ids = {model_spec.entity_id(n["id"]) for n in name_only}
    id_props = {"leiCode", "cikCode", "irsCode", "taxNumber", "uniqueEntityId"}
    leaked = []
    for e in export.entities:
        if e["id"] in name_only_ids:
            bad = id_props & set(e.get("properties", {}))
            if bad:
                leaked.append((e["id"], sorted(bad)))

    node_schemas = ftm_node_schemas()
    ftm_edge_schemas = set(model_spec.EDGE_ENDPOINTS)
    ftm_nodes = sum(v for k, v in ftm_mix.items() if k in node_schemas)
    ftm_edges = sum(v for k, v in ftm_mix.items() if k in ftm_edge_schemas)
    ftm_docs = ftm_mix.get("Document", 0)

    # canon org -> FtM company/publicbody/organization reconciliation
    canon_orgs = canon_node_mix.get("Organization", 0)
    ftm_org_family = (ftm_mix.get("Company", 0) + ftm_mix.get("PublicBody", 0)
                      + ftm_mix.get("Organization", 0))
    materialized_positions = sum(1 for e in export.entities
                                 if e["schema"] == "Position")
    identifications = sum(1 for e in export.entities
                          if e["schema"] == "Identification")

    L = []
    L.append("PARITY REPORT -- canon <-> FtM <-> Neo4j  (anchor "
             f"{export.anchor})\n")
    L.append("=" * 70 + "\n\n")
    L.append("ENTITY COUNTS\n")
    L.append(f"  canon subgraph nodes (endpoints) : {len(sg.nodes)}\n")
    L.append(f"  canon node schema mix            : {dict(canon_node_mix)}\n")
    L.append(f"  canon core edges / leaf edges    : {len(sg.core_edges)} / {len(sg.leaf_edges)}\n")
    L.append(f"  canon documents cited            : {len(sg.documents)}\n\n")
    L.append(f"  FtM entities total               : {len(export.entities)}\n")
    L.append(f"  FtM node entities                : {ftm_nodes}\n")
    L.append(f"  FtM edge entities                : {ftm_edges}\n")
    L.append(f"  FtM Document entities            : {ftm_docs}\n")
    L.append(f"  FtM schema mix                   : {dict(ftm_mix)}\n")
    L.append(f"  Positions materialized (Occupancy): {materialized_positions}\n")
    L.append(f"  Identifications (CRD/SEC#/FEC/...): {identifications}\n\n")

    L.append("RECONCILIATION (canon -> FtM)\n")
    L.append(f"  canon Organization {canon_orgs} -> FtM Company "
             f"{ftm_mix.get('Company',0)} + PublicBody {ftm_mix.get('PublicBody',0)} "
             f"+ Organization {ftm_mix.get('Organization',0)} = {ftm_org_family}  "
             f"[{'OK' if ftm_org_family==canon_orgs else 'MISMATCH'}]\n")
    L.append(f"  canon Person {canon_node_mix.get('Person',0)} -> FtM Person "
             f"{ftm_mix.get('Person',0)}  "
             f"[{'OK' if ftm_mix.get('Person',0)==canon_node_mix.get('Person',0) else 'MISMATCH'}]\n")
    L.append(f"  canon Security {canon_node_mix.get('Security',0)} -> FtM "
             f"Security {ftm_mix.get('Security',0)} + BankAccount "
             f"{ftm_mix.get('BankAccount',0)} + RealEstate {ftm_mix.get('RealEstate',0)} "
             f"+ Asset {ftm_mix.get('Asset',0)}\n")
    total_edges = len(sg.core_edges) + len(sg.leaf_edges)
    skipped = export.stats.get("edges_skipped", 0)
    folded = export.stats.get("edges_folded", 0)
    # an ownership edge into a wallet folds into CryptoWallet:holder (map 1a, 2026-10-04)
    wallet_folded = export.stats.get("edges_folded_wallet_holder", 0)
    # an issuer edge folds into License:authority, and an organizer edge into
    # Event:organizer; neither emits an edge entity, so each adds back
    license_folded = export.stats.get("edges_folded_license_authority", 0)
    organizer_folded = export.stats.get("edges_folded_event_organizer", 0)
    all_folded = folded + wallet_folded + license_folded + organizer_folded
    edge_reconcile_ok = ftm_edges + skipped + all_folded == total_edges
    L.append(f"  canon edges {total_edges} -> FtM edge entities {ftm_edges} "
             f"+ {folded} folded (Event:involved) + {wallet_folded} folded "
             f"(CryptoWallet:holder) + {license_folded} folded (License:authority) "
             f"+ {organizer_folded} folded (Event:organizer) + {skipped} skipped (non-node "
             f"endpoints) = {ftm_edges + all_folded + skipped}  "
             f"[{'OK' if edge_reconcile_ok else 'MISMATCH'}]\n\n")

    L.append("EXTERNAL-ID COVERAGE (the faithfully-exportable vs display-only split)\n")
    pct = (100.0 * len(id_keyable) / len(orgs)) if orgs else 0.0
    L.append(f"  neighbor Organizations           : {len(orgs)}\n")
    L.append(f"  ID-keyable (FtM xref-able)       : {len(id_keyable)} ({pct:.0f}%)\n")
    L.append(f"  NAME-ONLY (display-only)         : {len(name_only)} ({100-pct:.0f}%)\n")
    L.append("  -> name-only orgs export display-only; NEVER name-matched on "
             "export (fidelity check #8).\n")
    L.append(f"  fidelity check #8 (no id-prop leaked onto a name-only org): "
             f"{'PASS' if not leaked else 'FAIL ' + str(leaked[:5])}\n\n")

    L.append("NEO4J PARITY (read-only projection; injected from live Cypher)\n")
    if neo4j_counts:
        for k, v in neo4j_counts.items():
            L.append(f"  {k:32s} : {v}\n")
    else:
        L.append("  (not injected this run -- run the lt-neo4j read-cypher "
                 "counts and reconcile; Neo4j renders all neighbors for DISPLAY, "
                 "FtM ID-keys only the ~30%).\n")

    rows = {
        "canon_nodes": len(sg.nodes), "canon_core": len(sg.core_edges),
        "canon_leaf": len(sg.leaf_edges), "canon_docs": len(sg.documents),
        "ftm_entities": len(export.entities), "ftm_nodes": ftm_nodes,
        "ftm_edges": ftm_edges, "ftm_docs": ftm_docs,
        "ftm_mix": dict(ftm_mix), "orgs": len(orgs),
        "identifications": identifications,
        "id_keyable": len(id_keyable), "name_only": len(name_only),
        "fidelity8_pass": not leaked, "org_reconcile_ok": ftm_org_family == canon_orgs,
        "edges_skipped": skipped, "edges_folded": folded,
        "edges_folded_wallet_holder": wallet_folded,
        "edges_folded_license_authority": license_folded,
        "edges_folded_event_organizer": organizer_folded,
        "edge_reconcile_ok": edge_reconcile_ok,
        "materialized_positions": materialized_positions,
        "neo4j": neo4j_counts,
    }
    return ParityReport(rows=rows, text_report="".join(L))
