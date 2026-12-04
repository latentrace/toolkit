"""FARA parsing + runtime target discovery (pure, network-free, unit-tested).

API-first: the same functions parse JSON records (a list of dicts with string
keys) as would parse bulk CSV rows later, so column/key auto-mapping is by
normalized substring, never by fixed position — resilient to the moved/
transitioning FARA schema.
"""
import re
_FIELD_RULES = {
    "reg_number":        (("registration", "number"), ("foreign",)),
    "registrant_name":   (("registrant", "name"), ()),
    "foreign_principal": (("foreign", "principal"), ("country", "date", "registration", "address")),
    "country":           (("country",), ()),
    "address":           (("address",), ()),
    "reg_date":          (("registration", "date"), ("foreign", "principal")),
    "term_date":         (("termination",), ()),
    "fees":              (("fee",), ()),
    "services":          (("service",), ()),
}


def _norm(h):
    return re.sub(r"[^a-z0-9]", "", h.lower())


def automap_columns(headers):
    out = {k: None for k in _FIELD_RULES}
    for field, (musts, nots) in _FIELD_RULES.items():
        for h in headers:
            nh = _norm(h)
            if all(m in nh for m in musts) and not any(x in nh for x in nots):
                out[field] = h
                break
    if not out.get("country"):
        out["country"] = next((h for h in headers if "location" in _norm(h)), None)
    return out


def extract_for_registrants(fp_rows, colmap, reg_to_orgid):
    rn, fp = colmap.get("reg_number"), colmap.get("foreign_principal")
    out = []
    for row in fp_rows:
        reg = str(row.get(rn, "") or "").strip()
        if reg not in reg_to_orgid:
            continue
        g = lambda k: str(row.get(colmap.get(k), "") or "").strip() if colmap.get(k) else ""
        out.append({"org_id": reg_to_orgid[reg], "reg_number": reg,
                    "foreign_principal": g("foreign_principal"), "fp_country": g("country"),
                    "fees_total": g("fees"), "services": g("services")})
    return out


# FARA agent-side relationship verbs (source of edge = the agent/registrant),
# constrained to edges whose TARGET is a foreign-principal node — this both adds
# firms wired via CONTRACTED_WITH and drops domestic LOBBIED_FOR noise.
FARA_RELS = {"LOBBIED_FOR", "REGISTERED_FARA_FOR", "CONTRACTED_WITH"}  # NOT REGISTERED_AGENT (Cayman corp-agent homonym)
FP_NODES = set()   # foreign-principal placeholder ids a desk names here


def _fp_targets(nodes):
    """Foreign-principal target set = the SWF placeholders PLUS (since the T2-B
    build re-pointed mis-targeted edges onto real principals) any node classified
    foreign_gov_entity. Tolerates fixtures without a classification column."""
    if "classification" in nodes.columns:
        return FP_NODES | set(nodes[nodes["classification"].fillna("") == "foreign_gov_entity"]["id"])
    return set(FP_NODES)


def discover_targets(nodes, edges, allowlist=frozenset(), extra_ids=frozenset()):
    """Who to look up in FARA, derived from the graph (not a frozen list):
      role==lobbyist  OR  source-side of a FARA edge INTO a foreign-principal node
      OR  curated allowlist/extra.
    The foreign-principal constraint is what separates FARA registrants 
    from domestic lobbying.
    Deliberately NOT all role==revolving_door. Person/Organization only.
    """
    fara = edges[edges["relationship_canonical"].isin(FARA_RELS)
                 & edges["target"].isin(_fp_targets(nodes))]
    agent_src = set(fara["source"])
    lobbyists = set(nodes[nodes["person_role"].fillna("").str.contains("lobbyist")]["id"])
    cand = agent_src | lobbyists | set(allowlist) | set(extra_ids)
    keep = nodes[(nodes["id"].isin(cand)) & (nodes["schema"].isin(["Person", "Organization"]))]
    return list(zip(keep["id"], keep["name"]))
