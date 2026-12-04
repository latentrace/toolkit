"""Section-level analytical counts - the analytical layer over the flat claim sheet.

the 2026-06-16 feedback was "the dossier is a flat claim *list*;
make it *analytical*." Every number emitted here is a tally of claim-sheet rows
(fidelity #2/#4 - the counts trace to the sheet). The SAME format functions are
imported by render.py (to emit the lines) and fidelity.py (to recompute and
assert counts == sheet) - one source of truth, no drift.

All output is ASCII (Windows cp1252 terminal lane). None of the formatted lines
start with '[[' or '> ', so they are NOT captured as rendered claims by
claims.rendered_statements() - they are section metadata, not subject-claims.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from wt.dossier import classify
from wt.dossier.loader import Subgraph

# chip -> short source-type label, in display order. Do-Not-Publish shown only if
# present. Source-type vocabulary: Primary / Secondary / Inferred.
_CHIP_LABEL = (
    ("[[Primary]]", "Primary"),
    ("[[Secondary]]", "Secondary"),
    ("[[Inferred]]", "Inferred"),
    ("[[Do Not Publish]]", "withheld"),
)
_TOP_CATEGORIES = 5      # max relationship-categories named on a count line

# Deterministic, descriptive "so what" templates - a labeled inference about what
# the RECORD documents, never a verdict or advocacy (fidelity #6). Each uses only
# numbers already on the section's count line (sc.total / sc.overseas), so the
# figures trace. {total} and {overseas} are the only substitutions.
_SOWHAT = {
    classify.HOLDING: (
        "The record associates the subject with {total} holding, fund, and "
        "position entities, {overseas} of them carrying an overseas or offshore "
        "signal."),
    classify.BOARD_SEAT: (
        "The record documents {total} organizational and nonprofit affiliations "
        "in the subject's network."),
    classify.DONATION: (
        "The campaign-finance record documents {total} political contributions "
        "attributed to the subject."),
    classify.APPOINTMENT: (
        "The record documents {total} appointment, nomination, or office ties "
        "between the subject and public bodies."),
    classify.COURT: (
        "The record documents {total} adverse or investigative items that name "
        "the subject."),
    classify.RELATIONSHIP: (
        "The record maps {total} documented relationships linking the subject to "
        "other entities."),
}


@dataclass
class SectionCount:
    claim_type: str
    total: int
    tiers: list        # [(label, n), ...] non-zero, in _CHIP_LABEL order
    categories: list   # [(verb, n), ...] sorted by -n then verb
    overseas: int      # distinct overseas neighbours (HOLDINGS only; else 0)
    donation_total: int = 0      # USD across sourced+tagged contributions (DONATIONS only)
    donation_sourced: int = 0    # count of contributions carrying amount + source_id


@dataclass
class Footprint:
    total: int         # distinct overseas/offshore HOLDINGS neighbours
    cayman: int
    lux: int
    other: int


def _edge_verb_map(sg: Subgraph) -> dict:
    """edge_id -> relationship_canonical over core + leaf edges (the row's verb)."""
    m = {}
    for e in sg.core_edges:
        m[e["edge_id"]] = e["relationship_canonical"]
    for e in sg.leaf_edges:
        m[e["edge_id"]] = e["relationship_canonical"]
    return m


def _neighbor_id(sg: Subgraph, row: dict) -> str:
    a, _, b = row["node_ids"].partition(";")
    return b if a == sg.anchor else a


def present_claim_types(rows) -> list:
    """Claim types with >=1 row, in SECTION_ORDER order - the sections render emits
    a count + so-what line for (and fidelity recomputes)."""
    present = {r["claim_type"] for r in rows}
    return [ct for ct, _ in classify.SECTION_ORDER if ct in present]


def overseas_node_ids(sg: Subgraph) -> set:
    """Ids of subgraph nodes the overseas/offshore classifier flags (positive
    signal only - see classify.is_overseas)."""
    return {nid for nid, n in sg.nodes.items() if classify.is_overseas(n)}


def section_count(rows, sg: Subgraph, claim_type: str, overseas_ids=None) -> SectionCount:
    """Tally one section from the claim rows (the sheet). overseas_ids supplied
    only for HOLDINGS; distinct overseas neighbours are then counted."""
    sel = [r for r in rows if r["claim_type"] == claim_type]
    verbs = _edge_verb_map(sg)
    chip_ctr = Counter(r["chip"] for r in sel)
    tiers = [(label, chip_ctr[chip]) for chip, label in _CHIP_LABEL if chip_ctr[chip]]
    cat_ctr = Counter(verbs.get(r["edge_ids"], "?") for r in sel)
    categories = sorted(cat_ctr.items(), key=lambda kv: (-kv[1], kv[0]))
    ov = 0
    if overseas_ids is not None:
        ov = len({_neighbor_id(sg, r) for r in sel} & overseas_ids)
    dtot = dsourced = 0
    if claim_type == classify.DONATION:
        dtot, dsourced, _ = donation_amounts(sg)
    return SectionCount(claim_type, len(sel), tiers, categories, ov,
                        donation_total=dtot, donation_sourced=dsourced)


def donation_amounts(sg: Subgraph):
    """(total_usd, n_sourced, n_total) over the subject's donation edges. A figure
    counts ONLY when the FEC tag carries an amount AND the edge is sourced (the
    fidelity-#4 rule); a tag-less / unsourced donation is not summed (count-only)."""
    don = [e for e in sg.core_edges
           if e["relationship_canonical"] in classify.DONATION_VERBS]
    total = sourced = 0
    for e in don:
        amt = classify.parse_fec_amount(e.get("notes"))
        if amt is not None and (e.get("source_ids") or "").strip():
            total += amt
            sourced += 1
    return total, sourced, len(don)


def overseas_footprint(rows, sg: Subgraph, overseas_ids: set) -> Footprint:
    """Cayman vs Lux/SICAV-RAIF vs other breakdown of the overseas HOLDINGS
    neighbours (the 'Overseas / Offshore footprint' callout)."""
    sel = [r for r in rows if r["claim_type"] == classify.HOLDING]
    neigh = {_neighbor_id(sg, r) for r in sel} & overseas_ids
    cay = lux = oth = 0
    for nid in neigh:
        kind = classify.overseas_kind(sg.nodes[nid])
        if kind == "cayman":
            cay += 1
        elif kind == "lux":
            lux += 1
        else:
            oth += 1
    return Footprint(total=len(neigh), cayman=cay, lux=lux, other=oth)


# --- formatting (shared by render + fidelity; ASCII; never starts '[[' or '> ') -

# Section commentary marker. The so-what line opens with a chip but is labeled
# inference about the RECORD - the renderer's claim-tracing extraction skips any line
# carrying this marker (claims._body_chip_lines), so a so-what is never mistaken for a
# subject-claim. Bold (no italics) per the drop-italics rule.
SOWHAT_LEAD = "**So what:**"


def format_count_line(sc: SectionCount) -> str:
    tiers = ", ".join(f"{n} {label}" for label, n in sc.tiers) or "0"
    cats = sc.categories[:_TOP_CATEGORIES]
    # relations in plain English: "858 positions held", never the
    # raw "HELD_POSITION_AT 858" (design spec s5).
    cat_str = ", ".join(f"{n} {classify.relation_label(v)}" for v, n in cats)
    if len(sc.categories) > _TOP_CATEGORIES:
        cat_str += f", +{len(sc.categories) - _TOP_CATEGORIES} more"
    line = f"{sc.total} records: {tiers}; relations: {cat_str}"
    if sc.claim_type == classify.HOLDING:
        line += f"; {sc.overseas} overseas/offshore"
    if sc.claim_type == classify.DONATION and sc.donation_total:
        line += (f"; {classify.fmt_usd(sc.donation_total)} total across "
                 f"{sc.donation_sourced} sourced")
    return line


def format_sowhat_line(sc: SectionCount, override: str = "") -> str:
    """The labeled-inference so-what. `override` (a synthesis sidecar so-what) is
    used verbatim when present; else the deterministic template (numbers trace to the
    section count). Always [[Inferred]]-labeled (fidelity #3)."""
    if override:
        body = override
    else:
        body = _SOWHAT[sc.claim_type].format(total=sc.total, overseas=sc.overseas)
        if sc.claim_type == classify.DONATION and sc.donation_total:
            body = (body[:-1] + f", totaling {classify.fmt_usd(sc.donation_total)} "
                    f"across {sc.donation_sourced} sourced contributions.")
    return f"[[Inferred]] {SOWHAT_LEAD} {body}"


def format_footprint_lines(fp: Footprint, overseas_so_what: str = "") -> list:
    """The 'Overseas / Offshore footprint' block (a '### ' subheader + a count line +
    a labeled so-what). No italics (bold lead on the so-what); the
    sidecar may override the so-what with the offshore-plus-SWF lead-in (a
    sovereign-wealth inference rendered [[Inferred]], design spec s5); the
    default stays the count-traceable line. render and fidelity pass the SAME
    override so the recompute matches (one source of truth)."""
    count = (f"{fp.total} vehicles with an overseas/offshore signal: "
             f"{fp.cayman + fp.lux} in two offshore-fund families, "
             f"{fp.other} other")
    body = overseas_so_what or (
        f"{fp.total} of the subject's disclosed holdings register a non-US or "
        "offshore-form signal in the record.")
    sowhat = f"[[Inferred]] {SOWHAT_LEAD} {body}"
    return ["### Overseas / Offshore footprint", count, sowhat]


# --- (e) Source Coverage: OGE primary disclosure + sweeps ----------------------

@dataclass
class OGEDisclosure:
    holdings: int      # HOLDINGS claim rows whose source_ids cite an OGE primary doc
    overseas: int      # the overseas/offshore subset of those holdings
    as_of: str         # the filing as_of (the ethics filing's date)
    docs: list         # the OGE docs present in the subgraph


def oge_disclosure(rows, sg: Subgraph, overseas_ids: set) -> OGEDisclosure:
    """The OGE 278e / Senate ethics-agreement primary-disclosure tally (feature e,
    part 1) - declared from canon provenance, NOT a checker sweep. Counts the
    HOLDINGS claim rows whose source_ids cite an OGE primary doc, the overseas
    subset, and the filing as_of (that filing's date). Every number traces to
    the OGE source_ids (fidelity #4)."""
    oge = classify.OGE_PRIMARY_DOCS
    sel = [r for r in rows if r["claim_type"] == classify.HOLDING
           and (oge & set(r["source_ids"].split(";")))]
    overseas = len({_neighbor_id(sg, r) for r in sel} & overseas_ids)
    as_of = (sg.documents.get(classify.OGE_AS_OF_DOC) or {}).get("date", "")
    docs = sorted(d for d in oge if d in sg.documents)
    return OGEDisclosure(len(sel), overseas, as_of, docs)


def format_oge_lines(d: OGEDisclosure) -> list:
    """The 'Primary disclosure (the basis)' block. Italic metadata lines (never
    captured as a subject-claim); figures trace to the OGE source_ids."""
    docs = ", ".join(d.docs) if d.docs else "OGE filings"
    line = (f"Financial-disclosure filing ({docs}) -- PRESENT. {d.holdings} disclosed holdings "
            f"trace to these primary filings ({d.overseas} carrying an "
            f"overseas/offshore signal); filed as_of {d.as_of}.")
    return ["### Primary disclosure (the basis)", line]


def _coverage_short_name(source: str) -> str:
    """The source's short name (the token before the ' -- ' description)."""
    return (source or "?").split(" -- ", 1)[0].strip()


def coverage_split(coverage_rows):
    """(held, absent) short source names by verdict - PRESENT = a record found and
    held; ABSENT = searched and proven zero. Deterministic (matrix order)."""
    held = [_coverage_short_name(r.get("source", "")) for r in coverage_rows
            if (r.get("verdict") or "").strip().upper() == "PRESENT"]
    absent = [_coverage_short_name(r.get("source", "")) for r in coverage_rows
              if (r.get("verdict") or "").strip().upper() == "ABSENT"]
    return held, absent


def format_coverage_sowhat(coverage_rows) -> str:
    """The Coverage-and-gaps so-what opener (design spec s5: an honesty box). Counts
    trace to the matrix verdict split; always [[Inferred]]-labeled."""
    if not coverage_rows:
        return (f"[[Inferred]] {SOWHAT_LEAD} This section states what the file holds a "
                "primary record for. No corroboration sweep is on record for this "
                "subject, so the gaps below are not yet characterized.")
    held, absent = coverage_split(coverage_rows)
    n = len(coverage_rows)
    return (f"[[Inferred]] {SOWHAT_LEAD} Of {n} corroboration sources swept, "
            f"{len(held)} returned a record the file holds and {len(absent)} were "
            "searched and proven zero. The gaps are stated, not hidden: an absence "
            "here is a documented proven-zero, not an untested claim.")


def format_coverage_summary(coverage_rows) -> list:
    """The short Coverage-and-gaps box (design spec s5): which sweeps hold a record,
    which were proven zero, and a pointer to the internal full matrix. Replaces the
    verbose per-source matrix in the rendered dossier; the figures trace to the
    matrix verdict split (the fidelity fold recomputes and asserts presence)."""
    if not coverage_rows:
        return []
    held, absent = coverage_split(coverage_rows)
    held_s = ", ".join(held) if held else "none"
    absent_s = ", ".join(absent) if absent else "none"
    return [
        "### Coverage and gaps",
        f"Records found and held ({len(held)} of {len(coverage_rows)} sources): {held_s}.",
        f"Searched and proven zero ({len(absent)} of {len(coverage_rows)} sources): {absent_s}.",
        "The full per-source coverage matrix is retained as an internal QA artifact "
        "(coverage_matrix.csv), not reproduced here.",
    ]


# --- (f) litigation overlay summary --------------------------------------------

@dataclass
class LitigationSummary:
    cases: int
    via: str            # the controlled-org litigant name
    tiers: list         # [(tier, n)] capture-depth, gt/corr/tent/lead order
    roles: list         # [(role, n)] by -n then role
    dispo_recorded: int
    dispo_pending: int
    favorable: int      # recorded dispositions resolved for the defense (dismissal/judgment)
    firms: int          # distinct law firms (REPRESENTED_BY -> Org)
    counsel: int        # distinct lead counsel (REPRESENTED_BY -> Person)


_LIT_TIER_ORDER = ("ground_truth", "corroborated", "tentative", "lead")

# A recorded disposition resolved FOR THE DEFENSE: a dismissal, a judgment for the
# defendant, or a terminated appeal. Documented heuristic over the recorded
# disposition text (deterministic; a "did not settle"/pending outcome is excluded).
_FAVORABLE_DISPO = re.compile(
    r"dismiss|judgment for defendant|terminated|in favor of", re.IGNORECASE)


def _is_favorable_dispo(d: str) -> bool:
    dl = (d or "").lower()
    if not dl or "pending" in dl:
        return False
    return bool(_FAVORABLE_DISPO.search(dl))


def litigation_summary(sg: Subgraph) -> LitigationSummary:
    """Tally the litigation overlay (feature f): cases, capture-depth tier
    mix, role mix, disposition split, the count resolved for the defense, and the
    firm/counsel enabler counts."""
    party = sg.lit_party_edges
    tier_ctr = Counter(e["tier"] for e in party)
    tiers = [(t, tier_ctr[t]) for t in _LIT_TIER_ORDER if tier_ctr[t]]
    role_ctr = Counter(e["relationship_canonical"] for e in party)
    roles = sorted(role_ctr.items(), key=lambda kv: (-kv[1], kv[0]))
    recorded = pending = favorable = 0
    for e in party:
        d = classify.disposition(sg.lit_nodes.get(e["target"]))
        if not d:
            continue
        if "pending" in d.lower():
            pending += 1
        else:
            recorded += 1
            if _is_favorable_dispo(d):
                favorable += 1
    firms = {e["target"] for e in sg.lit_rep_edges
             if (sg.lit_nodes.get(e["target"]) or {}).get("schema") == "Organization"}
    counsel = {e["target"] for e in sg.lit_rep_edges
               if (sg.lit_nodes.get(e["target"]) or {}).get("schema") == "Person"}
    via = ""
    if party:
        via_id = Counter(e["source"] for e in party).most_common(1)[0][0]
        via = sg.display_name(via_id)
    return LitigationSummary(len(party), via, tiers, roles, recorded, pending,
                             favorable, len(firms), len(counsel))


def format_litigation_count_line(s: LitigationSummary) -> str:
    """The litigation rollup stat line: count, disposition split, and
    how many recorded dispositions resolved for the defense. No per-docket list."""
    return (f"{s.cases} cases on record (court dockets), litigant {s.via}: "
            f"{s.dispo_recorded} dispositions recorded ({s.favorable} dismissals or "
            f"judgments for the defense), {s.dispo_pending} pending a docket read.")


def format_litigation_patterns_line(s: LitigationSummary) -> str:
    """The litigation patterns line: capture-depth, the role mix, and
    the enabler counts (the FACIL context), in plain English. Section metadata, never
    a subject-claim (does not open '[[' or '> ' and carries no '(src:')."""
    tiers = ", ".join(f"{n} {t}" for t, n in s.tiers)
    roles = ", ".join(f"{n} {classify.relation_label(r)}" for r, n in s.roles)
    return (f"Patterns: roles {roles}; capture depth {tiers}; enablers {s.firms} law "
            f"firms and {s.counsel} named lead counsel of record.")


def format_litigation_sowhat_line(s: LitigationSummary, override: str = "") -> str:
    """The litigation so-what. `override` (a synthesis sidecar's court.litigation_so_what)
    is used verbatim when present - the personal-litigation footprint (P5) is sidecar
    prose, not a canon-derivable template - else the deterministic firm-level template
    (numbers trace to the summary). Always [[Inferred]]-labeled (fidelity #3)."""
    if override:
        return f"[[Inferred]] {SOWHAT_LEAD} {override}"
    return (f"[[Inferred]] {SOWHAT_LEAD} The record places {s.via}, the entity the "
            f"subject controls, as a party in {s.cases} docketed matters -- a "
            f"firm-level litigation footprint surfaced through the holdings spine.")


# --- the donations table ---------------------------------------

@dataclass
class DonationRow:
    date_key: tuple        # parse_date_key of startDate, or None (sorts last)
    date: str              # display date (ISO)
    recipient: str         # target node display name
    amount: int            # parsed FEC amount (USD)
    note: str              # synthesis Note column (sidecar), or ""
    edge_id: str
    source_ids: list


def donation_table(sg: Subgraph, notes: dict | None = None) -> list:
    """The donations table rows (Date|Recipient|Amount|Note), one per sourced+tagged
    DONATED_TO edge, sorted recent->oldest (date desc, then amount desc, then edge_id
    for determinism). date/recipient/amount are canon; Note is synthesis (sidecar,
    keyed by target node id) or blank. Untagged/unsourced donations are dropped (same
    rule as the donation total - every rendered $ traces)."""
    notes = notes or {}
    rows = []
    for e in sg.core_edges:
        if e["relationship_canonical"] not in classify.DONATION_VERBS:
            continue
        amt = classify.parse_fec_amount(e.get("notes"))
        sids = [t for t in (e.get("source_ids") or "").replace(",", ";").split(";") if t]
        if amt is None or not sids:
            continue
        tgt = e["target"]
        rows.append(DonationRow(
            date_key=classify.parse_date_key(e.get("startDate")),
            date=classify.display_date(e.get("startDate")),
            recipient=sg.display_name(tgt),
            amount=amt,
            note=notes.get(tgt, ""),
            edge_id=e["edge_id"],
            source_ids=sids,
        ))
    rows.sort(key=lambda r: (
        r.date_key is None,                         # dated first
        tuple(-x for x in (r.date_key or (0, 0, 0))),  # date desc
        -r.amount,                                  # amount desc within a date
        r.edge_id))
    return rows


def format_donation_table(rows: list) -> list:
    """Render the donation rows as a markdown table (Date|Recipient|Amount|Note)."""
    out = ["| Date | Recipient | Amount | Note |", "|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r.date or '-'} | {r.recipient} | "
                   f"{classify.fmt_usd(r.amount)} | {r.note} |")
    return out
