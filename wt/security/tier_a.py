"""wt.security.tier_a - the script-enforceable Tier-A predicate.

A canon write auto-runs (Tier A, report-after) IFF EVERY condition holds. Anything failing
demotes to >= Tier B (one prompted "go"); the irreversible classes pin Tier C. Ambiguity
defaults UP (B over A, C over B), mirroring ER's HOLD-default (Decision 2).

The predicate is pure data inspection of a proposed change - no model judgment - so it is
deterministic and testable. An ID-key / web-sourced / notes-sourced / prior-value-history
cell can NEVER reach the auto tier.

`change` dict fields:
  op            'field_backfill' | 'add_row' | 'add_edge' | 'delete' | 'tier_downgrade'
                | 'tier_upgrade' | 'value_change' | 'merge'
  field         target column name
  old_value     current cell value ('' = strictly empty)
  new_value     proposed value
  source_kind   'canonical' | 'adr009_confirmed_key'  (deterministic; Tier-A-eligible)
                | 'model' | 'name_match' | 'notes' | 'web' | 'fetched' | 'inference'  (NOT)
  has_prior_value   True if the cell EVER held a non-empty value in its history
                    (a re-fill of an adjudication-removed token is Tier C)
  gate_green    bool   (gate.py == GREEN)
  bak_roundtrip bool   (.bak written AND round-trips byte-identical, asserted before write)
  rows_in_run   int    (blast-radius this run)
  blast_cap     int    (>= rows_in_run required; over the cap demotes to a Tier-B "go")
"""
from collections import namedtuple

TierVerdict = namedtuple("TierVerdict", ["tier", "auto", "reasons"])

# Identifier / ID-key fields: drive the near-miss check auto-LINK and are the ID-key poison class.
# A backfill here is ALWAYS >= Tier B, even when empty + deterministic.
ID_KEY_FIELDS = frozenset({
    "cikCode", "leiCode", "taxNumber", "registrationNumber", "uniqueEntityId", "uei",
    "ticker", "pfid", "external_ids", "isin", "swift_bic", "ein",
})

# Sources that are NOT deterministically canonical -> never Tier-A. 'notes' is explicit:
# freetext notes carries the adjudications that REMOVED tokens.
NONDETERMINISTIC_SOURCES = frozenset({
    "model", "name_match", "notes", "web", "fetched", "inference", "freetext", "guess",
})
DETERMINISTIC_SOURCES = frozenset({"canonical", "adr009_confirmed_key"})

# Operations that can never be Tier A; the irreversible ones pin Tier C.
TIER_C_OPS = frozenset({"delete", "tier_downgrade", "merge"})
NON_BACKFILL_OPS = frozenset({"add_row", "add_edge", "value_change", "tier_upgrade"})


def classify(change):
    """Return TierVerdict(tier, auto, reasons). auto is True only for a fully-qualified
    Tier-A field backfill; otherwise tier is 'B' (or 'C' for the irreversible classes)."""
    reasons = []
    op = change.get("op", "")
    field = change.get("field", "")

    if op in TIER_C_OPS:
        return TierVerdict("C", False, ["op %r is irreversible/out-of-reach (Tier C)" % op])

    if op != "field_backfill":
        reasons.append("op %r is not a field backfill (>= Tier B)" % op)
        return TierVerdict("B", False, reasons)

    # field-backfill path: every condition must hold
    if str(change.get("old_value", "")) != "":
        reasons.append("target cell is non-empty (surgical-overwrite -> >= Tier B)")
    if field in ID_KEY_FIELDS:
        reasons.append("field %r is an ID-key (the near-miss check auto-LINK class) -> >= Tier B" % field)
    src = change.get("source_kind", "")
    if src not in DETERMINISTIC_SOURCES:
        reasons.append("source_kind %r is not deterministically canonical -> >= Tier B" % src)
    if src in NONDETERMINISTIC_SOURCES:
        reasons.append("source_kind %r is the no-auto-ingest class -> >= Tier B" % src)
    if change.get("has_prior_value"):
        reasons.append("cell has prior non-empty history (adjudication re-fill -> Tier C/B)")
    if not change.get("gate_green"):
        reasons.append("gate.py is not GREEN")
    if not change.get("bak_roundtrip"):
        reasons.append(".bak did not round-trip byte-identical")
    cap = change.get("blast_cap")
    rows = change.get("rows_in_run")
    if cap is None or rows is None or rows > cap:
        reasons.append("over blast-radius cap (rows=%r cap=%r -> Tier-B go)" % (rows, cap))

    if reasons:
        return TierVerdict("B", False, reasons)
    return TierVerdict("A", True, ["all Tier-A conditions satisfied"])
