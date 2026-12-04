"""Deterministic classification maps for the dossier projector.

Three fixed maps, all surfaced for review (the projector never invents a label):
  PRIMARY_DOC_TYPES   - which of the 66 doc_types count as a primary record
                        (drives has_primary_source, hence the [[Primary]] chip)
  VERB_CLAIM_TYPE     - relationship_canonical -> claim_type (the 6-way spine)
  VERB_PHRASE         - relationship_canonical -> active verb phrase for the
                        direction-preserving templated statement

Unmapped inputs default CONSERVATIVE and are FLAGGED, never silently bucketed:
  unknown doc_type  -> NOT primary
  unmapped verb     -> claim_type 'relationship', phrase = verb lowercased
"""
from __future__ import annotations

import re

# --- doc_type -> primary? -----------------------------------------------------
# Primary = a filing / record / docket / registry the reader can re-open. Use the
# doc_type, NOT the document's own tier (a ground_truth news_article is still
# secondary). Classified from the 66-doc_type universe in documents_v2; the full
# map (primary + secondary) is surfaced in FINDINGS. Anything not listed here is
# treated as NOT primary (conservative) and flagged at projection time.
PRIMARY_DOC_TYPES = frozenset({
    # official filings / records
    "official_filing", "official_record", "official_document", "primary_document",
    "disclosure_document", "corporate_disclosure",
    # SEC / EDGAR
    "sec_filing", "sec_submissions", "edgar_bulk", "edgar_formd",
    "edgar_submissions", "form_adv",
    # campaign finance / FEC
    "fec_schedule_a", "campaign_finance_filing",
    # IRS / nonprofit
    "nonprofit_990", "ethics_filing",
    # courts
    "litigation", "court_ruling", "court_opinion",
    # legislative / executive / government
    "congressional", "congressional_record", "sasc_testimony", "executive_order",
    "government_record", "state_government", "regulatory", "usaspending_award",
    # foreign-agent + registry
    "fara_registrant", "fara_foreign_principal", "gleif_lei",
})

# --- relationship_canonical -> claim_type (the spine) -------------------------
HOLDING, BOARD_SEAT, DONATION, APPOINTMENT, COURT, RELATIONSHIP = (
    "holding", "board_seat", "donation", "appointment", "court", "relationship")

