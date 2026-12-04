"""The claim sheet - the deterministic-facts layer the renderer may phrase.

One row per subgraph edge (core + leaf): the full audit trail (every projected
claim), disposable and regenerated each build. content.md renders a filtered,
capped subset; the sheet keeps everything.

Chips are derived from the SOURCE TYPE attached to the edge - never the tier,
never hand-set (the attribution rule extended to the
display layer). has_primary_source -> [[Primary]]; else a resolvable secondary
source -> [[Secondary]]; else -> [[Inferred]]; a legal hold overrides to [[Do Not
Publish]]. The chip rule is a pure function so every branch is unit-testable
without canon. Tier stays the internal corroboration measure and gates
publishability: lead / tentative edges are NOT rendered as chipped body claims
(see SUPPRESSED_TIERS), though they remain in this full sheet.
"""
from __future__ import annotations

import csv
import io
import re

from wt.dossier import classify
from wt.dossier.loader import Subgraph, split_ids

CLAIM_COLUMNS = [
    "claim_id", "subject_anchor", "statement", "claim_type", "node_ids",
    "edge_ids", "source_ids", "tier", "has_primary_source", "chip",
    "section", "evidence_note",
]

# Marker baked into a power-map (relationship) statement whose neighbour has no
# resolvable external id - fidelity check #8 (never ID-match a name-only entity).
UNRESOLVED_MARKER = " (unresolved - name-only entity)"

# Explicit legal-hold / withheld signals (NOT a bare "hold" substring - that
# false-matches HOLDS_ASSET / "holding" / "shareholder" in free-text notes).
_HOLD_RE = re.compile(
    r"\[(legal[_ ]?hold|withheld|do[_ ]?not[_ ]?publish|sealed)\]"
    r"|legal hold|do not publish|under seal|withheld from",
    re.IGNORECASE,
)
_HOLD_STATUS = {"withheld", "sealed", "legal_hold", "do_not_publish", "hold"}

# lead / tentative edges do not render as chipped body claims: tier gates
# publishability, so an unconfirmed edge never wears a source-type chip (design
# spec 2026-06-17 s1). They stay in the full claim sheet (the audit trail) and may
# surface only in a section's "what we don't yet know" line, never as a claim.
SUPPRESSED_TIERS = frozenset({"lead", "tentative"})

# The publishable ALLOWLIST (2026-08-05): renders_as_claim keys on this, not on
# SUPPRESSED_TIERS, so a blank, typo'd, or novel tier value fails CLOSED (suppressed
# and kept in the sheet) instead of publishing -- the same conservative posture
# classify.py takes on unknown doc_types and verbs. SUPPRESSED_TIERS stays as the
# named lead/tentative pair for the "what we don't yet know" lane.
PUBLISHABLE_TIERS = frozenset({"corroborated", "ground_truth"})


def renders_as_claim(row) -> bool:
    """The single selection point (shared by render.py): a claim-sheet row renders
    as a chipped body claim iff its tier is on the publishable allowlist
    (corroborated / ground_truth). Anything else -- lead, tentative, blank, or an
    off-ladder value -- fails closed and does not render."""
    return (row.get("tier") or "").strip() in PUBLISHABLE_TIERS


def chip_for(has_primary: bool, has_secondary: bool, held: bool) -> str:
    """Source type -> confidence chip. A provenance claim ("which source this fact
    rests on"), never a verdict. Pure (the attribution rule at the display layer).

        held           -> [[Do Not Publish]]   (legal-hold override, wins over all)
        has_primary    -> [[Primary]]          (we hold the originating record)
        has_secondary  -> [[Secondary]]        (a resolvable account reporting on it)
        else           -> [[Inferred]]         (a derivation with no resolvable source)

    Tier no longer maps to the chip. Confirmed / Inference / Alleged are retired."""
    if held:
        return "[[Do Not Publish]]"
    if has_primary:
        return "[[Primary]]"
    if has_secondary:
        return "[[Secondary]]"
    return "[[Inferred]]"


def is_held(edge: dict) -> bool:
    if (edge.get("status") or "").strip().lower() in _HOLD_STATUS:
        return True
    return bool(_HOLD_RE.search(edge.get("notes") or ""))


