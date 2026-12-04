"""The synthesis sidecar - the in-session prose layer the deterministic renderer
weaves into the canon-derived structure.

the v3 dossier carries
hand-authored synthesis prose - the executive-summary narrative, the central-tension
black box, the "key confirmed findings" BLUF, per-section lead-ins / so-whats, and
the corporate-conduct write-ups. That prose is NOT derivable from canon and
the projector must not invent it (fidelity #2). So it is supplied here as a committed
*sidecar*: a structured transcription of the v3 prose, keyed to the projector's
sections, that the renderer slots into the deterministic skeleton. The renderer still
generates everything structural / numeric from canon (sections, counts, the donations
table, per-line dates, sort order, chips, inline source hyperlinks); the sidecar only
supplies the prose and the per-bullet hyperlink anchoring.

A sidecar is optional and looked up by anchor (synthesis/<ANCHOR>.json). When absent,
the renderer falls back to its canon-only output - the sidecar adds prose, it never
gates the build.

Each hyperlinkable bullet is {text, anchor, source_id|url}: `anchor` is the minimal
identifying span inside `text` that becomes the inline link (the RDP style - never the
whole sentence, never a trailing [label]); `source_id` resolves to documents_v2.url at
render time (or an explicit `url` is used verbatim). A bullet with neither stays
link-free. The executive-summary narrative and the black box are deliberately link-free
(plain prose strings), per the job's clean-cover rule.

Authoring guidance / guard-rails:
  * TRUST BOUNDARY: sidecar prose is accepted in-session input - the fidelity gate
    does NOT trace its factual claims (see wt/dossier/fidelity.py module docstring).
    The only automated defenses are (a) the per-subject byte-golden, which pins the
    rendered prose so a silent edit fails the suite, and (b) the gate's check #4
    sidecar-source-hygiene fold, which fails the build if any block DECLARES a
    `source_id`/`url` that does not resolve. Author honestly; do not assert a fact
    the canon does not support.
  * Use `source_id` when the source is a doc in the subject's subgraph (anchor / spine / overlay);
    use an explicit `url` when the source is NOT in the subject's subgraph (e.g. a
    SAM.gov contract record cited only by non-anchor edges) - source_id would resolve
    live but not in a pre-hydrate fixture, tripping the hygiene fold.
  * Do NOT put the literal substring "(src:" in a bullet's prose: the cluster/overlay
    fidelity fold treats any '- ' line containing "(src:" as a sourced overlay line
    and will (fail-closed) hard-red the build with a no_invented_facts error.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

_SIDECAR_DIR = Path(__file__).resolve().parent / "synthesis"


@dataclass(frozen=True)
class Synthesis:
    """A subject's synthesis sidecar (all fields optional / defaulted)."""
    anchor: str
    descriptor: str = ""                 # frontmatter descriptor override
    methodology: str = ""                # cover lead-in override (must start "This document synthesizes")
    exec_bluf: str = ""                  # executive-summary opening (chip-prefixed narrative), link-free
    exec_narrative: str = ""             # executive-summary body paragraph, link-free
    black_box: str = ""                  # the > central-tension callout, link-free
    key_findings: list = field(default_factory=list)   # [{text, anchor?, source_id?/url?}]
    sections: dict = field(default_factory=dict)        # claim_type -> {lead_in?, bullets?, so_what?, suppress_lines?}
    donation_notes: dict = field(default_factory=dict)  # target node id -> Note column text

    def section(self, claim_type: str) -> dict:
        return self.sections.get(claim_type, {})


def load(anchor: str) -> Synthesis | None:
    """Load the sidecar for `anchor` (synthesis/<ANCHOR>.json) or None if absent."""
    path = _SIDECAR_DIR / f"{anchor}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return Synthesis(
        anchor=anchor,
        descriptor=d.get("descriptor", ""),
        methodology=d.get("methodology", ""),
        exec_bluf=d.get("exec_bluf", ""),
        exec_narrative=d.get("exec_narrative", ""),
        black_box=d.get("black_box", ""),
        key_findings=d.get("key_findings", []),
        sections=d.get("sections", {}),
        donation_notes=d.get("donation_notes", {}),
    )
