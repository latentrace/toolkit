"""Controlled vocabularies for canon's enumerated columns (the CBox layer).

One CSV per scheme under inputs/vocab/. A row is a concept: one preferred label
(the value canon stores), a genus-differentia definition, optional alternative
labels, and a lifecycle status. A deprecated concept keeps its row and names the
concept to USE instead; nothing is ever deleted (append-only, like canon).

    load(scheme)              -> list of row dicts (the file as written)
    index(scheme)             -> Index: preferred -> row, alternative -> preferred
    check_rows(kind, rows)    -> [Finding]  (unknown value, deprecated use, GAP sentinel)
    check_tie_kinds(rows, ix) -> [Finding]  (a documentary edge whose role is not a tie kind)
    verdict(findings, label)  -> one line: "<LABEL>: GREEN ..." | "<LABEL>: RED n findings"

Pure and read-only. Tests read the frozen canary fixture, never live canon; the live sweep is a `live_graph` canary and an orient-time lint.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

from wt import paths

VOCAB_DIR = paths.ROOT / "inputs" / "vocab"
SCHEMES = ("doc_type", "relationship_canonical", "tie_kind")
STATUSES = ("proposed", "approved", "active", "deprecated", "retired")
GAP_SENTINEL = re.compile(r"^\[GAP:")
_ALT_SEP = re.compile(r"[|;]")


@dataclass(frozen=True)
class Finding:
    kind: str        # unknown_value | deprecated_value | gap_sentinel | integrity
    scheme: str
    row_id: str
    value: str
    detail: str

    def line(self) -> str:
        return f"{self.kind} {self.scheme} {self.row_id} {self.value!r}: {self.detail}"


@dataclass
class Index:
    scheme: str
    rows: list
    preferred: dict          # pref_label -> row
    alternative: dict        # alt_label (lower) -> pref_label

    def resolve(self, value: str):
        """(preferred label or None, row or None, via_alt: bool)."""
        v = (value or "").strip()
        if v in self.preferred:
            return v, self.preferred[v], False
        p = self.alternative.get(v.lower())
        if p:
            return p, self.preferred[p], True
        return None, None, False


def _path(scheme: str) -> Path:
    if scheme not in SCHEMES:
        raise ValueError(f"unknown vocabulary scheme {scheme!r}; known: {SCHEMES}")
    return VOCAB_DIR / f"{scheme}.csv"


def load(scheme: str, root: Path | None = None) -> list:
    p = (Path(root) / "inputs" / "vocab" / f"{scheme}.csv") if root else _path(scheme)
    with io.open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def alt_labels(row: dict) -> list:
    return [a.strip() for a in _ALT_SEP.split(row.get("alt_labels") or "") if a.strip()]


def index(scheme: str, root: Path | None = None) -> Index:
    rows = load(scheme, root)
    pref = {r["pref_label"].strip(): r for r in rows}
    alt = {}
    for r in rows:
        for a in alt_labels(r):
            alt[a.lower()] = r["pref_label"].strip()
    return Index(scheme, rows, pref, alt)


def integrity(idx: Index) -> list:
    """The SKOS integrity conditions, in CSV terms: unique preferred labels
    (case-insensitive), no alternative label equal to another concept's preferred
    label, a definition on every non-retired concept, a known status, and a
    USE pointer (replaced_by) on every deprecated concept that resolves."""
    out = []
    seen = {}
    for r in idx.rows:
        p = r["pref_label"].strip()
        low = p.lower()
        if low in seen:
            out.append(Finding("integrity", idx.scheme, p, p, f"duplicate preferred label (also {seen[low]!r})"))
        seen[low] = p
        st = (r.get("status") or "").strip()
        if st not in STATUSES:
            out.append(Finding("integrity", idx.scheme, p, st, f"status not in {STATUSES}"))
        if st != "retired" and not (r.get("definition") or "").strip():
            out.append(Finding("integrity", idx.scheme, p, p, "no definition"))
        if st == "deprecated":
            rb = (r.get("replaced_by") or "").strip()
            if not rb or rb not in idx.preferred:
                out.append(Finding("integrity", idx.scheme, p, rb, "deprecated without a resolving replaced_by"))
    for a_low, p in idx.alternative.items():
        for q in idx.preferred:
            if q.lower() == a_low and q != p:
                out.append(Finding("integrity", idx.scheme, p, q, "alternative label equals another concept's preferred label"))
    return out


# --------------------------------------------------------------------------- #
# row checks (what the gate, the lint and the canary all call)
# --------------------------------------------------------------------------- #
def check_rows(kind: str, rows: list, indexes: dict) -> list:
    """kind in {'edges', 'documents', 'nodes'}. `indexes` maps scheme -> Index.
    Returns findings; an empty list is GREEN for that table."""
    out = []
    if kind == "edges":
        idx = indexes["relationship_canonical"]
        for r in rows:
            v = (r.get("relationship_canonical") or "").strip()
            p, row, via_alt = idx.resolve(v)
            if p is None:
                out.append(Finding("unknown_value", idx.scheme, r.get("edge_id", "?"), v, "not a preferred or alternative label"))
            elif via_alt or (row.get("status") == "deprecated"):
                use = row.get("replaced_by") or p
                out.append(Finding("deprecated_value", idx.scheme, r.get("edge_id", "?"), v, f"USE {use}"))
    elif kind == "documents":
        idx = indexes["doc_type"]
        for r in rows:
            v = (r.get("doc_type") or "").strip()
            p, row, via_alt = idx.resolve(v)
            if p is None:
                out.append(Finding("unknown_value", idx.scheme, r.get("id", "?"), v, "not a preferred or alternative label"))
            elif via_alt or (row.get("status") == "deprecated"):
                use = row.get("replaced_by") or p
                out.append(Finding("deprecated_value", idx.scheme, r.get("id", "?"), v, f"USE {use}"))
    elif kind == "nodes":
        for r in rows:
            v = (r.get("classification") or "").strip()
            if GAP_SENTINEL.match(v):
                out.append(Finding("gap_sentinel", "classification", r.get("id", "?"), v,
                                   "workflow state in a controlled field; move to a dated note"))
    else:
        raise ValueError(f"unknown row kind {kind!r}")
    return out


# --------------------------------------------------------------------------- #
# the tie-kind check: what a record shows about an entity it names
# --------------------------------------------------------------------------- #
# A documentary edge (a verb in some tie kind's `applies_to`) stores its kind in `role`, the cell
# FtM's Documentation:role and UnknownLink:role read after the verb. A blank role is unclassified,
# not a bare mention: the classifier writes mentioned_only when the record shows nothing more.
TIE_KIND_DEFAULT = "mentioned_only"


def tie_verbs(idx: Index) -> set:
    """The verbs whose edges carry a tie kind, from the scheme's `applies_to` column."""
    return {v.strip() for r in idx.rows for v in (r.get("applies_to") or "").split("|") if v.strip()}