def has_primary_source(source_ids, documents: dict) -> bool:
    """True iff >=1 source_id resolves to a documents_v2 row of a PRIMARY doc_type.
    Unknown / unresolved source_id -> not primary (conservative)."""
    for sid in source_ids:
        doc = documents.get(sid)
        if doc and classify.is_primary_doc(doc.get("doc_type", "")):
            return True
    return False


def has_secondary_source(source_ids, documents: dict, note: str = "") -> bool:
    """True iff the claim cites a RESOLVABLE source (not necessarily primary): a
    source_id resolving to a documents_v2 row, a CourtListener docket reference
    (CL:<docket>), or a resolvable URL (documents url / url= tag). The caller checks
    has_primary_source first, so for the chip 'secondary' = resolvable-but-not-primary.
    A bare / unresolvable source_id is NOT a resolvable source (conservative)."""
    for sid in source_ids:
        if documents.get(sid):
            return True
        if sid.startswith("CL:"):           # a court-docket reference
            return True
    return bool(classify.resolve_url(source_ids, documents, note))


def source_chip(source_ids, documents: dict, held: bool, note: str = "") -> str:
    """Resolve a claim's source type from its source_ids (+ edge note) and map it to
    a chip. The impure wrapper over the pure chip_for, shared by every row builder."""
    return chip_for(has_primary_source(source_ids, documents),
                    has_secondary_source(source_ids, documents, note),
                    held)


def statement_for(edge: dict, sg: Subgraph, claim_type: str):
    """Direction-preserving templated sentence + the phrase-default flag.

    "{source_name} {phrase} {target_name}." - canon polarity is preserved, so an
    edge where the subject is the target renders the subject as the OBJECT.
    Relationship (power-map) claims whose neighbour is name-only carry the
    unresolved marker (fidelity check #8).
    """
    phrase, phrase_flag = classify.verb_phrase(edge["relationship_canonical"])
    src = sg.display_name(edge["source"])
    tgt = sg.display_name(edge["target"])
    stmt = f"{src} {phrase} {tgt}."
    # User-friendly name-only treatment: a name-only neighbour renders
    # with its clean name - NOT the "(unresolved - name-only entity)" marker. The ER
    # signal is preserved on the claim row via the [UNRESOLVED_ID] evidence_note flag
    # (set in _row) and asserted by fidelity #8; it no longer rides in the statement.
    return stmt, phrase_flag


def _row(claim_id, edge, sg, is_leaf):
    verb = edge["relationship_canonical"]
    # Office-holding verbs take their claim_type from the TARGET node's
    # classification (P1.1); except an office-holding edge pointing AT the subject
    # anchor routes by polarity (P1.2 -> appointment, or [ER_REVIEW]). Every other
    # verb is verb-only. The flag is None, '[VERB_UNMAPPED]', '[SECTION_UNKNOWN]',
    # or '[ER_REVIEW]'.
    target_classification = sg.nodes.get(edge["target"], {}).get("classification", "")
    subject_is_target = edge["target"] == sg.anchor
    claim_type, ct_flag = classify.claim_type_for_edge(
        verb, target_classification, subject_is_target)
    section = classify.CLAIM_TYPE_SECTION[claim_type]
    sids = split_ids(edge["source_ids"])
    hp = has_primary_source(sids, sg.documents)
    held = is_held(edge)
    chip = chip_for(hp, has_secondary_source(sids, sg.documents, edge.get("notes", "")), held)
    stmt, phrase_flag = statement_for(edge, sg, claim_type)

    # (feature g) Bake the FEC donation amount into the statement, but ONLY when the
    # note carries the amount tag AND the edge has a source_id (so the rendered $
    # traces - fidelity #4); a tag-less / unsourced donation stays figure-free.
    if claim_type == classify.DONATION and sids:
        amt = classify.parse_fec_amount(edge.get("notes"))
        if amt is not None:
            stmt = stmt[:-1] + f" ({classify.fmt_usd(amt)})."

    flags = []
    if ct_flag:
        flags.append(ct_flag)
    if phrase_flag:
        flags.append("[VERB_PHRASE_DEFAULT]")
    if edge["tier"] == "ground_truth" and not hp:
        flags.append("[GT_NO_PRIMARY]")           # doc strength != node strength
    if edge["tier"] == "corroborated" and hp and not held:
        flags.append("[HUMAN_LIFT_CANDIDATE]")    # never auto-lift
    if claim_type == classify.RELATIONSHIP and not sg.is_resolved(sg.neighbor(edge)):
        flags.append("[UNRESOLVED_ID]")
    if is_leaf:
        flags.append("[LEAF]")
    note = ("src=" + ";".join(sids)) if sids else "src=NONE"
    if flags:
        note = note + " " + " ".join(flags)

    return {
        "claim_id": claim_id,
        "subject_anchor": sg.anchor,
        "statement": stmt,
        "claim_type": claim_type,
        "node_ids": f"{edge['source']};{edge['target']}",
        "edge_ids": edge["edge_id"],
        "source_ids": ";".join(sids),
        "tier": edge["tier"],
        "has_primary_source": str(hp),
        "chip": chip,
        "section": section,
        "evidence_note": note,
    }