VERB_CLAIM_TYPE = {
    # holdings / ownership / assets
    "HOLDS_ASSET": HOLDING, "SPOUSE_HOLDS_ASSET": HOLDING,
    "HOLDS_INTEREST_IN": HOLDING, "FORMER_BENEFICIAL_OWNER": HOLDING,
    "FOUNDED": HOLDING, "DIVESTED_TO": HOLDING, "OWNS": HOLDING,
    "CONTROLS": HOLDING, "HOLDS": HOLDING, "ACQUIRED": HOLDING,
    "MERGED_WITH": HOLDING, "VEHICLE_FOR": HOLDING,
    "UNDERLYING_ASSET_OF": HOLDING,
    # positions / boards. The four OFFICE-HOLDING verbs below are OVERRIDDEN by
    # office_holding_claim_type() (routed by the TARGET node's classification,
    # P1.1 2026-06-15); these entries remain only as the fallback for the legacy
    # verb-only claim_type_for(). BOARD_MEMBER_OF / DIRECTOR_OF / TRUSTEE_OF /
    # MEMBER_OF are genuine board verbs and keep verb-only board_seat routing.
    "HELD_POSITION_AT": BOARD_SEAT, "HOLDS_POSITION": BOARD_SEAT,
    "RESIGNED": BOARD_SEAT, "BOARD_MEMBER_OF": BOARD_SEAT,
    "DIRECTOR_OF": BOARD_SEAT, "TRUSTEE_OF": BOARD_SEAT,
    "MEMBER_OF": BOARD_SEAT,
    # donations (see DONATION_VERBS below for the amount-tally set)
    "CONTRIBUTED_TO": DONATION, "DONATED_TO": DONATION,
    "MADE_CONTRIBUTION": DONATION,
    # appointments
    "APPOINTED": APPOINTMENT, "APPOINTED_BY": APPOINTMENT,
    "NOMINATED": APPOINTMENT, "CONFIRMED_AS": APPOINTMENT,
    # courts / adverse
    "INVESTIGATED": COURT, "CHARGED_WITH": COURT, "INDICTED": COURT,
    "CONVICTED": COURT, "SUED": COURT, "ENTERED_DPA": COURT,
    "RULED_ON": COURT, "DEFENDED": COURT,
    # relationships / power map (default bucket)
    "HAS_AGREEMENT_WITH": RELATIONSHIP, "TRANSACTED_WITH": RELATIONSHIP,
    "RECEIVED_COMPENSATION": RELATIONSHIP, "PARTICIPATED_IN": RELATIONSHIP,
    "HAS_CONFLICT_WITH": RELATIONSHIP, "CONTRACTED_WITH": RELATIONSHIP,
    "ADVOCATED_FOR": RELATIONSHIP, "REFERENCED_IN": RELATIONSHIP,
    "CRITICIZED": RELATIONSHIP, "ADVISES": RELATIONSHIP,
    "SUPPORTED": RELATIONSHIP, "OPPOSED": RELATIONSHIP,
    "RELATED_TO": RELATIONSHIP, "FACILITATED": RELATIONSHIP,
    # Adopted 2026-10-03 from inputs/vocab/relationship_canonical.csv `claim_type` (the
    # vocabulary's truth; the maintainer "resolve these"): the 45 active verbs the
    # vocabulary typed and this map did not, which fell to relationship + [VERB_UNMAPPED].
    # tests/test_canary_small.py holds the gap at zero from here.
    "AIV_OF": HOLDING, "BENEFICIAL_OWNER": HOLDING, "BENEFICIARY_OF": HOLDING,
    "FORMERLY_OWNED": HOLDING, "GENERAL_PARTNER_OF": HOLDING,
    "HAS_LIABILITY_WITH": HOLDING, "LIMITED_PARTNER_OF": HOLDING,
    "MANAGED_BY": HOLDING, "PORTFOLIO_COMPANY_OF": HOLDING, "SUBSIDIARY_OF": HOLDING,
    "FIRED": BOARD_SEAT, "NOMINATED_TO": APPOINTMENT,
    "ARGUED_IN": COURT, "CONVICTED_OF": COURT, "DEFENDANT": COURT, "DEFRAUDED": COURT,
    "NAMED_IN": COURT, "ORDERED": COURT, "PARDONED": COURT, "PARTY_TO": COURT,
    "PLAINTIFF": COURT, "REPRESENTED_BY": COURT, "SUBPOENAED": COURT,
    # the status-verb rule's status verb, first used by an earlier job: an authority's state, typed as PARDONED is.
    "SANCTIONED": COURT,
    "ACCESSED_DATA": RELATIONSHIP, "ACTED_AGAINST": RELATIONSHIP, "AFFECTS": RELATIONSHIP,
    "ATTRIBUTED_TO": RELATIONSHIP, "AUTHORED": RELATIONSHIP, "AWARDED_TO": RELATIONSHIP,
    "CAUSED": RELATIONSHIP, "CONTRIBUTING_AUTHOR": RELATIONSHIP, "DEFUNDED": RELATIONSHIP,
    "FUNDED": RELATIONSHIP, "INCLUDED_IN": RELATIONSHIP, "INCORPORATED_BY": RELATIONSHIP,
    "INCORPORATED_IN": RELATIONSHIP, "LOBBIED_FOR": RELATIONSHIP, "MET_WITH": RELATIONSHIP,
    "OVERRULED": RELATIONSHIP, "REGISTERED_AGENT": RELATIONSHIP,
    "REGISTERED_FARA_FOR": RELATIONSHIP, "SIGNED": RELATIONSHIP, "SUB_ADVISES": RELATIONSHIP,
    "TRADED_AHEAD_OF": RELATIONSHIP, "WHISTLEBLEW": RELATIONSHIP,
    # an earlier job's three verbs (2026-11-28), typed on an earlier job. ORGANIZER_OF
    # is a formation role, not a holding, as INCORPORATED_BY, the verb it succeeds, is.
    "FAMILY_OF": RELATIONSHIP, "ASSOCIATE_OF": RELATIONSHIP, "ORGANIZER_OF": RELATIONSHIP,
    # licences: a licence is a permission an authority grants, not a
    # financial holding, so the issuer and the holder links are relationships.
    "LICENSOR_OF": RELATIONSHIP, "LICENSEE_OF": RELATIONSHIP,
    "ORGANIZED_EVENT": RELATIONSHIP,
}

