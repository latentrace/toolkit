"""Suggest the controlled-vocabulary label for a value the gate cannot resolve. Prints; never applies.

When a staged row carries a
`relationship_canonical` or `doc_type` the vocabulary does not hold, `wt.vocab.check_rows` reports
an unknown value and stops there. This module puts a suggestion beside that finding. Choosing the
label stays manual: the person staging the diff picks it, and a new concept is the maintainer's call
(inputs/vocab/README.md). Nothing here writes a row, a vocabulary file or canon.

The order of work:
  1. code first (`resolve_code`): preferred label, alternative label, the same after case, space
     and hyphen folding, then a deprecated concept's USE pointer. A value code resolves never
     reaches the model;
  2. the residue goes to the model as one Choice over the scheme's active labels (each option's
     description is the concept's definition) plus `none`, with the value and its row context as
     the state. The top three come back with their probabilities and p(none);
  3. status and dates are code's call (`temporal`): a current/former pair in the vocabulary
     (scope_note "Temporal variant of X", or "Former; X is current") is offered to the model as its
     base concept only, and code applies the former label when the row's status or endDate says the
     relationship ended;
  4. direction is code's flag (`flip_suspected`): a concept whose polarity_note fixes the stored
     direction ("canon stores child -> parent") carries that note, and a value that names the
     target's role, or the passive of the concept's verb, is flagged as a likely source/target flip.

    py -3.13 -m wt.decide.vocab_suggest <staged csv or dir>

reads each CSV with a vocabulary column, runs the gate's own check, and prints the findings with a
suggestion under each unknown value. ASCII-only stdout. It makes no call when the diff is GREEN.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from wt import paths, vocab
from wt.decide.client import MAX_OPTIONS, choice

QID = "vocab_label"
NONE = "none"
NONE_TEXT = "No existing concept fits; propose a new one (the maintainer's call, inputs/vocab README)."
INSTRUCTIONS = {
    "relationship_canonical": (
        "A staged edge between two records carries `value` as its relationship verb; `context` holds "
        "other fields of the same row (the verb as first written, the role or post, and the schema of "
        "each end). Which concept in this controlled vocabulary does the value mean? Judge the kind of "
        "relationship only, not which way it points or whether it has ended. Choose `none` if no "
        "concept fits."),
    "doc_type": (
        "A staged document record is described by `context`: its title, the outlet that published it "
        "and the host of its source URL. `value` is the type the row carries, if any. Which document "
        "type in this controlled vocabulary is it? Choose `none` if no type fits."),
}
MODEL_KEYS = {
    "relationship_canonical": ("original_verb", "role", "post", "source_schema", "target_schema"),
    "doc_type": ("name", "outlet", "host"),
}
ENDED = frozenset({"resigned", "divested", "dismissed", "fired", "withdrawn", "former", "ended",
                   "terminated", "sold", "inactive"})
KIND = {"relationship_canonical": "edges", "doc_type": "documents"}
ID_COL = {"edges": "edge_id", "documents": "id"}
_TEMPORAL = (re.compile(r"Temporal variant of ([A-Z][A-Z_]+)"), re.compile(r"^Former;\s*([A-Z][A-Z_]+) is current"))
_STORED = re.compile(r"canon stores ([^;]+?)\s*->\s*([^;]+)")


@dataclass
class Suggestion:
    scheme: str
    value: str
    via: str = ""                                    # code | model
    label: str = ""                                  # the suggestion after code's status rule; "" = none
    top: list = field(default_factory=list)          # [(label, p)] base concepts, high to low
    p_none: float = 0.0
    flip: bool = False
    note: str = ""
    calls: int = 0
    input_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""


def _norm(s):
    return re.sub(r"[\s_\-]+", "_", (s or "").strip()).upper()


# --- code first -------------------------------------------------------------------

def use_label(idx, label):
    """Follow a deprecated concept's replaced_by to the label the vocabulary says to USE today."""
    seen = set()
    while label in idx.preferred and idx.preferred[label].get("status") == "deprecated" and label not in seen:
        seen.add(label)
        nxt = (idx.preferred[label].get("replaced_by") or "").strip()
        if not nxt:
            break
        label = nxt
    return label


