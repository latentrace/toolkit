"""Runtime claim constraints C1 / C2 - the deterministic half of KO-008.

The lt-editorial-judge SKILL states the recency and evidence rules in prose
(the human backstop). This module is the code half the conventions-as-code work asks
for: two typed, testable checks on the dossier claim-render path that the fidelity
gate folds in, so a stale or uncited present-tense claim is caught deterministically,
not only by review.

  C1 (recency clamp). A present-tense status / role claim (is, holds a position at,
     controls, sits on the board of, a current tie) is a claim about the PRESENT,
     falsified by any intervening status-changing event. So a present-tense claim
     whose only supporting record predates a known status-changing event of the
     subject (an appointment, a divestment, a resignation, a merger / acquisition)
     and which carries NO current confirming record is FLAGGED. A claim whose record
     shows no date at all is unverified on recency and is likewise flagged once the
     subject's status is known to have changed. The textbook trap (the canary here): a 2016 LLC agreement + a 2018 bank know-your-customer
     record narrated as the subject's "current operating role," both predating his
     March-2025 appointment and the 2025 divestment.

  C2 (evidence-required). A present-tense or above-lead claim citing NO record (no
     source_id / structured field) FAILS the gate. A rendered body claim is already
     above lead (lead / tentative are suppressed, see claims.SUPPRESSED_TIERS), so in
     practice this requires every rendered claim to carry a citation.

Granularity. The temporal comparison runs at YEAR granularity. The canon date fields
are dirty (ISO, US M/D/YYYY, year-only, or empty - see classify.parse_date_key), and
a status change and the records that confirm the new status are routinely the same
month (an appointment in March 2025, the disclosure filed February / March 2025). A
day-level cutoff would false-fire on contemporaneous records; a year-level cutoff
catches the real trap (2016 / 2018 records vs a 2025 event) and is robust to the
dirty dates. The deterministic floor is conservative by design; the editorial-judge
review remains the human backstop for sub-year staleness.

Aggregation. Both checks operate on the RENDERED claim statements (the same surface
claims.rendered_statements exposes to the gate) and aggregate across every claim-sheet
row that carries a given statement - a statement is cited if ANY of its rows is cited,
and its newest record is the newest across all of them (the duplicate-safe pattern the
fidelity gate already uses). Read-only; writes nothing.
"""
from __future__ import annotations

from dataclasses import dataclass

from wt.dossier import claims, classify
from wt.dossier.loader import Subgraph, split_ids

# Present-tense status / role verbs: a relationship_canonical whose templated phrase
# asserts a CURRENT status, role, or control - the class an intervening event can
# falsify. Past-tense / event verbs (FOUNDED, RESIGNED, DIVESTED_TO, APPOINTED,
# DONATED_TO, ACQUIRED, ...) are NOT here: they describe a dated act, not a standing
# present state, so the recency clamp does not apply to them.
PRESENT_TENSE_STATUS_VERBS = frozenset({
    "HOLDS_POSITION", "HOLDS", "HOLDS_ASSET", "HOLDS_INTEREST_IN",
    "SPOUSE_HOLDS_ASSET", "OWNS", "CONTROLS", "VEHICLE_FOR",
    "UNDERLYING_ASSET_OF", "BOARD_MEMBER_OF", "DIRECTOR_OF", "TRUSTEE_OF",
    "MEMBER_OF", "ADVISES", "HAS_AGREEMENT_WITH", "HAS_CONFLICT_WITH",
})

# Subject status-changing events: a dated act that can sever or supersede a standing
# present role. Their year is the cutoff a present-tense record must reach to stay
# current.
STATUS_CHANGE_VERBS = frozenset({
    "APPOINTED", "APPOINTED_BY", "NOMINATED", "CONFIRMED_AS",
    "DIVESTED_TO", "RESIGNED", "MERGED_WITH", "ACQUIRED",
})

# Tiers strictly above lead (lead = 0). A rendered body claim is always one of these
# (lead / tentative are suppressed), but the predicate is explicit for faithfulness.
ABOVE_LEAD_TIERS = frozenset({"tentative", "corroborated", "ground_truth"})


@dataclass
class ClaimFlag:
    """One flagged rendered claim (C1 or C2)."""
    claim_id: str
    statement: str
    reason: str


def _year(datestr: str):
    """The 4-digit year of a record / edge date string, or None if absent / unparseable."""
    key = classify.parse_date_key(datestr)
    return key[0] if key else None