def build_claim_sheet(sg: Subgraph):
    """All core+leaf edges -> claim rows, deterministic order (core then leaf,
    each by edge_id), claim_id assigned C0001.. in that order."""
    rows = []
    ordered = ([(e, False) for e in sorted(sg.core_edges, key=lambda e: e["edge_id"])]
               + [(e, True) for e in sorted(sg.leaf_edges, key=lambda e: e["edge_id"])])
    for i, (edge, is_leaf) in enumerate(ordered, start=1):
        rows.append(_row(f"C{i:04d}", edge, sg, is_leaf))
    return rows


def spine_claim_rows(sg: Subgraph):
    """Claim-like rows for the mission-spine edges (the 'Core issue / Key cluster'
    section). Reuses the chip rule and the direction-preserving statement template
    over BOTH anchor docs and spine-cited docs. The neighbour-unresolved marker does
    not apply (spine targets are resolved mission entities). OWNS/CONTROLS edges
    carry a polarity-check note - rendered in canon direction, flagged for inversion
    review, never silently (the parent/subsidiary trap). Deterministic edge_id order.
    """
    docs = {**sg.documents, **sg.spine_documents}
    flagship_nodes = classify.FLAGSHIP_SPINE_NODES | {sg.anchor}

    def _eid_num(eid):
        body = eid[1:] if eid[:1] in ("E", "e") else eid
        return (0, int(body)) if body.isdigit() else (1, 0)

    def _order(e):
        # flagship edges first, then numeric edge-id (NOT string: a short id must sort
        # before a long one), then edge_id as a stable final tiebreak.
        flag = 0 if e["source"] in flagship_nodes and e["target"] in flagship_nodes else 1
        return (flag,) + _eid_num(e["edge_id"]) + (e["edge_id"],)

    rows = []
    for e in sorted(sg.spine_edges, key=_order):
        phrase, _ = classify.verb_phrase(e["relationship_canonical"])
        stmt = f"{sg.display_name(e['source'])} {phrase} {sg.display_name(e['target'])}."
        sids = split_ids(e["source_ids"])
        chip = source_chip(sids, docs, is_held(e), e.get("notes", ""))
        polarity = ""
        if e["relationship_canonical"] in classify.POLARITY_CHECK_VERBS:
            polarity = (f"polarity-check {e['relationship_canonical']} "
                        f"{e['source']}->{e['target']} (rendered parent->subsidiary, "
                        "verify not inverted)")
        rows.append({"edge_id": e["edge_id"], "statement": stmt, "chip": chip,
                     "tier": e["tier"], "source_ids": sids, "polarity": polarity})
    return rows


_LIT_TIER_RANK = {"ground_truth": 3, "corroborated": 2, "tentative": 1, "lead": 0}