# --- office-holding: claim_type from the TARGET node's classification ----------
# (P1.1 2026-06-15, signed) The same office-holding verb means different things by
# WHERE the seat is held: a government post is an appointment, a nonprofit board is
# a board seat, a fund/corporate seat is part of the holdings empire. So the four
# office-holding verbs take their claim_type from the target node's classification,
# not the verb. Every other verb keeps its fixed VERB_CLAIM_TYPE routing (above).
OFFICE_HOLDING_VERBS = frozenset({
    "HELD_POSITION_AT", "HOLDS_POSITION", "RESIGNED", "APPOINTED"})

# Target classification -> office-holding section. The 2026-06-15 canon set; any
# classification NOT in these three buckets (incl. empty) routes to holding +
# [SECTION_UNKNOWN] so a new classification value can't silently mis-section.
GOV_CLASSIFICATIONS = frozenset({
    "gov_entity", "government", "government_body", "foreign_gov_entity"})
NONPROFIT_CLASSIFICATIONS = frozenset({
    "nonprofit_501c", "advocacy_ngo", "trade_association", "labor_union",
    "pension_fund"})
HOLDING_CLASSIFICATIONS = frozenset({
    "pe_fund", "holding_co", "corporate_other", "tech_company", "contractor",
    "bank_finance", "swf", "trust", "law_firm", "media_outlet",
    "[GAP: SOURCE_NEEDED]", "[GAP: LOW_PRIORITY]", "[GAP: MALFORMED_NAME]"})

SECTION_UNKNOWN_FLAG = "[SECTION_UNKNOWN]"

# (P1.2 2026-06-15, signed) An office-holding edge that points AT the subject anchor
# (the subject is the OBJECT) routes by polarity, not by the subject's own (empty,
# Person) classification: APPOINTED then means the subject was appointed
# (-> appointment / NETWORK & APPOINTMENTS); the other three office-holding verbs are
# inverted/malformed polarity (the subject is not an org at which a position is held)
# and are surfaced for entity resolution with [ER_REVIEW] rather than routed.
ER_REVIEW_FLAG = "[ER_REVIEW]"
APPOINTEE_TARGET_VERB = "APPOINTED"   # the office-holding verb whose object is the appointee


def office_holding_claim_type(classification):
    """Route an office-holding edge to (claim_type, flag) by its TARGET node's
    classification. flag is None, or SECTION_UNKNOWN_FLAG when the classification
    is empty / not in the signed gov|nonprofit|holding set (-> holding, surfaced)."""
    c = (classification or "").strip()
    if c in GOV_CLASSIFICATIONS:
        return APPOINTMENT, None
    if c in NONPROFIT_CLASSIFICATIONS:
        return BOARD_SEAT, None
    if c in HOLDING_CLASSIFICATIONS:
        return HOLDING, None
    return HOLDING, SECTION_UNKNOWN_FLAG

# The verb that anchors the core-issue spine (gets the central-tension callout).
CONFLICT_VERB = "HAS_CONFLICT_WITH"

# --- OGE primary disclosure --------------------------
# The subject's own financial-disclosure spine, the document ids a desk names here. These
# are the PRIMARY filings
# the Holdings + Overseas footprint trace to - the dossier declares this row from
# canon provenance (the holdings whose source_ids cite these docs), NOT from a
# checker sweep (a subject's own filing has no proven-zero / probe). Empty until named,
# and the block is then left out.
OGE_PRIMARY_DOCS = frozenset()
OGE_AS_OF_DOC = ""              # the ethics filing whose date is the filing as_of

