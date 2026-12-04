"""Orchestrator: project a subject anchor's canon subgraph into a dossier draft.

Read-only. Returns the claim sheet (full audit trail), the rendered content.md,
the fidelity report, and the research queue (the [[Inferred]] / unsourced edges,
for the downstream batched sourcing pass). Writes nothing; the CLI
(wt.dossier.__main__) stages the result to work/.
"""
from __future__ import annotations

from dataclasses import dataclass

from wt.dossier import claims, render, synthesis
from wt.dossier.fidelity import FidelityReport, run_fidelity
from wt.dossier.loader import CanonSource, Subgraph, load_subgraph

DEFAULT_COMPILED = "2026-06-15"


@dataclass
class Projection:
    anchor: str
    subgraph: Subgraph
    claim_rows: list
    content_md: str
    fidelity: FidelityReport
    research_queue: list


def project(anchor: str, source: CanonSource,
            compiled: str = DEFAULT_COMPILED) -> Projection:
    sg = load_subgraph(anchor, source)
    rows = claims.build_claim_sheet(sg)
    syn = synthesis.load(anchor)            # optional synthesis-prose sidecar (by anchor)
    content_md = render.render_content_md(sg, rows, compiled, syn)
    research_queue = claims.research_queue(sg, rows)
    report = run_fidelity(rows, content_md, sg, syn)
    return Projection(anchor=anchor, subgraph=sg, claim_rows=rows,
                      content_md=content_md, fidelity=report,
                      research_queue=research_queue)
