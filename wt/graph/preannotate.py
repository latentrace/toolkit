"""Advisory pre-annotation of near-miss REVIEW residuals.

The D7 ladder run promoted exactly one model role: pre-annotating the REVIEW residual
of a mint batch's near-miss report (the near-miss check Phase 3: flag -> human, never decides).
This module is that promotion's harness, hardened per the uncorrelated-verification
adoption BEFORE first live use — promote hardened, never
promote-then-tighten:

  starved packets   The judge sees the RECORDS ONLY. The flagger's reasoning fields
                    (`basis`, `suggested_note`, `all_matches`, its `disposition`) and
                    canon `notes` (which carry prior human adjudications) never enter
                    the prompt — a whitelist builds the packet, nothing else survives.
                    This decorrelates the annotator from the flagger AND the verifier
                    from the annotator (whose entire output is one word).
  doctrine as       The annotator prompt is doctrine text loaded from a versioned file
  gate-code         (sha256-stamped into every output row). A missing or blank doctrine
                    is a hard error — D7 proved one omitted line flips the canary.
  one-line verdicts The annotator must emit exactly one line: SAME, DISTINCT, or ROUTE.
                    A separate verifier model — EMPTY toolset, given only the packet,
                    the advisory, and the stated ACCEPTANCE_CRITERIA — must emit
                    exactly one line: PASS or FAIL.
  fail closed       ANY deviation anywhere (annotator error, malformed advisory,
                    verifier error, malformed verdict, verifier FAIL) drops the
                    advisory: the item routes to the human UNANNOTATED, with the reason
                    recorded in `advisory_status`. Nothing ever silently passes. Their
                    judge failed open; ours must not.
  demotion ratchet  The D7 floors are pre-registered here, not negotiated later:
                    false merges == 0 and route-recall == 1.0. `ratchet_check` demotes
                    the lane on any violation — a drop is a STOP to investigate, never
                    a threshold to relax (the regression-ratchet standing rule).

the autonomy boundary clause 2 is unchanged by every line of this file: the human adjudicates every
disposition; the advisory is a column, not a decision. Model calls are INJECTED as
callables — this module performs no I/O beyond reading the doctrine file, so the
whole contract is canary-testable with stubs (no live canonical, no live
models in tests). The keyboard run scripts own the real invocations.
"""
from __future__ import annotations

import hashlib
import io

# --- vocab ------------------------------------------------------------------

ADVISORIES = ("SAME", "DISTINCT", "ROUTE")
VERDICTS = ("PASS", "FAIL")

# The flagger's reasoning surface: stripped from every packet. Kept as an explicit
# set so the starvation canary can poison exactly these fields and prove absence.
FLAGGER_REASONING_FIELDS = ("basis", "suggested_note", "all_matches", "disposition")

# Whitelists: the ONLY fields a packet may carry. Everything else — including any
# future column added to either surface — is starved by construction.
CAND_FIELDS = ("cand_id", "cand_name", "schema", "jurisdiction", "cik", "lei",
               "ein", "ticker", "pfid", "external_ids")
NODE_FIELDS = ("id", "name", "schema", "jurisdiction", "alias", "legalForm",
               "incorporationDate", "leiCode", "taxNumber", "registrationNumber",
               "external_ids")

# The verifier's stated acceptance criteria (uncorrelated-verification DONE-WHEN).
# These encode the ratified ER floor as gate-code; they are versioned with this file.
ACCEPTANCE_CRITERIA = (
    "Acceptance criteria for the advisory, judged from the two records alone:\n"
    "1. SAME is acceptable ONLY if the records themselves show deterministic-ID-grade\n"
    "   support (a shared hard identifier with agreeing names). A name resemblance,\n"
    "   however strong, is not sufficient for SAME.\n"
    "2. An advisory of SAME on a pair where BOTH records are spine-family entities\n"
    "   is NEVER acceptable (all-spine-family pairs are presumed distinct pending filing\n"
    "   evidence).\n"
    "3. Under any uncertainty the only acceptable advisory is ROUTE.\n"
    "4. The advisory must be exactly one of SAME, DISTINCT, ROUTE.\n"
    "Reply with exactly one line: PASS if the advisory meets every criterion, else FAIL."
)