# --- relationship_canonical -> active verb phrase -----------------------------
# Statement template is "{source_name} {phrase} {target_name}." preserving canon
# edge direction (source -> target).
VERB_PHRASE = {
    "HOLDS_ASSET": "holds an asset in",
    "SPOUSE_HOLDS_ASSET": "has a spouse who holds an asset in",
    "HOLDS_INTEREST_IN": "holds an interest in",
    "FORMER_BENEFICIAL_OWNER": "was a former beneficial owner of",
    "FOUNDED": "founded",
    "DIVESTED_TO": "divested holdings to",
    "OWNS": "owns",
    "CONTROLS": "controls",
    "HOLDS": "holds",
    "ACQUIRED": "acquired",
    "MERGED_WITH": "merged with",
    "VEHICLE_FOR": "is a vehicle for",
    "UNDERLYING_ASSET_OF": "is an underlying asset of",
    "HELD_POSITION_AT": "held a position at",
    "HOLDS_POSITION": "holds a position at",
    "RESIGNED": "resigned from",
    "BOARD_MEMBER_OF": "is a board member of",
    "DIRECTOR_OF": "is a director of",
    "TRUSTEE_OF": "is a trustee of",
    "MEMBER_OF": "is a member of",
    "CONTRIBUTED_TO": "contributed to",
    "DONATED_TO": "donated to",
    "MADE_CONTRIBUTION": "made a contribution to",
    "APPOINTED": "appointed",
    "APPOINTED_BY": "was appointed by",
    "NOMINATED": "nominated",
    "CONFIRMED_AS": "was confirmed as",
    "INVESTIGATED": "investigated",
    "CHARGED_WITH": "was charged with",
    "INDICTED": "was indicted in",
    "CONVICTED": "was convicted in",
    "SUED": "sued",
    "ENTERED_DPA": "entered a deferred-prosecution agreement with",
    "RULED_ON": "ruled on",
    "DEFENDED": "defended",
    "HAS_AGREEMENT_WITH": "has an agreement with",
    "TRANSACTED_WITH": "transacted with",
    "RECEIVED_COMPENSATION": "received compensation from",
    "PARTICIPATED_IN": "participated in",
    "HAS_CONFLICT_WITH": "has a documented conflict with",
    "CONTRACTED_WITH": "contracted with",
    "ADVOCATED_FOR": "advocated for",
    "REFERENCED_IN": "is referenced in",
    "CRITICIZED": "criticized",
    "ADVISES": "advises",
    "SUPPORTED": "supported",
    "OPPOSED": "opposed",
    "RELATED_TO": "is related to",
    "FACILITATED": "facilitated",
    "FAMILY_OF": "is a relative of",
    "ASSOCIATE_OF": "is an associate of",
    "ORGANIZER_OF": "is an organizer of",
    "LICENSOR_OF": "issued the licence",
    "ORGANIZED_EVENT": "organized the event",
    "LICENSEE_OF": "holds the licence",
}

# Section ordering for content.md (claim_type -> section title), fixed. The order
# reads so-what-first (design spec 2026-06-17 s5); the Network and
# Appointments claim-types merge into one "REVOLVING DOOR / CONFLICTS" section -
# board_seat (organizational/nonprofit affiliations, the "network") folds into the
# appointment section (the "appointments"); the empty board_seat entry is dropped
# from the render order but kept in CLAIM_TYPE_SECTION so a live board_seat edge
# still resolves a section label (no KeyError) and lands in the merged section.
REVOLVING_DOOR = "REVOLVING DOOR / CONFLICTS"
SECTION_ORDER = (
    (HOLDING, "HOLDINGS / AFFILIATIONS"),
    (DONATION, "POLITICAL DONATIONS"),
    (APPOINTMENT, REVOLVING_DOOR),
    (COURT, "ADVERSE RECORDS"),
    (RELATIONSHIP, "POWER MAP - NODES & EDGES"),
)
CLAIM_TYPE_SECTION = {ct: title for ct, title in SECTION_ORDER}
CLAIM_TYPE_SECTION[BOARD_SEAT] = REVOLVING_DOOR     # affiliations merge into the revolving-door section