def check_tie_kinds(rows: list, indexes: dict) -> list:
    """Findings for edge rows on a documentary verb whose `role` is not a tie kind's preferred label:
    unknown_value for an unknown or blank role, deprecated_value (USE <kind>) for an alternative label
    or a deprecated kind. Rows on any other verb are not read."""
    idx = indexes["tie_kind"]
    verbs = tie_verbs(idx)
    out = []
    for r in rows:
        if (r.get("relationship_canonical") or "").strip() not in verbs:
            continue
        v = (r.get("role") or "").strip()
        eid = r.get("edge_id", "?")
        if not v:
            out.append(Finding("unknown_value", idx.scheme, eid, v,
                               "blank role on a documentary edge; write %s when the record shows nothing more"
                               % TIE_KIND_DEFAULT))
            continue
        p, row, via_alt = idx.resolve(v)
        if p is None:
            out.append(Finding("unknown_value", idx.scheme, eid, v, "not a tie kind"))
        elif via_alt or row.get("status") == "deprecated":
            out.append(Finding("deprecated_value", idx.scheme, eid, v, "USE %s" % (row.get("replaced_by") or p)))
    return out


# A scheme a fixture root may leave out: a root written before the scheme existed holds the two
# core schemes only, and a caller that never reads tie kinds should not need the file.
OPTIONAL_UNDER_ROOT = ("tie_kind",)


def load_indexes(root: Path | None = None) -> dict:
    out = {}
    for s in SCHEMES:
        if root is not None and s in OPTIONAL_UNDER_ROOT and \
                not (Path(root) / "inputs" / "vocab" / f"{s}.csv").exists():
            continue
        out[s] = index(s, root)
    return out


def verdict(label: str, findings: list, extra: str = "") -> str:
    if findings:
        return f"{label}: RED {len(findings)} finding(s)" + (f" {extra}" if extra else "")
    return f"{label}: GREEN" + (f" {extra}" if extra else "")


# --------------------------------------------------------------------------- #
# the fold check: a staged fold names why the verb fits
# --------------------------------------------------------------------------- #
# A staged edge row "folds" when it lands on the generic verb, or on a verb whose vocabulary edge is
# FtM Payment while nothing on the row names money. Either is allowed, but only with a stated reason:
# `[FOLD: <reason>]` in notes. Gate check #7 calls check_folds on staged rows only, so a row already in
# canon is never re-checked.
GENERIC_VERB = "RELATED_TO"
MONEY_EDGE = "Payment"
FOLD_TAG = re.compile(r"\[FOLD:([^\]]*)\]")