def resolve_code(idx, value):
    """The label code reaches without a model, or None."""
    v = (value or "").strip()
    if not v:
        return None
    p, _row, _alt = idx.resolve(v)
    if p is None:
        n = _norm(v)
        p = next((q for q in idx.preferred if _norm(q) == n), None)
        if p is None:
            p = next((q for a, q in idx.alternative.items() if _norm(a) == n), None)
    return use_label(idx, p) if p else None


# --- status and dates -----------------------------------------------------------------

def former_map(idx):
    """{base: former} for each current/former pair the vocabulary's scope notes declare."""
    out = {}
    for r in idx.rows:
        for rx in _TEMPORAL:
            m = rx.search(r.get("scope_note") or "")
            if m and m.group(1) in idx.preferred:
                out[m.group(1)] = r["pref_label"].strip()
    return out


def base(idx, label):
    inv = {f: b for b, f in former_map(idx).items()}
    return inv.get(label, label)


def _ended(ctx):
    return (ctx.get("status") or "").strip().lower() in ENDED or bool((ctx.get("endDate") or "").strip())


def temporal(idx, label, ctx):
    """The former label when the row says the relationship ended; code never un-ends a row."""
    fm = former_map(idx)
    return fm[label] if label in fm and _ended(ctx or {}) else label


# --- direction -----------------------------------------------------------------------------

def _words(s):
    return set(re.findall(r"[a-z]+", (s or "").lower()))


def flip_suspected(idx, value, label):
    """True when `value` likely reads target -> source against the concept's stored direction."""
    row = idx.preferred.get(label)
    if not row or not value:
        return False
    vw, lw = _words(value), _words(label)
    m = _STORED.search(row.get("polarity_note") or "")
    if m:
        src, tgt = _words(m.group(1)), _words(m.group(2))
        if (tgt - src) & vw and not (src - tgt) & vw:
            return True
    if ("by" in vw) != ("by" in lw):                  # the passive of the concept's own verb
        stem_v = {w[:5] for w in vw - {"by"} if len(w) >= 5}
        stem_l = {w[:5] for w in lw - {"by"} if len(w) >= 5}
        if stem_v & stem_l:
            return True
    return False


def direction_note(row):
    pol = (row or {}).get("polarity_note") or ""
    return f"direction: {pol}" if "canon stores" in pol else ""


# --- the model's residue ----------------------------------------------------------------------

def options(idx, reverse=False):
    """{label: definition} over active concepts, former variants left to code, plus `none` last."""
    formers = set(former_map(idx).values())
    labels = [r["pref_label"].strip() for r in idx.rows
              if (r.get("status") or "").strip() == "active" and r["pref_label"].strip() not in formers]
    if reverse:
        labels.reverse()
    if len(labels) > MAX_OPTIONS - 1:
        raise ValueError(f"a choice holds {MAX_OPTIONS - 1} labels plus `none`; {idx.scheme} has {len(labels)}")
    out = {lab: (idx.preferred[lab].get("definition") or "").strip() or None for lab in labels}
    out[NONE] = NONE_TEXT
    return out


def document_context(row):
    host = (urlparse((row.get("sourceUrl") or "").strip()).hostname or "").lower()
    return {"name": (row.get("name") or "").strip(), "outlet": (row.get("outlet") or "").strip(),
            "host": host.removeprefix("www.")}


def edge_context(row, schemas):
    ctx = {k: (row.get(k) or "").strip() for k in ("original_verb", "role", "post", "status", "endDate")}
    ctx["source_schema"] = schemas.get((row.get("source") or "").strip(), "")
    ctx["target_schema"] = schemas.get((row.get("target") or "").strip(), "")
    return ctx


def _finish(s, idx, ctx, top_label):
    notes = []
    if top_label:
        s.label = temporal(idx, top_label, ctx)
        if s.label != top_label:
            notes.append(f"status/dates: code applied {s.label} (status={ctx.get('status', '')!r}, "
                         f"endDate={ctx.get('endDate', '')!r})")
        if s.scheme == "relationship_canonical":
            s.flip = flip_suspected(idx, s.value or ctx.get("original_verb", ""), top_label)
            dn = direction_note(idx.preferred.get(top_label))
            if dn:
                notes.append(dn)
            if s.flip:
                notes.append("flip suspected: the value reads the other way; check source and target")
    s.note = "; ".join(notes)
    return s