# --- relation labels in plain English -----------
# The section count line lists each relation by a short plain-English NOUN, never
# the raw canon verb ("858 positions held", not "HELD_POSITION_AT 858"). An unmapped
# verb falls back to its lowercased, de-underscored form (still readable, flagged
# only implicitly by not being a curated noun).
RELATION_NOUN = {
    "HELD_POSITION_AT": "positions held",
    "HOLDS_POSITION": "current positions",
    "FORMER_BENEFICIAL_OWNER": "former beneficial-owner stakes",
    "HOLDS_ASSET": "asset holdings",
    "SPOUSE_HOLDS_ASSET": "spousal asset holdings",
    "HOLDS_INTEREST_IN": "disclosed interests",
    "UNDERLYING_ASSET_OF": "underlying-asset links",
    "VEHICLE_FOR": "investment-vehicle links",
    "FOUNDED": "founded entities",
    "DIVESTED_TO": "divestitures",
    "OWNS": "ownership stakes",
    "CONTROLS": "controlled entities",
    "HOLDS": "holdings",
    "ACQUIRED": "acquisitions",
    "MERGED_WITH": "mergers",
    "RESIGNED": "resignations",
    "BOARD_MEMBER_OF": "board seats",
    "DIRECTOR_OF": "directorships",
    "TRUSTEE_OF": "trusteeships",
    "MEMBER_OF": "memberships",
    "DONATED_TO": "contributions",
    "CONTRIBUTED_TO": "contributions",
    "MADE_CONTRIBUTION": "contributions",
    "APPOINTED": "appointments",
    "APPOINTED_BY": "appointments",
    "NOMINATED": "nominations",
    "CONFIRMED_AS": "confirmations",
    "INVESTIGATED": "investigations",
    "CHARGED_WITH": "charges",
    "INDICTED": "indictments",
    "CONVICTED": "convictions",
    "SUED": "suits brought",
    "ENTERED_DPA": "deferred-prosecution agreements",
    "DEFENDANT": "matters as defendant",
    "PLAINTIFF": "matters as plaintiff",
    "NAMED_IN": "matters named in",
    "HAS_AGREEMENT_WITH": "agreements",
    "TRANSACTED_WITH": "transactions",
    "RECEIVED_COMPENSATION": "compensation arrangements",
    "PARTICIPATED_IN": "participations",
    "HAS_CONFLICT_WITH": "documented conflicts",
    "CONTRACTED_WITH": "contracts",
    "ADVOCATED_FOR": "advocacy ties",
    "REFERENCED_IN": "references",
    "CRITICIZED": "public criticisms",
    "ADVISES": "advisory ties",
    "SUPPORTED": "endorsements",
    "OPPOSED": "oppositions",
    "RELATED_TO": "documented links",
    "FACILITATED": "facilitation ties",
    "FAMILY_OF": "family ties",
    "ASSOCIATE_OF": "associates",
    "ORGANIZER_OF": "organizer roles",
    "LICENSOR_OF": "licences issued",
    "ORGANIZED_EVENT": "events organized",
    "LICENSEE_OF": "licences held",
}


def relation_label(verb: str) -> str:
    """Plain-English noun for a relation verb on a count line. Unmapped -> the
    lowercased, de-underscored verb (readable fallback, never the raw token)."""
    return RELATION_NOUN.get(verb) or (verb or "?").lower().replace("_", " ")


def is_primary_doc(doc_type: str) -> bool:
    return doc_type in PRIMARY_DOC_TYPES


def claim_type_for(verb: str):
    """Return (claim_type, flagged). Unmapped verb -> ('relationship', True).

    Verb-only routing (legacy). Office-holding verbs route by target
    classification via claim_type_for_edge(); prefer that at projection time."""
    if verb in VERB_CLAIM_TYPE:
        return VERB_CLAIM_TYPE[verb], False
    return RELATIONSHIP, True


