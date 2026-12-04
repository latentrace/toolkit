"""wt.dossier - read-only BB-5 dossier projector (Phase 1).

Projects the canon subgraph of a subject anchor into a public-education dossier
draft, the way Neo4j / FtM rebuild from canon: one-way, never a second source of
truth. It READS canon (via wt.paths) and writes nothing canonical - callers
stage the draft + claim sheet to work/.

Pipeline (docs/Dossier_Projection_Design_2026-06-14.md):
  exact-id subgraph pull  (loader)
    -> 12-column claim sheet + tier-derived chips  (claims)
    -> deterministic templated content.md in the dossier skill's line-syntax  (render)
    -> 8-check fidelity gate  (fidelity)
  orchestrated by projector.project().

v1 render is DETERMINISTIC templated prose (no model in the phrasing loop), so
the whole pipeline is byte-golden-testable. The LLM phrasing layer is Phase 2,
behind the same gate.
"""
from __future__ import annotations

from wt.dossier.projector import Projection, project

__all__ = ["Projection", "project"]
