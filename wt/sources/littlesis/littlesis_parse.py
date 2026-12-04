"""LittleSis payloads -> normalized records -> staged lead-tier candidates. PURE:
no I/O, no egress, no canon write. Every function is unit-tested on frozen
synthetic fixtures, never live canon.

Contract: a payload whose shape is not the one this
module expects is a SchemaMismatch STOP, never a silently-adapted zero. The
endpoint shapes are prior-knowledge claims verified at the kickoff probe.

Evidence posture (register row 2026-09-01): LittleSis is community-sourced. A
record here is lead-tier discovery/corroboration and NEVER sole evidence for a
canon claim. Everything staged is tier=lead; no merge, no promotion, no mint of
a new node happens in code - counterparts are RANKED for adjudication only.
"""
import re
from urllib.parse import unquote

from wt.sources._base.applyutil import wrap_external

# LittleSis relationship category ids (prior knowledge; verified at the probe -
# an unknown category_id in a live payload is reported, never mapped).
CATEGORY = {
    1: "Position", 2: "Education", 3: "Membership", 4: "Family", 5: "Donation",
    6: "Transaction", 7: "Lobbying", 8: "Social", 9: "Professional",
    10: "Ownership", 11: "Hierarchy", 12: "Generic",
}

# category -> (canonical relationship term, direction). Direction "12" keeps
# LittleSis entity1 -> entity2 as source -> target; "21" swaps them. Flip a category
# to "21" ONLY after the kickoff's live direction check shows the convention inverted. Every term is an EXISTING
# canon vocabulary term (edges_v2 relationship_canonical): no new verb is
# introduced by this module. Education carries None: not staged (no canon term;
# counted in the digest so the drop is visible). Direction conventions for
# Hierarchy/Lobbying/Ownership are kickoff section-5 hazards to verify live.
CATEGORY_TO_CANON = {
    "Position": ("HOLDS_POSITION", "12"),
    "Education": (None, "12"),
    "Membership": ("MEMBER_OF", "12"),
    "Family": ("RELATED_TO", "12"),
    "Donation": ("DONATED_TO", "12"),
    "Transaction": ("TRANSACTED_WITH", "12"),
    # HELD 2026-09-03 (kickoff s5 direction check, run on a local machine). The
    # DIRECTION is confirmed (entity1 = the lobbying actor, entity2 = the party
    # lobbied), but the canon VERB is wrong for the dominant live shape: cat-7
    # rows read "<firm> lobbies/lobbied General Services Administration",
    # where entity2 is the AGENCY LOBBIED, not the client - so LOBBIED_FOR would
    # assert the firm lobbied ON BEHALF OF the agency. LittleSis also uses the
    # category the other way for person->firm rows ("<person> lobbies/
    # lobbied <firm>"), where entity2 IS the employer. Resolving that
    # needs a vocabulary adjudication, not a direction flip, so the category is
    # held out of the batch exactly like Education: counted in the digest,
    # preserved in relationships_raw.csv, re-stageable by a dated amendment.
    "Lobbying": (None, "12"),
    "Social": ("RELATED_TO", "12"),
    "Professional": ("RELATED_TO", "12"),
    "Ownership": ("OWNS", "12"),
    "Hierarchy": ("SUBSIDIARY_OF", "12"),
    "Generic": ("RELATED_TO", "12"),
}

# The standard lead-tier score tuple canon carries on manual lead edges
# (a precedent): Q, R, F, C, confidence_score. Scores are
# extraction-time artifacts; TIER is the authoritative field.
LEAD_SCORES = ("0.35", "0.3", "0.65", "0", "0.286")
LEAD_TYPE = "LITTLESIS_LEAD"     # new lead_type token - surfaced for sign-off in the kickoff
EXTERNAL_ID_SCHEME = "littlesis:entity"   # mirrors the courtlistener:docket:<id> precedent

_LEGAL = {"inc", "corp", "corporation", "co", "company", "llc", "lp", "llp", "plc", "for",
          "ltd", "limited", "the", "of", "and", "&", "group"}
_NONALNUM = re.compile(r"[^a-z0-9 ]+")


class SchemaMismatch(RuntimeError):
    """The payload is not the shape this parser was written for. STOP: re-plan,
    never adapt silently (hydration-kickoff section 3)."""


# --- tokens ------------------------------------------------------------------