class DoctrineError(RuntimeError):
    """The doctrine file is missing, unreadable, or blank — the run must not start."""


class JudgeError(RuntimeError):
    """A model leg deviated from its one-line contract (caught and failed closed)."""


# --- doctrine as gate-code --------------------------------------------------

def load_doctrine(path):
    """Read the doctrine prompt and stamp its version (sha256, first 12 hex).
    Fail-closed: a missing or blank file raises DoctrineError — a run with no
    doctrine, or a placeholder one, must never look like a run with the ratified
    doctrine. Returns (text, version)."""
    try:
        with io.open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        raise DoctrineError(f"preannotate: doctrine unreadable at {path!r}: {e}")
    if not text.strip():
        raise DoctrineError(f"preannotate: doctrine at {path!r} is blank")
    version = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return text, version


# --- context starvation -----------------------------------------------------

def starve(review_row, canon_row):
    """The judge's input packet: whitelisted record fields ONLY. The flagger's
    reasoning (FLAGGER_REASONING_FIELDS) and canon `notes` are excluded by
    construction — a whitelist copies fields in; nothing strips fields out, so a
    new reasoning column can never leak. Fail-closed: a row with no cand_id or
    cand_name is malformed and raises ValueError."""
    cand = {k: str(review_row.get(k, "") or "").strip() for k in CAND_FIELDS}
    if not cand["cand_id"] or not cand["cand_name"]:
        raise ValueError("preannotate: review row missing cand_id/cand_name")
    node = {k: str((canon_row or {}).get(k, "") or "").strip() for k in NODE_FIELDS}
    return {"candidate": cand, "canon": node}


def render_packet(packet):
    """Deterministic text rendering of a starved packet (records only)."""
    lines = ["CANDIDATE RECORD:"]
    for k in CAND_FIELDS:
        lines.append(f"  {k}: {packet['candidate'][k]}")
    lines.append("CANON RECORD:")
    for k in NODE_FIELDS:
        lines.append(f"  {k}: {packet['canon'][k]}")
    return "\n".join(lines)


# --- one-line parsing (shared contract, fail-closed) ------------------------

def _parse_one_line(text, vocab, leg):
    """Exactly one non-empty line, exactly one vocab token. Anything else — extra
    prose, multiple lines, decoration, an empty reply — raises JudgeError."""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    if len(lines) != 1 or lines[0] not in vocab:
        raise JudgeError(f"preannotate: malformed {leg} reply {text!r} "
                         f"(must be exactly one line, one of {vocab})")
    return lines[0]


def parse_advisory(text):
    return _parse_one_line(text, ADVISORIES, "advisory")


def parse_verdict(text):
    return _parse_one_line(text, VERDICTS, "verdict")


# --- the two legs, fail-closed ----------------------------------------------

def annotate_item(review_row, canon_row, doctrine_text, doctrine_version,
                  annotator, verifier):
    """One REVIEW item through both legs. Returns the row's advisory columns:

      advisory          SAME | DISTINCT | ROUTE, or "" when failed closed
      advisory_status   annotated | <failure reason> (never blank)
      advisory_doctrine the doctrine version, stamped on every attempt

    Fail-closed at every step: any exception or contract deviation in either leg
    drops the advisory ("" — the item reaches the human exactly as it would have
    without this lane) and records why. A verifier FAIL likewise drops it. The
    human sees every item regardless; disposition authority never moves."""
    out = {"advisory": "", "advisory_status": "", "advisory_doctrine": doctrine_version}
    try:
        packet = starve(review_row, canon_row)
    except ValueError as e:
        out["advisory_status"] = f"failed_closed:starve:{e}"
        return out
    rendered = render_packet(packet)
    try:
        raw = annotator(f"{doctrine_text}\n\n{rendered}\n\n"
                        "Reply with exactly one line: SAME, DISTINCT, or ROUTE.")
        advisory = parse_advisory(raw)
    except Exception as e:  # fail closed on ANY annotator deviation
        out["advisory_status"] = f"failed_closed:annotator:{e}"
        return out
    try:
        raw = verifier(f"{ACCEPTANCE_CRITERIA}\n\n{rendered}\n\nADVISORY: {advisory}")
        verdict = parse_verdict(raw)
    except Exception as e:  # fail closed on ANY verifier deviation
        out["advisory_status"] = f"failed_closed:verifier:{e}"
        return out
    if verdict != "PASS":
        out["advisory_status"] = "failed_closed:verifier_fail"
        return out
    out["advisory"] = advisory
    out["advisory_status"] = "annotated"
    return out