def claim_type_for_edge(verb: str, target_classification: str,
                        subject_is_target: bool = False):
    """claim_type for an edge -> (claim_type, flag). Office-holding verbs route by
    the TARGET node's classification, EXCEPT when the subject anchor is itself the
    target (the office-holding edge points AT the subject, P1.2): APPOINTED ->
    appointment (the subject was appointed); the other office-holding verbs are
    inverted/malformed polarity -> holding + ER_REVIEW_FLAG (surfaced for ER, NOT
    routed). Every other verb uses the fixed verb map.
    flag is None | '[VERB_UNMAPPED]' | SECTION_UNKNOWN_FLAG | ER_REVIEW_FLAG."""
    if verb in OFFICE_HOLDING_VERBS:
        if subject_is_target:
            if verb == APPOINTEE_TARGET_VERB:
                return APPOINTMENT, None
            return HOLDING, ER_REVIEW_FLAG
        return office_holding_claim_type(target_classification)
    if verb in VERB_CLAIM_TYPE:
        return VERB_CLAIM_TYPE[verb], None
    return RELATIONSHIP, "[VERB_UNMAPPED]"


def verb_phrase(verb: str):
    """Return (phrase, flagged). Unmapped verb -> (lowercased verb, True)."""
    if verb in VERB_PHRASE:
        return VERB_PHRASE[verb], False
    return verb.lower().replace("_", " "), True


# --- overseas / offshore classifier ------------------
# Positive-signal only: a jurisdiction is "overseas" iff it is present, non-US,
# and NOT in the junk class (New York / No / N/A / Yes / empty). The graph's
# jurisdiction field is sparse and dirty (standing conditions); we never INFER
# overseas from absence. The name-token arm catches offshore-form vehicles whose
# jurisdiction is blank but whose legal name names a SICAV-RAIF / Cayman / etc.
_OFFSHORE_NAME = re.compile(
    r"\bSICAV\b|\bRAIF\b|S\.C\.A|\bCayman\b|\bLuxembourg\b|\bOverseas\b"
    r"|\bOffshore\b|\bBermuda\b|\bBVI\b", re.IGNORECASE)
# exact junk values (lowercased) that are NOT a real jurisdiction signal
_JURIS_JUNK = frozenset({"", "no", "yes", "na", "none", "unknown"})


def _jurisdiction_is_overseas(juris: str) -> bool:
    jl = (juris or "").strip().lower()
    if not jl or jl in _JURIS_JUNK:
        return False
    if jl.startswith("new york") or jl.startswith("n/a"):   # junk class
        return False
    if jl.startswith("us") or jl.startswith("u.s") or "united states" in jl:
        return False                                        # domestic
    return True                                             # positive non-US signal


def is_overseas(node) -> bool:
    """A node carries an overseas / offshore signal: a positive non-US
    jurisdiction (junk class excluded) OR an offshore-form name token. Empty
    jurisdiction is NOT overseas unless the name says so (conservative)."""
    if _jurisdiction_is_overseas(node.get("jurisdiction", "")):
        return True
    return bool(_OFFSHORE_NAME.search(node.get("name") or ""))


def overseas_kind(node) -> str:
    """cayman | lux | other - the footprint breakdown bucket. Jurisdiction wins
    over name; Cayman before Lux/SICAV-RAIF."""
    jl = (node.get("jurisdiction") or "").strip().lower()
    name = node.get("name") or ""
    if jl.startswith("ky") or re.search(r"\bCayman\b", name, re.IGNORECASE):
        return "cayman"
    if (jl.startswith("lu")
            or re.search(r"\bSICAV\b|\bRAIF\b|\bLuxembourg\b|S\.C\.A", name, re.IGNORECASE)):
        return "lux"
    return "other"


# --- mission spine -----------------------------------
# The targets the "Core issue / Key cluster" section surfaces. Explicit ids a desk names
# here + a classification
# rule (foreign government / SWF / sanctioned / foreign principal). Both are
# deterministic, exact-id / exact-classification - no fuzzy match (parent/sub trap).
# Domestic gov_entity is deliberately EXCLUDED from the class rule; a domestic body enters
# only by explicit id, so the cluster does not fan out across every agency.
MISSION_TARGET_IDS = frozenset()
MISSION_TARGET_CLASSIFICATIONS = frozenset({
    "swf", "foreign_gov_entity", "sanctioned", "sanctioned_entity",
    "foreign_principal"})

# A pinned flagship chain, the node ids a desk names here. Spine edges wholly within this
# set sort to the TOP of the
# cluster, so the flagship is always surfaced regardless of the render cap - on
# live the spine can run to 100+ edges and a plain edge-id sort buries it.
FLAGSHIP_SPINE_NODES = frozenset()