def core_tokens(name):
    """Lower-case alnum token set minus legal-form/stop tokens. Distinctive core
    for the seed-vs-hit match; word order is irrelevant by construction."""
    s = _NONALNUM.sub(" ", str(name or "").lower().replace("'", ""))
    toks = {t for t in s.split() if t}
    core = toks - _LEGAL
    return frozenset(core if core else toks)


def ext_to_schema(primary_ext):
    return {"Org": "Organization", "Person": "Person"}.get(str(primary_ext or ""), "")


def seed_schema_key(schema):
    """Canon schema -> the LittleSis side it can match. Events (a litigation, a
    settlement) have no LittleSis counterpart class; they search as Org."""
    s = str(schema or "")
    return "Person" if s == "Person" else "Organization"


# --- payload normalizers -------------------------------------------------------

def _entity_record(item, strict=True):
    if not isinstance(item, dict):
        raise SchemaMismatch("entity item is not an object")
    attrs = item.get("attributes")
    if not isinstance(attrs, dict):
        raise SchemaMismatch("entity item lacks attributes")
    name = attrs.get("name")
    ext = attrs.get("primary_ext")
    ls_id = item.get("id", attrs.get("id"))
    if not isinstance(name, str) or not name.strip():
        raise SchemaMismatch("entity lacks a string name")
    if strict and ext not in ("Org", "Person"):
        raise SchemaMismatch("entity primary_ext not Org/Person: %r" % (ext,))
    try:
        ls_id = int(ls_id)
    except (TypeError, ValueError):
        raise SchemaMismatch("entity id not an integer: %r" % (ls_id,))
    links = item.get("links") if isinstance(item.get("links"), dict) else {}
    url = links.get("self") or "https://littlesis.org/entities/%d" % ls_id
    aliases = attrs.get("aliases") if isinstance(attrs.get("aliases"), list) else []
    types = attrs.get("types") if isinstance(attrs.get("types"), list) else []
    return {
        "ls_id": ls_id, "name": name.strip(), "primary_ext": ext or "",
        "schema": ext_to_schema(ext),
        "blurb": str(attrs.get("blurb") or ""),
        "aliases": [str(a) for a in aliases if isinstance(a, str)],
        "types": [str(t) for t in types if isinstance(t, str)],
        "url": str(url),
    }


# The live /relationships payload carries NO `included` array (verified against
# the 2026-09-03 raw cache: top-level keys are meta+data only). Each relationship
# item instead carries `entity` and `related` permalinks that encode the id, the
# person/org type and a slugged name, e.g.
#   "entity":  "https://littlesis.org/person/000000-Jane_Doe"
#   "related": "https://littlesis.org/org/104-Apple,_Inc."
# `entity` is entity1_id, `related` is entity2_id. Recovering counterpart
# identity from these is what keeps counterpart_candidates from returning an
# empty ranking. The slug is LOSSY (URL-encoded punctuation, dropped
# apostrophes), so a URL-derived record is marked name_source=slug and is
# ALWAYS second to a real `included` record; the reviewer resolves identity from
# the LittleSis page, never from the slug alone.
_PERMALINK = re.compile(r"^https?://littlesis\.org/(person|org)/(\d+)-(.*)$")


def _entity_from_permalink(url):
    """`entity`/`related` permalink -> an _entity_record-shaped dict, or None."""
    m = _PERMALINK.match(str(url or "").strip())
    if not m:
        return None
    kind, ls_id, slug = m.group(1), int(m.group(2)), m.group(3)
    name = unquote(slug).replace("_", " ").strip()
    if not name:
        return None
    ext = "Person" if kind == "person" else "Org"
    return {
        "ls_id": ls_id, "name": name, "primary_ext": ext,
        "schema": ext_to_schema(ext), "blurb": "", "aliases": [], "types": [],
        "url": "https://littlesis.org/%s/%d-%s" % (kind, ls_id, slug),
        "name_source": "slug",
    }