# The money words, matched case-insensitively at a word start (an underscore or a digit counts as a
# break, so `paid_consulting_fee` and `fee2` match and `coffee` does not). "contribut-" is not on the
# list: CONTRIBUTED_TO is defined as money OR effort, so the word alone names no money.
MONEY_WORDS = (
    r"pa(?:id|y|ys|ying|yment|yments|yout|youts|yroll|yee|yer)",
    r"fees?", r"grants?", r"grantee", r"grantor", r"donat\w*", r"donors?",
    r"fund(?:s|ed|ing|er|ers|raiser\w*|raising)?", r"salar(?:y|ies)", r"wages?", r"compensat\w*",
    r"honorari(?:um|a|ums)", r"stipends?", r"retainers?", r"remunerat\w*", r"reimburs\w*",
    r"loan\w*", r"lent", r"lend\w*", r"debts?", r"invest\w*", r"financ\w*", r"subsid\w*",
    r"money", r"monies", r"cash", r"dollars?", r"usd", r"eur", r"euros?", r"gbp", r"pounds sterling",
    r"rubles?", r"roubles?", r"price[ds]?", r"purchas\w*", r"bought", r"sold", r"sales?",
    r"spen[dt]\w*", r"wire[ds]?", r"wiring", r"bribe\w*", r"kickbacks?",
)
MONEY_SYMBOLS = ("$", "€", "£")          # dollar, euro, pound sign
_MONEY_RE = re.compile(r"(?<![a-z])(?:" + "|".join(MONEY_WORDS) + r")(?![a-z])", re.IGNORECASE)
_URL_RE = re.compile(r"(?:URL=|https?://)\S+", re.IGNORECASE)


def names_money(text: str) -> bool:
    """True when `text` names money: a word from MONEY_WORDS or a currency sign. URLs are dropped
    first, since a provenance tag's address is not the row's words."""
    t = _URL_RE.sub(" ", text or "")
    return any(s in t for s in MONEY_SYMBOLS) or bool(_MONEY_RE.search(t))


def fold_reason(notes: str):
    """The stated reason of the last `[FOLD: ...]` tag in notes, or None (an empty tag is no reason)."""
    found = [m.strip() for m in FOLD_TAG.findall(notes or "")]
    found = [m for m in found if m]
    return found[-1] if found else None


def fold_kind(row: dict, indexes: dict):
    """Why a row folds, or None: 'generic' for RELATED_TO, 'money' for a Payment-edged verb whose
    original_verb, role and notes name no money and whose amountUsd is blank."""
    idx = indexes["relationship_canonical"]
    p, vrow, _via_alt = idx.resolve(row.get("relationship_canonical") or "")
    if p is None:
        return None                                   # an unknown verb is check #7's own finding
    if p == GENERIC_VERB:
        return "generic"
    if (vrow.get("ftm_edge") or "").strip() == MONEY_EDGE and not (row.get("amountUsd") or "").strip():
        words = " ".join(str(row.get(c) or "") for c in ("original_verb", "role", "notes"))
        if not names_money(words):
            return "money"
    return None


def _staged(row: dict, baseline) -> bool:
    if baseline is None:
        return True
    eid = (row.get("edge_id") or "").strip()
    key = ((row.get("relationship_canonical") or "").strip(), (row.get("amountUsd") or "").strip())
    return baseline.get(eid) != key


def check_folds(rows: list, indexes: dict, baseline: dict | None = None):
    """(findings, lines) over staged edge rows. `baseline` maps edge_id -> (relationship_canonical,
    amountUsd) for the rows already in canon; a row it holds unchanged is not staged and is skipped
    (None checks every row). An unreasoned fold is a `fold_unreasoned` Finding; a reasoned fold is a
    line that prints its reason."""
    findings, lines = [], []
    for r in rows:
        if not _staged(r, baseline):
            continue
        kind = fold_kind(r, indexes)
        if kind is None:
            continue
        verb = (r.get("relationship_canonical") or "").strip()
        eid = r.get("edge_id", "?")
        why = ("%s is the generic verb" % verb if kind == "generic" else
               "%s is %s-edged but original_verb, role and notes name no money and amountUsd is blank"
               % (verb, MONEY_EDGE))
        reason = fold_reason(r.get("notes") or "")
        if reason:
            lines.append("fold %s %s (%s): %s" % (eid, verb, kind, reason))
        else:
            findings.append(Finding("fold_unreasoned", "relationship_canonical", eid, verb,
                                    why + "; name why it fits with [FOLD: <reason>] in notes"))
    return findings, lines