def litigation_rows(sg: Subgraph):
    """Claim-like rows for the litigation overlay (the ADVERSE RECORDS
    litigation sub-section, feature f). One row per party->Event canon edge in its
    recorded direction; reuses the chip rule over the anchor + overlay docs. CL
    dockets are not documents_v2 rows, so the chip rests on the docket reference, not
    a held filing: a firm-level docket renders [[Secondary]] (CL:<docket> is a
    resolvable source but not a primary record we hold), distinct from the personal
    layer, which cites a held court_opinion (S###) and renders [[Primary]]. The
    capture-depth tier is surfaced separately on the count line. Each row carries its
    CL:<docket> source_ids + the recorded disposition. Deterministic order: cases with
    a recorded disposition first (the 8 verified outcomes incl. Steward), then tier
    desc, then edge_id."""
    docs = {**sg.documents, **sg.lit_documents}

    def _recorded(e):
        d = classify.disposition(sg.lit_nodes.get(e["target"]))
        return bool(d) and "pending" not in d.lower()

    def _order(e):
        return (0 if _recorded(e) else 1,
                -_LIT_TIER_RANK.get(e["tier"], 0), e["edge_id"])

    rows = []
    for e in sorted(sg.lit_party_edges, key=_order):
        sids = split_ids(e["source_ids"])
        dockets = [t for t in sids if t.startswith("CL:")]
        chip = source_chip(sids, docs, is_held(e), e.get("notes", ""))
        rows.append({
            "edge_id": e["edge_id"],
            "case": sg.display_name(e["target"]),
            "role": e["relationship_canonical"],
            "chip": chip,
            "tier": e["tier"],
            "source_ids": dockets,
            "disposition": classify.disposition(sg.lit_nodes.get(e["target"])),
        })
    return rows


def personal_litigation_rows(sg):
    """The subject's PERSONAL litigation overlay: party->Event edges
    where the subject is itself the named litigant (source == anchor), kept separate
    from the firm-level overlay so the firm-level count line stays clean. Unlike a
    CL-docket-only firm row, a personal edge cites a held primary court_opinion (S###),
    so it renders [[Primary]] (we hold the originating record). Recorded-disposition
    first, then tier desc, then edge_id. Each row keeps its S### source_ids so the
    rendered line is sourced (fidelity #2 fold)."""
    docs = {**sg.documents, **sg.lit_documents}

    def _recorded(e):
        d = classify.disposition(sg.lit_nodes.get(e["target"]))
        return bool(d) and "pending" not in d.lower()

    def _order(e):
        return (0 if _recorded(e) else 1,
                -_LIT_TIER_RANK.get(e["tier"], 0), e["edge_id"])

    rows = []
    for e in sorted(sg.lit_personal_edges, key=_order):
        sids = split_ids(e["source_ids"])
        chip = source_chip(sids, docs, is_held(e), e.get("notes", ""))
        rows.append({
            "edge_id": e["edge_id"],
            "case": sg.display_name(e["target"]),
            "role": e["relationship_canonical"],
            "chip": chip,
            "tier": e["tier"],
            "source_ids": sids,
            "disposition": classify.disposition(sg.lit_nodes.get(e["target"])),
        })
    return rows


RESEARCH_QUEUE_COLUMNS = ["layer", "edge_ids", "statement", "section",
                          "source_ids", "tier", "chip"]


