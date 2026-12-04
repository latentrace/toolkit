"""Source-coverage checker framework.

A `SourceChecker` per source validates presence/absence of a subject in that
source (live, dated, with a known-answer probe), never mints canon, and stages
evidence under work/. A per-subject relevance map + a sweep runner emit the
source-coverage matrix the dossier renders as its Source Coverage section.
"""
from wt.checkers.base import (CheckResult, ProbeResult, SourceChecker,
                              evidence_dir, rel, systems, today)

__all__ = ["CheckResult", "ProbeResult", "SourceChecker",
           "evidence_dir", "rel", "systems", "today"]