def normalize_search_hits(payload):
    """/entities/search payload -> list of entity records. SchemaMismatch on any
    departure from {data: [ {id, attributes:{name, primary_ext, ...}} ]}."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise SchemaMismatch("search payload lacks a data list")
    return [_entity_record(item) for item in payload["data"]]


def normalize_relationships(pages):
    """List of /relationships page payloads -> (rels, included_by_id).
    SchemaMismatch if a page lacks a data list or a relationship lacks integer
    entity1_id / entity2_id / category_id."""
    rels, included, from_urls = [], {}, {}
    seen = set()
    for payload in pages:
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise SchemaMismatch("relationships payload lacks a data list")
        for item in payload["data"]:
            if not isinstance(item, dict) or not isinstance(item.get("attributes"), dict):
                raise SchemaMismatch("relationship item lacks attributes")
            a = item["attributes"]
            try:
                e1, e2 = int(a.get("entity1_id")), int(a.get("entity2_id"))
                cat = int(a.get("category_id"))
                rid = int(item.get("id", a.get("id")))
            except (TypeError, ValueError):
                raise SchemaMismatch("relationship ids/category not integers")
            if rid in seen:
                continue
            seen.add(rid)
            for key, eid in (("entity", e1), ("related", e2)):
                rec = _entity_from_permalink(item.get(key))
                if rec and rec["ls_id"] == eid:
                    from_urls.setdefault(eid, rec)
            links = item.get("links") if isinstance(item.get("links"), dict) else {}
            rels.append({
                "ls_rel_id": rid, "entity1_id": e1, "entity2_id": e2,
                "category_id": cat, "category": CATEGORY.get(cat, "UNKNOWN_%d" % cat),
                "description1": str(a.get("description1") or ""),
                "description2": str(a.get("description2") or ""),
                "description": str(a.get("description") or ""),
                "amount": a.get("amount"), "currency": str(a.get("currency") or ""),
                "start_date": str(a.get("start_date") or ""),
                "end_date": str(a.get("end_date") or ""),
                "is_current": a.get("is_current"),
                "url": str(links.get("self") or "https://littlesis.org/relationships/%d" % rid),
            })
        inc = payload.get("included")
        if isinstance(inc, list):
            for item in inc:
                if isinstance(item, dict) and item.get("type") not in (None, "entities"):
                    continue
                rec = _entity_record(item, strict=False)
                included.setdefault(rec["ls_id"], rec)
    # `included` records win; permalink-derived records fill the live-shape gap.
    for eid, rec in from_urls.items():
        included.setdefault(eid, rec)
    return rels, included


# --- seed matching -------------------------------------------------------------

def pick_match(seed, hits):
    """Choose the LittleSis entity for a canon seed. seed: {name, schema, aliases}.

    LINK      exactly one hit whose core token set equals the seed's (name or
              alias) and whose primary_ext agrees with the seed schema.
    HOLD      two or more such hits (ambiguous; all listed; never auto-picked).
    REVIEW    no exact hit, but one-sided proper containment of core tokens
              (e.g. seed 'Quillmere Labs' vs hit 'Quillmere') - reviewer decides.
    NO_MATCH  nothing above. A zero on a seed the operator expects to hit is a
              STOP to verify (research-triage), never a result.
    Cross-schema hits (a Person for an Org seed) are never candidates: the
    parent/subsidiary and namesake traps both live there."""
    want = seed_schema_key(seed.get("schema"))
    seed_cores = [core_tokens(seed.get("name", ""))]
    seed_cores += [core_tokens(a) for a in (seed.get("aliases") or []) if a]
    exact, near = [], []
    for h in hits:
        if h["schema"] != want:
            continue
        hcores = [core_tokens(h["name"])] + [core_tokens(a) for a in h["aliases"]]
        if any(sc == hc for sc in seed_cores for hc in hcores if sc):
            exact.append(h)
            continue
        for sc in seed_cores:
            for hc in hcores:
                if sc and hc and sc != hc and (sc < hc or hc < sc):
                    near.append((max(len(hc - sc), len(sc - hc)), h))
                    break
    alts = ";".join("%d:%s" % (h["ls_id"], h["name"]) for h in (exact or [n[1] for n in near]))
    if len(exact) == 1:
        h = exact[0]
        return {"disposition": "LINK", "ls_id": h["ls_id"], "ls_name": h["name"],
                "basis": "core_exact", "alternatives": alts, "url": h["url"]}
    if len(exact) > 1:
        return {"disposition": "HOLD", "ls_id": "", "ls_name": "",
                "basis": "ambiguous_exact:%d" % len(exact), "alternatives": alts, "url": ""}
    if near:
        near.sort(key=lambda n: (n[0], n[1]["ls_id"]))
        h = near[0][1]
        return {"disposition": "REVIEW", "ls_id": h["ls_id"], "ls_name": h["name"],
                "basis": "core_containment", "alternatives": alts, "url": h["url"]}
    return {"disposition": "NO_MATCH", "ls_id": "", "ls_name": "", "basis": "",
            "alternatives": "", "url": ""}


# --- staging builders ----------------------------------------------------------

def _clean_role(text, limit=60):
    s = re.sub(r"[^A-Za-z0-9 ,./()&-]+", " ", str(text or "")).strip()
    return re.sub(r"\s+", " ", s)[:limit]


def _amount_usd(rel):
    amt = rel.get("amount")
    if amt in (None, "", 0, "0"):
        return ""
    cur = (rel.get("currency") or "").upper()
    if cur and cur != "USD":
        return ""
    try:
        return str(int(float(amt)))
    except (TypeError, ValueError):
        return ""


def rel_to_edge(rel, id_map, batch_sid, today, included=None):
    """A LittleSis relationship whose BOTH endpoints resolve to canon node ids ->
    a lead-tier core-edge row (edge_id left blank; minted once at staging).
    Returns None when an endpoint is unmapped or the category has no canon term."""
    term, direction = CATEGORY_TO_CANON.get(rel["category"], (None, "12"))
    if term is None:
        return None
    e1, e2 = rel["entity1_id"], rel["entity2_id"]
    if direction == "21":          # live convention inverted for this category (kickoff s5)
        e1, e2 = e2, e1
    src = id_map.get(e1)
    tgt = id_map.get(e2)
    if not src or not tgt or src == tgt:
        return None
    included = included or {}
    n1 = (included.get(e1) or {}).get("name", str(e1))
    n2 = (included.get(e2) or {}).get("name", str(e2))
    desc = "; ".join(x for x in (rel.get("description1"), rel.get("description2"),
                                 rel.get("description")) if x)
    note = ("[TAG %s: src=%s; URL=%s] LittleSis %s relationship %d (%s -> %s); "
            "community-sourced lead, corroborate before any tier change. %s"
            % (today, batch_sid, rel["url"], rel["category"], rel["ls_rel_id"],
               n1, n2, wrap_external(desc))).strip()
    q, r, f, c, conf = LEAD_SCORES
    amt = _amount_usd(rel)
    return {
        "edge_id": "", "source": src, "target": tgt,
        "relationship_canonical": term,
        "original_verb": "LITTLESIS_" + rel["category"].upper(),
        "role": _clean_role(rel.get("description1")), "post": "",
        "tier": "lead", "Q": q, "R": r, "F": f, "C": c, "confidence_score": conf,
        "source_ids": batch_sid,
        "startDate": rel.get("start_date", ""), "endDate": rel.get("end_date", ""),
        "status": "", "extraction_method": "api", "lead_type": LEAD_TYPE,
        "notes": note,
        "amountUsd": amt, "currency": "USD" if amt else "", "sharesValue": "",
        "ls_rel_id": rel["ls_rel_id"], "ls_category": rel["category"],
    }


def counterpart_candidates(rels, included, id_map):
    """Entities on the far side of the seeds' relationships that are NOT yet
    mapped to canon -> near_miss candidate dicts (cand_id LS<id>), each with a
    degree (how many seed relationships touch it). Ranking input; never a mint."""
    degree, recs = {}, {}
    for rel in rels:
        for eid in (rel["entity1_id"], rel["entity2_id"]):
            if eid in id_map:
                continue
            degree[eid] = degree.get(eid, 0) + 1
            if eid not in recs and eid in included:
                recs[eid] = included[eid]
    out = []
    for eid, rec in recs.items():
        out.append({
            "cand_id": "LS%d" % eid, "name": rec["name"],
            "schema": rec["schema"] or "Organization",
            "external_ids": "%s:%d" % (EXTERNAL_ID_SCHEME, eid),
            "ls_id": eid, "degree": degree.get(eid, 0), "url": rec["url"],
            "blurb": rec.get("blurb", ""), "types": ";".join(rec.get("types", [])),
        })
    out.sort(key=lambda c: (-c["degree"], c["ls_id"]))
    return out


def node_stamp(node_id, ls_id, ls_url, batch_sid, today):
    """UPDATE-addendum row for a LINKed seed: union the LittleSis id into
    external_ids and append a provenance note. Never overwrites a populated field."""
    return {
        "id": node_id,
        "external_ids_add": "%s:%d" % (EXTERNAL_ID_SCHEME, int(ls_id)),
        "notes_add": "[LITTLESIS %s: src=%s; URL=%s] entity linked by exact core-name "
                     "match; community-sourced, lead-tier corroboration only" % (
                         today, batch_sid, ls_url),
    }