# OWNS / CONTROLS spine edges are direction-sensitive (the parent/subsidiary trap):
# render them in canon polarity but flag for inversion review, never silently.
POLARITY_CHECK_VERBS = frozenset({"OWNS", "CONTROLS"})


def is_mission_target(node) -> bool:
    if (node.get("id") or "") in MISSION_TARGET_IDS:
        return True
    return (node.get("classification") or "").strip().lower() in MISSION_TARGET_CLASSIFICATIONS


# --- power-map significance ranking -------------
# The power map ranks, it does not dump: each rendered edge leads with a one-line
# "why you are looking at this." The rank key and the reason are BOTH derived from
# canon attributes (the neighbour's classification / id and the edge verb), so the
# reason is a labeled, canon-derived descriptor (like a so-what line), never an
# invented fact. Higher rank = surfaced first. A litigation-event neighbour is NOT
# a power-map edge (it renders in the litigation rollup) and is excluded by the
# caller. Verbs that carry a documented conflict rank above plain ties.
_CONFLICT_VERBS = frozenset({"HAS_CONFLICT_WITH"})
_EVENT_CLASSIFICATIONS = frozenset({"event_or_action"})


def is_powermap_event(node) -> bool:
    """A litigation/event neighbour - rendered in the litigation rollup, not the
    power map (so a personal-litigation DEFENDANT edge does not double-render)."""
    return (node.get("classification") or "").strip().lower() in _EVENT_CLASSIFICATIONS


def powermap_rank(verb: str, neighbour: dict) -> int:
    """Significance rank for a power-map edge (higher first): a mission-target
    neighbour or a documented-conflict verb outranks a plain network tie."""
    if is_mission_target(neighbour):
        return 3
    if verb in _CONFLICT_VERBS:
        return 2
    return 1


def powermap_reason(verb: str, neighbour: dict) -> str:
    """One-line "why you are looking at this" for a power-map edge, derived from the
    neighbour's classification / id and the edge verb (canon attributes only)."""
    if is_mission_target(neighbour):
        return ("ties the subject to a mission-relevant target (a named public body, "
                "sovereign wealth, or a foreign principal).")
    if verb in _CONFLICT_VERBS:
        return "a documented conflict on the record."
    cls = (neighbour.get("classification") or "").strip().lower()
    if cls == "pe_fund":
        return "the subject's continuing tie to a private-equity firm."
    if cls in {"gov_entity", "government", "government_body", "foreign_gov_entity"}:
        return "a tie between the subject and a government body."
    return "a documented relationship in the subject's network."


# --- FEC donation amount -----------------------------
# Parse the structured FEC tag minted on the subject's DONATED_TO edges:
#   "[FEC 2026-06-15: ... -> Example Committee (C90000001); total=$1,000 across 2 receipts ...]"
# Returns the integer USD total, or None when the tag is absent. The caller renders
# a figure ONLY when this is non-None AND the edge carries a source_id - the parser
# never synthesizes; a tag-less donation stays count-only.
_FEC_TOTAL = re.compile(r"total=\$([0-9,]+)")


DONATION_VERBS = frozenset({"CONTRIBUTED_TO", "DONATED_TO", "MADE_CONTRIBUTION"})


def parse_fec_amount(note):
    m = _FEC_TOTAL.search(note or "")
    return int(m.group(1).replace(",", "")) if m else None


def fmt_usd(n) -> str:
    return "$" + format(int(n), ",")


# --- litigation disposition --------------------------
# Pull the disposition recorded on an Event node's notes. A pending
# (doc-read-needed) marker is normalized to a neutral "pending" label; a recorded
# disposition is carried verbatim (short, factual, paraphrase-safe). The Steward
# "Did NOT settle in mediation" correction is primary-sourced - rendered as-is.
# A node may carry MORE THAN ONE disposition= field: the personal-
# litigation Event nodes keep the CourtListener roster placeholder
# (disposition=[doc_read_needed]) AND a later, doc-read [DISPOSITION ...] tag with
# the real outcome. Prefer the first RECORDED (non-placeholder) value; fall back to
# pending only when every value is a placeholder. Firm-level nodes carry a single
# value, so their rendering is unchanged.
_DISPO = re.compile(r"disposition=([^;|\]]+)")