def suggest(scheme, value, context, decider, indexes=None, reverse=False, purpose="vocab_suggest", top=3):
    indexes = indexes or vocab.load_indexes()
    idx = indexes[scheme]
    ctx = dict(context or {})
    s = Suggestion(scheme=scheme, value=(value or "").strip())
    code = resolve_code(idx, s.value)
    if code:
        s.via, s.top = "code", [(code, 1.0)]
        return _finish(s, idx, ctx, code)
    opts = options(idx, reverse=reverse)
    state = {"value": s.value, "context": {k: ctx[k] for k in MODEL_KEYS[scheme] if ctx.get(k)}}
    d = decider.decide(state, {QID: choice(INSTRUCTIONS[scheme], opts)}, purpose=purpose)
    probs = d.probabilities(QID)
    pos = {k: i for i, k in enumerate(opts)}
    ranked = sorted(((k, float(probs.get(k, 0.0))) for k in opts if k != NONE),
                    key=lambda t: (-t[1], pos[t[0]]))
    s.via, s.top, s.p_none = "model", ranked[:top], float(probs.get(NONE, 0.0))
    s.calls, s.input_tokens, s.cost_usd, s.model = 1, d.input_tokens, d.cost_usd, d.model
    lead = ranked[0][0] if ranked and ranked[0][1] > s.p_none else ""
    return _finish(s, idx, ctx, lead)


def render(s):
    if s.via == "code":
        head = f"SUGGEST {s.label} (via code)"
    else:
        tops = ", ".join(f"{k} {p:.2f}" for k, p in s.top)
        head = (f"SUGGEST {s.label or NONE} (via model {s.model}; top: {tops}; p(none) {s.p_none:.2f})")
    return head + (f" [{s.note}]" if s.note else "")


# --- CLI ------------------------------------------------------------------------------------------

def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        return list(rd.fieldnames or []), list(rd)


def _schemas(stage_files):
    out = {}
    srcs = [paths.NODES] + [f for f in stage_files if f.name.lower().startswith("nodes")]
    for f in srcs:
        if Path(f).exists():
            _h, rows = _read(f)
            out.update({(r.get("id") or "").strip(): (r.get("schema") or "").strip() for r in rows})
    return out


def main(argv=None, decider=None, indexes=None, nodes=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("path", help="a staged CSV, or a directory of them")
    a = ap.parse_args(argv)
    p = Path(a.path)
    files = sorted(p.glob("*.csv")) if p.is_dir() else [p]
    indexes = indexes or vocab.load_indexes()
    schemas = nodes if nodes is not None else None
    lines = ["VOCAB SUGGEST | SUGGESTIONS ONLY: never applied; the stager picks, a new concept is the maintainer's "
             "call (inputs/vocab/README.md)"]
    calls, cost = 0, 0.0
    for f in files:
        header, rows = _read(f)
        scheme = next((sc for sc in KIND if sc in header), None)
        if scheme is None:
            lines.append(f"skip {f.name}: no vocabulary column")
            continue
        kind = KIND[scheme]
        findings = vocab.check_rows(kind, rows, indexes)
        lines.append(vocab.verdict(f"VOCAB {f.name}", findings))
        by_id = {}
        for r in rows:
            by_id.setdefault((r.get(ID_COL[kind]) or "?").strip(), r)
        for fd in findings:
            lines.append("  " + fd.line())
            if fd.kind != "unknown_value":
                continue
            row = by_id.get(fd.row_id, {})
            if kind == "edges":
                if schemas is None:
                    schemas = _schemas(files)
                ctx = edge_context(row, schemas)
            else:
                ctx = document_context(row)
            if decider is None and resolve_code(indexes[scheme], fd.value) is None:
                from wt.decide.client import DecideClient
                decider = DecideClient()
            s = suggest(scheme, fd.value, ctx, decider, indexes=indexes, purpose=f"vocab_suggest:{fd.row_id}")
            calls, cost = calls + s.calls, cost + s.cost_usd
            lines.append("    " + render(s))
    lines.append(f"{calls} model call(s), ${cost:.6f}")
    print("\n".join(lines).encode("ascii", "replace").decode("ascii"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