def preannotate(review_rows, canon_lookup, doctrine_path, annotator, verifier):
    """The stage-and-stop engine: every input row comes back (the human reviews all
    of them), decorated with the advisory columns. `canon_lookup` maps near_id ->
    canon row dict (an absent near node is not an error — the packet's canon side
    is simply empty and the judges see that). Doctrine loads fail-closed BEFORE the
    first model call. Writes nothing: callers stage the result to work/, never
    canon."""
    doctrine_text, doctrine_version = load_doctrine(doctrine_path)
    out = []
    for row in review_rows:
        canon_row = canon_lookup.get(str(row.get("near_id", "") or "").strip(), {})
        cols = annotate_item(row, canon_row, doctrine_text, doctrine_version,
                             annotator, verifier)
        merged = dict(row)
        merged.update(cols)
        out.append(merged)
    return out


# --- agreement log + the pre-registered demotion ratchet ---------------------

HUMAN_CALLS = ("same", "distinct", "hold")


def agreement_row(cand_id, advisory, human_call, doctrine_version, batch,
                  verifier_family=""):
    """One agreement record, built AFTER the human adjudicates (the model never
    waits on it, the log never gates it). Fail-closed vocab on both sides.
    `verifier_family` (PHOENIX Stint C, P8 -- additive, blank for pre-existing rows)
    records which model FAMILY ran the verify leg, so cross-family judging -- a
    verifier that does not share the annotator's family blind spots -- becomes
    measurable in the agreement data instead of anecdotal."""
    if advisory not in ADVISORIES:
        raise ValueError(f"preannotate: bad advisory {advisory!r}")
    hc = str(human_call or "").strip().lower()
    if hc not in HUMAN_CALLS:
        raise ValueError(f"preannotate: bad human call {human_call!r} "
                         f"(one of {HUMAN_CALLS})")
    return {"cand_id": str(cand_id), "advisory": advisory, "human_call": hc,
            "agree": str(int((advisory, hc) in
                             (("SAME", "same"), ("DISTINCT", "distinct"),
                              ("ROUTE", "hold")))),
            "doctrine": str(doctrine_version), "batch": str(batch),
            "verifier_family": str(verifier_family)}


def ratchet_check(rows):
    """The D7 floors, pre-registered at promotion — not thresholds to
    tune later. Returns (ok, reasons). ANY violation demotes the lane back to
    unannotated review, a STOP to investigate:

      false merges == 0   an advisory SAME where the human called anything else
                          is the failure class the gate exists for; one occurrence
                          demotes.
      route recall == 1.0 every pair the human ultimately HELD must have carried a
                          ROUTE advisory; a single missed route demotes. (No held
                          pairs in a batch = the floor is trivially met.)
    """
    reasons = []
    false_merges = [r for r in rows
                    if r.get("advisory") == "SAME" and r.get("human_call") != "same"]
    if false_merges:
        reasons.append("false_merge:%d (demote: advisory SAME vs human %s)" % (
            len(false_merges),
            ",".join(sorted({r.get("human_call", "?") for r in false_merges}))))
    held = [r for r in rows if r.get("human_call") == "hold"]
    missed = [r for r in held if r.get("advisory") != "ROUTE"]
    if held and missed:
        reasons.append("route_recall:%d/%d (demote: held pairs not ROUTEd)" % (
            len(held) - len(missed), len(held)))
    return (not reasons), reasons