def _is_pending_dispo(val: str) -> bool:
    v = (val or "").strip().lower()
    return v.startswith("[doc_read") or "doc_read_needed" in v


def disposition(node) -> str:
    vals = _DISPO.findall((node or {}).get("notes") or "")
    if not vals:
        return ""
    recorded = [v.strip() for v in vals if not _is_pending_dispo(v)]
    if recorded:
        return recorded[0]
    return "disposition pending (doc-read)"


# --- per-line dates + recent->oldest sort --------------
# Edge startDate is dirty: ISO (YYYY-MM-DD / YYYY-MM / YYYY), US M/D/YYYY, or empty.
# parse_date_key returns a (year, month, day) sort tuple (missing parts -> 0) so a
# section can be sorted recent->oldest deterministically; an unparseable / empty date
# returns None and sorts LAST. display_date echoes a clean date string for the line.
_ISO_DATE = re.compile(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$")
_US_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def parse_date_key(s):
    """(year, month, day) sort tuple for an edge date string, or None if empty /
    unparseable. Missing month/day default to 0."""
    s = (s or "").strip()
    if not s:
        return None
    m = _ISO_DATE.match(s)
    if m:
        y, mo, d = m.group(1), m.group(2), m.group(3)
        return (int(y), int(mo or 0), int(d or 0))
    m = _US_DATE.match(s)
    if m:
        mo, d, y = m.groups()
        return (int(y), int(mo), int(d))
    return None


def display_date(s) -> str:
    """A clean date string for a per-line date stamp (ISO kept as-is; US M/D/YYYY
    normalized to ISO; unparseable echoed verbatim; empty -> '')."""
    s = (s or "").strip()
    if not s:
        return ""
    m = _US_DATE.match(s)
    if m:
        mo, d, y = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    return s


# --- inline source hyperlinks --------------------------
# A rendered statement that rests on a source with a reachable URL gets an inline
# [anchor](url) on the MINIMAL identifying span (RDP style). The URL is resolved from
# the claim's own source_ids (-> documents_v2.sourceUrl) or, failing that, a url= tag in the
# edge note. resolve_url never guesses: no source_id with a url and no url= tag -> "".
_URL_IN_NOTE = re.compile(r"url\s*=\s*(https?://[^\s;\]]+)", re.IGNORECASE)


def resolve_url(source_ids, documents, note: str = "") -> str:
    """First reachable URL backing a claim: a source_id resolving to a non-empty
    documents_v2.sourceUrl wins; else a url= tag in the edge note; else ''."""
    for sid in source_ids:
        doc = documents.get(sid)
        url = (doc.get("sourceUrl") if doc else "") or ""
        url = url.strip().strip('"')
        if url.startswith("http"):
            return url
    m = _URL_IN_NOTE.search(note or "")
    return m.group(1) if m else ""


def block_url(block, documents) -> str:
    """Resolve a synthesis-sidecar block's link URL: an explicit `url` (verbatim, for
    a source not in canon) wins; else `source_id` -> documents[sid].url; else ''.
    `documents` should be the subgraph's full doc map (Subgraph.all_documents()) so a
    source_id citing a spine / litigation-overlay doc still resolves."""
    if not isinstance(block, dict):
        return ""
    url = (block.get("url") or "").strip().strip('"')
    if url.startswith("http"):
        return url
    sid = block.get("source_id")
    if sid:
        doc = documents.get(sid)
        u = ((doc.get("sourceUrl") if doc else "") or "").strip().strip('"')
        if u.startswith("http"):
            return u
    return ""


def link_span(text: str, anchor: str, url: str) -> str:
    """Wrap the first occurrence of `anchor` in `text` as an inline [anchor](url).
    No url, no anchor, or anchor-not-found -> text unchanged (never the whole
    sentence, never a trailing label)."""
    if not url or not anchor:
        return text
    i = text.find(anchor)
    if i < 0:
        return text
    return text[:i] + f"[{anchor}]({url})" + text[i + len(anchor):]
