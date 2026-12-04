#!/usr/bin/env python3
"""FtM schema lookup -- answer "for THIS schema/property/verb, (a) is it in the
INSTALLED followthemoney model, and (b) is the Latent Trace projector already wired
for it, or would it need a model_spec extension?"

Why this exists: the recurring failure mode is declaring a "missing schema /
modeling gap" from canon's 5 storage labels without checking that FtM models the
thing natively (`Airplane` is native, with the N-number on `registrationNumber` type
`identifier`). This is the one-command check the lt-ftm-schema skill points
at. It does NOT duplicate the existing tools, it composes them:
  - installed-model facts come from the committed `docs/ftm_model_reference.md`
    (a dump of the INSTALLED model, offline) -- or the live model if importable;
  - projector-wiring facts come from `wt.ftm_export.model_spec` (pure data, no FtM
    import needed), so the wiring half ALWAYS works offline.

Ground-truth order matches the skill: installed model (reference / live), never the
web explorer or memory. The web explorer tracks LATEST and can drift from the
installed 4.9.2 (the `Event:category` lesson).

Run (from repo root):
    py -3.13 tools/ftm/schema_lookup.py <Schema>[:<prop>] [<CANON_VERB>]
    py -3.13 tools/ftm/schema_lookup.py Airplane:registrationNumber
    py -3.13 tools/ftm/schema_lookup.py Ownership OWNS

Exit: 0 always (a lookup, not a gate). stdout is ASCII-only (Windows cp1252).
"""
from __future__ import annotations

import os
import re
import sys

# Run as a script from repo root -> sys.path[0] is tools/ftm, not the root, so
# `import wt` would miss. Put the repo root (two levels up) first.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

REF_PATH = os.path.join("docs", "ftm_model_reference.md")


# --- installed-model facts: live import preferred, committed reference fallback ---
def _live_model():
    """The installed followthemoney model, or None (env not up)."""
    try:
        from followthemoney import model
        import importlib.metadata as md
        try:
            ver = md.version("followthemoney")
        except Exception:
            ver = "?"
        return model, ver
    except Exception:
        return None, None