def research_queue(sg, rows):
    """Every canon EDGE that renders [[Inferred]] (no resolvable source), across the
    claim sheet AND the spine / litigation overlays - the build's research queue
    (design spec 2026-06-17 s3). A downstream batched Firecrawl pass works these toward
    a primary / secondary source, stages a gated hydration diff, and the chip self-heals
    on the next build; the build itself runs NO Firecrawl and writes NO canonical.

    Normalized to one flat row shape (RESEARCH_QUEUE_COLUMNS) over the three canon-edge
    layers. The sidecar conduct / synthesis bullets are hand-authored prose, not canon
    edges, so they are NOT queued here (their sourcing is handled in the prose layer).

    This RETIRES the old corroborated->Confirmed human-lift worklist:
    under the source-type scheme a corroborated edge carrying a primary source is
    already [[Primary]], so the "human MAY lift" list collapses; the live worklist is
    now the unsourced/inferred set that needs sourcing, not the sourced set that needs
    promoting."""
    out = []
    for r in rows:
        if r["chip"] == "[[Inferred]]":
            out.append({"layer": "claim", "edge_ids": r["edge_ids"],
                        "statement": r["statement"], "section": r["section"],
                        "source_ids": r["source_ids"], "tier": r["tier"],
                        "chip": r["chip"]})
    for r in spine_claim_rows(sg):
        if r["chip"] == "[[Inferred]]":
            out.append({"layer": "spine", "edge_ids": r["edge_id"],
                        "statement": r["statement"], "section": "CORE ISSUE / KEY CLUSTER",
                        "source_ids": ";".join(r["source_ids"]), "tier": r["tier"],
                        "chip": r["chip"]})
    for r in litigation_rows(sg) + personal_litigation_rows(sg):
        if r["chip"] == "[[Inferred]]":
            out.append({"layer": "litigation", "edge_ids": r["edge_id"],
                        "statement": r["case"], "section": "ADVERSE RECORDS / LITIGATION",
                        "source_ids": ";".join(r["source_ids"]), "tier": r["tier"],
                        "chip": r["chip"]})
    return out


def claim_sheet_csv(rows) -> str:
    """Serialize the claim sheet to CSV text (LF line endings) for the golden."""
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=CLAIM_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def research_queue_csv(queue_rows) -> str:
    """Serialize the research queue (the normalized [[Inferred]] edge rows) to CSV."""
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=RESEARCH_QUEUE_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(queue_rows)
    return buf.getvalue()


_CHIP_LINE = re.compile(r"^\[\[[^\]]+\]\] (.+)$")
_INLINE_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
# A trailing per-line date stamp the renderer appends to a canon claim line:
#   "{statement} - 2025-03-14"  /  "{statement} - 2016"   (em-dash or hyphen separator)
_TRAIL_DATE = re.compile(r"\s+[—-]\s+\d{4}(?:-\d{1,2}){0,2}$")
# A synthesis "so what" line is section commentary, not a subject-claim - exempt from
# the claim-tracing checks (it opens with a chip but is labeled inference about the
# RECORD). The executive-summary block is likewise exempt (region-skipped below).
_SOWHAT_MARK = "So what"


def strip_render_decoration(stmt: str) -> str:
    """Recover the bare claim statement from a rendered line: drop inline
    [anchor](url) hyperlinks back to their anchor text, and drop a trailing per-line
    date stamp. So a decorated canon line still maps to its claim-sheet row."""
    stmt = _INLINE_LINK.sub(lambda m: m.group(1), stmt)
    stmt = _TRAIL_DATE.sub("", stmt)
    return stmt


def _body_chip_lines(content_md: str):
    """Yield (chip, decorated_statement) for each captured CANON claim line - the
    chip-opened paragraphs in the BODY. Excludes: the executive-summary region
    (synthesis prose), so-what commentary, '- ' bullets (cluster / litigation /
    synthesis), and '> ' callouts. This is the single extraction the claim-tracing
    fidelity checks and the byte tests share, so render and gate never drift."""
    in_exec = False
    for line in content_md.splitlines():
        if line.startswith("## "):
            in_exec = line.strip().upper().startswith("## EXECUTIVE SUMMARY")
            continue
        if in_exec:
            continue
        if not line.startswith("[["):
            continue
        if _SOWHAT_MARK in line:
            continue
        m = _CHIP_LINE.match(line)
        if m:
            chip = line[:line.index("]]") + 2]
            yield chip, m.group(1)


def rendered_statements(content_md: str):
    """Bare statements of the rendered CANON claim lines (links + date stamp
    stripped). Used by fidelity check #2 and the byte-trace test - synthesis prose
    (exec summary, so-whats, conduct / section bullets) is excluded by construction."""
    return {strip_render_decoration(stmt) for _, stmt in _body_chip_lines(content_md)}


def rendered_chip_pairs(content_md: str):
    """(chip, bare statement) for each rendered CANON claim line - fidelity #1/#3."""
    return [(chip, strip_render_decoration(stmt))
            for chip, stmt in _body_chip_lines(content_md)]