def record_years(source_ids, documents) -> list:
    """Sorted distinct years of the records (documents_v2 rows) a claim cites. A
    source_id that does not resolve to a dated document contributes no year - that
    is the "record shows no date" case C1 treats as unverified on recency."""
    years = set()
    for sid in source_ids:
        doc = documents.get(sid)
        if doc:
            y = _year(doc.get("date", ""))
            if y is not None:
                years.add(y)
    return sorted(years)


def status_change_years(sg: Subgraph) -> list:
    """Years of the subject's known status-changing events (appointment / divestment /
    resignation / merger). Read from the event edge's own date (startDate first, then
    its cited records). Deterministic, canon-derived; no fuzzy match."""
    years = set()
    for e in list(sg.core_edges) + list(sg.leaf_edges):
        if e.get("relationship_canonical") not in STATUS_CHANGE_VERBS:
            continue
        y = _year(e.get("startDate", ""))
        if y is None:
            cited = record_years(split_ids(e.get("source_ids", "")), sg.documents)
            y = cited[-1] if cited else None
        if y is not None:
            years.add(y)
    return sorted(years)


def _verb_index(sg: Subgraph) -> dict:
    idx = {}
    for e in list(sg.core_edges) + list(sg.leaf_edges):
        idx[e["edge_id"]] = e.get("relationship_canonical", "")
    return idx


def _rows_by_statement(rows) -> dict:
    out: dict = {}
    for r in rows:
        out.setdefault(r["statement"], []).append(r)
    return out


def _is_present_tense(stmt_rows, verbs) -> bool:
    for r in stmt_rows:
        for eid in split_ids(r.get("edge_ids", "")):
            if verbs.get(eid) in PRESENT_TENSE_STATUS_VERBS:
                return True
    return False


def recency_violations(rows, content_md: str, sg: Subgraph) -> list:
    """C1: rendered present-tense status claims whose newest record predates a known
    subject status-changing event (no current confirming record), or whose records
    carry no date once the subject's status is known to have changed. Returns a list
    of ClaimFlag (empty == clean)."""
    events = status_change_years(sg)
    if not events:
        return []                       # no known status change -> nothing to clamp against
    latest_event = events[-1]
    verbs = _verb_index(sg)
    by_stmt = _rows_by_statement(rows)
    rendered = claims.rendered_statements(content_md)

    flags = []
    for stmt in sorted(rendered):
        stmt_rows = by_stmt.get(stmt, [])
        if not stmt_rows or not _is_present_tense(stmt_rows, verbs):
            continue
        sids = []
        for r in stmt_rows:
            sids += split_ids(r.get("source_ids", ""))
        years = record_years(sids, sg.documents)
        cid = stmt_rows[0]["claim_id"]
        if not years:
            flags.append(ClaimFlag(cid, stmt,
                         f"present-tense role with no dated record; subject status "
                         f"changed (event year(s) {events}) - cite a current record "
                         f"or write 'as of [date]'"))
            continue
        newest = years[-1]
        if any(ev > newest for ev in events):
            later = [ev for ev in events if ev > newest]
            flags.append(ClaimFlag(cid, stmt,
                         f"newest record {newest} predates status-changing event(s) "
                         f"{later} with no current confirming record (latest event "
                         f"{latest_event})"))
    return flags


def evidence_required_violations(rows, content_md: str, sg: Subgraph) -> list:
    """C2: rendered claims that are present-tense OR above-lead and cite NO record
    (every row carrying the statement has empty source_ids). Returns ClaimFlag list."""
    verbs = _verb_index(sg)
    by_stmt = _rows_by_statement(rows)
    rendered = claims.rendered_statements(content_md)

    flags = []
    for stmt in sorted(rendered):
        stmt_rows = by_stmt.get(stmt, [])
        if not stmt_rows:
            continue
        qualifies = (_is_present_tense(stmt_rows, verbs)
                     or any((r.get("tier") or "") in ABOVE_LEAD_TIERS for r in stmt_rows))
        if not qualifies:
            continue
        if any(split_ids(r.get("source_ids", "")) for r in stmt_rows):
            continue                    # at least one row cites a record -> ok
        flags.append(ClaimFlag(stmt_rows[0]["claim_id"], stmt,
                     "present-tense / above-lead claim cites no record (no source_id)"))
    return flags