def _ref_section(schema: str):
    """Parse one `## <Schema>` section out of docs/ftm_model_reference.md.
    Returns (extends:list, edge:(src,tgt)|None, props:{name:type}, found:bool).
    The reference layout is produced by tools/ftm/dump_model_reference.py."""
    if not os.path.exists(REF_PATH):
        return [], None, {}, False
    with open(REF_PATH, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.strip() == f"## {schema}":
            start = i
            break
    if start is None:
        return [], None, {}, False
    extends, edge, props = [], None, {}
    for ln in lines[start + 1:]:
        if ln.startswith("## "):            # next schema -> stop
            break
        m = re.match(r"- \*\*Extends:\*\* (.+)", ln)
        if m and m.group(1) != "(root)":
            extends = [x.strip().strip("`") for x in m.group(1).split(",")]
        m = re.match(r"- \*\*Edge:\*\* source=`(.+?)` target=`(.+?)`", ln)
        if m:
            edge = (m.group(1), m.group(2))
        m = re.match(r"\| `(.+?)` \| (.+?) \| ", ln)      # prop table row
        if m:
            props[m.group(1)] = m.group(2).strip()
    return extends, edge, props, True


def installed_facts(schema: str):
    """(source_label, exists, extends, edge, {prop:type}). Live model if up,
    else the committed reference, else unknown."""
    model, ver = _live_model()
    if model is not None:
        s = model.get(schema)
        if s is None:
            return (f"live followthemoney=={ver}", False, [], None, {})
        extends = sorted({getattr(p, "name", str(p)) for p in (getattr(s, "extends", []) or [])})
        edge = ((getattr(s, "edge_source", None), getattr(s, "edge_target", None))
                if getattr(s, "edge", False) else None)
        props = {n: getattr(getattr(p, "type", None), "name", "?")
                 for n, p in (getattr(s, "properties", {}) or {}).items()}
        return (f"live followthemoney=={ver}", True, extends, edge, props)
    extends, edge, props, found = _ref_section(schema)
    src = (f"{REF_PATH} (offline)" if os.path.exists(REF_PATH)
           else "NO live model and NO reference file")
    return (src, found, extends, edge, props)


# --- projector-wiring facts: model_spec is pure data (always offline-safe) -------
def wiring_facts(schema: str, prop, verb):
    from wt.ftm_export import model_spec as ms
    out = {}
    out["schema_in_gate"] = schema in ms.GATE_SCHEMATA
    out["edge_endpoints"] = ms.GATE_EDGE_ENDPOINTS.get(schema)
    if prop:
        out["prop_in_gate"] = (schema, prop) in ms.GATE_PROPS
        out["prop_in_idgate"] = (schema, prop) in ms.GATE_IDENTIFIER_PROPS
        out["node_accepts"] = ms.node_accepts(schema, prop)
    if verb:
        v = verb.upper()
        buckets = []
        for nm in ("OWNERSHIP_VERBS", "FORMER_OWNERSHIP_VERBS", "LEAF_OWNERSHIP_VERBS",
                   "PAYMENT_FORWARD_VERBS", "PAYMENT_INVERT_VERBS", "OFFICE_VERBS",
                   "FORMER_OFFICE_VERBS", "DEAL_INVOLVE_VERBS", "REPRESENTATION_INVERT_VERBS",
                   "UNKNOWNLINK_VERBS"):
            if v in getattr(ms, nm, frozenset()):
                buckets.append(nm)
        out["verb_buckets"] = buckets
        out["verb_ambiguous"] = ms.AMBIGUOUS_VERBS.get(v)
    return out


def main(argv) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        sys.stdout.write(__doc__.split("Run (")[0])
        sys.stdout.write("Usage: py -3.13 tools/ftm/schema_lookup.py <Schema>[:<prop>] [<CANON_VERB>]\n")
        return 0
    token = argv[0]
    verb = argv[1] if len(argv) > 1 else None
    schema, _, prop = token.partition(":")
    prop = prop or None

    src, exists, extends, edge, props = installed_facts(schema)
    w = sys.stdout.write
    w("=" * 64 + "\n")
    w(f"FtM LOOKUP: {schema}" + (f":{prop}" if prop else "")
      + (f"  (verb={verb})" if verb else "") + "\n")
    w("=" * 64 + "\n\n")

    w(f"[INSTALLED MODEL]  source: {src}\n")
    if not exists:
        w(f"  schema '{schema}' NOT found in the installed model.\n")
        w("  (If you expected it, check spelling/case, or the reference is stale --\n")
        w("   regenerate: tools/ftm/dump_model_reference.py after an FtM upgrade.)\n\n")
    else:
        w(f"  schema EXISTS. extends: {', '.join(extends) if extends else '(root)'}\n")
        if edge:
            w(f"  EDGE: source=`{edge[0]}` target=`{edge[1]}`\n")
        if prop:
            t = props.get(prop)
            if t is None:
                w(f"  property '{prop}': NOT on this schema in the installed model.\n")
            else:
                w(f"  property '{prop}': type = {t}"
                  + ("   <-- IDENTIFIER (a matchable KEY; match on this, never the name)\n"
                     if t == "identifier" else "\n"))
        else:
            ids = sorted(n for n, t in props.items() if t == "identifier")
            w(f"  identifier-type props (matchable KEYs): {', '.join(ids) if ids else '(none)'}\n")
            w(f"  total properties: {len(props)} (see {REF_PATH} for the full list)\n")
    w("\n")

    wf = wiring_facts(schema, prop, verb)
    w("[PROJECTOR WIRING]  source: wt/ftm_export/model_spec.py (gated term lists)\n")
    w(f"  schema in GATE_SCHEMATA (projector knows it): {wf['schema_in_gate']}\n")
    if wf.get("edge_endpoints"):
        w(f"  gated edge endpoints: {wf['edge_endpoints']}\n")
    if prop:
        w(f"  (schema,prop) in GATE_PROPS: {wf['prop_in_gate']}"
          f"  | in GATE_IDENTIFIER_PROPS: {wf['prop_in_idgate']}"
          f"  | node_accepts: {wf['node_accepts']}\n")
    if verb:
        w(f"  verb '{verb}' -> buckets: {wf['verb_buckets'] or '(none -- unmapped)'}"
          + (f"  | ambiguity: {wf['verb_ambiguous']}" if wf.get("verb_ambiguous") else "") + "\n")
    w("\n")

    # --- verdict ---
    w("[VERDICT]\n")
    if not exists:
        w("  Installed model lacks this schema -- do NOT emit it. If the web explorer\n")
        w("  shows it, it is a newer-than-4.9.2 term: record drift, never emit.\n")
    elif wf["schema_in_gate"] and (not prop or wf.get("prop_in_gate")):
        w("  In the installed model AND already wired in the projector -- use it.\n")
    else:
        w("  In the installed model but NOT yet wired in the projector. To use it:\n")
        w("  add to model_spec GATE_SCHEMATA")
        if prop:
            w(" + GATE_PROPS"
              + (" + GATE_IDENTIFIER_PROPS" if (exists and props.get(prop) == "identifier") else "")
              + " + node_accepts")
        w(",\n  then run wt/ftm_export/live_gate.py to validate against the installed model.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
