"""The source-coverage checker framework.

A `SourceChecker` per source validates **presence or absence only** of a subject
in that source -- it owns its match key + common-name / ER guard, and it NEVER
adjudicates identity beyond its key and NEVER mints canon. Each checker wraps the
existing 2026-06-15 sweep logic (the frozen source clients under wt/sources/) -- it does not re-implement the
fetch or the match.

The contract is pinned by the checker framework:

    check(target_anchors) -> CheckResult{present, as_of, match/review/no_match,
                                         evidence_path, systems_searched}

`as_of` is stamped live at run time ("point-in-time becomes live"): an edge wired
once at time T is a stale snapshot; a checker re-queries and dates the answer.

Two judgment surfaces stay GATED and out of a checker: adjudication (is this really
the subject -- the common-name trap, which a checker only screens, never resolves)
and any canonical mint a *present* result wants (the graph-mutation gate). A
checker stages evidence under work/ and stops.

ASCII-only stdout (Windows cp1252 terminal lane); all file I/O explicit UTF-8.
"""
from __future__ import annotations

import csv
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List

from wt import paths


# --------------------------------------------------------------------------- #
# Results.
# --------------------------------------------------------------------------- #
@dataclass
class CheckResult:
    """The pinned the checker framework shape. `present` is the verdict; the three count fields
    give the dossier its granularity; `systems_searched` is the absence-claim
    spine (dossier fidelity #7 -- no "has none" without it)."""
    present: bool
    as_of: date
    match: int = 0
    review: int = 0
    no_match: int = 0
    evidence_path: str = ""
    systems_searched: List[str] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        return "PRESENT" if self.present else "ABSENT"


@dataclass
class ProbeResult:
    """The known-answer live gate result. `ok=False` is a STOP: a zero is a
    hypothesis until the instrument is shown to work (verify-any-zero).

    `scripts` names the scripts the known answer was searched in. A probe that found a Latin name shows the instrument reads Latin,
    and nothing about a Cyrillic search: the sweep voids a zero for a name in a
    script the source holds and the probe did not cover."""
    ok: bool
    detail: str = ""
    scripts: frozenset = frozenset({"latin"})


# --------------------------------------------------------------------------- #
# The ABC.
# --------------------------------------------------------------------------- #
class SourceChecker(ABC):
    """One source. Subclasses set `key` (short id) + `source` (human label) and
    implement `probe()` (the known-answer gate) and `check(anchors)` (the live
    presence/absence verdict). Each subclass owns its own constructor + injectable
    client/fetcher default so tests run with no network."""

    key: str = ""
    source: str = ""
    # The scripts the source's own records are written in. A US federal
    # register holds Latin; a source that also prints names in Cyrillic says so, and its
    # zero for a Cyrillic name then needs a Cyrillic known answer.
    holds_scripts: frozenset = frozenset({"latin"})

    @abstractmethod
    def probe(self) -> ProbeResult:
        """Run the known-answer probe live. A failure means the instrument is
        broken -- the caller STOPs and renders no verdict."""

    @abstractmethod
    def check(self, anchors) -> CheckResult:
        """Live query + classify + verdict for the subject `anchors`."""

    @abstractmethod
    def recorded_result(self) -> CheckResult:
        """Reproduce the verdict from the staged 2026-06-15 evidence (the
        document-of-record), with NO network. A fresh run uses probe()+check() to
        re-query live and stamp today; this reads the recorded capture so the
        matrix rebuilds without re-hitting the source (the projection is
        rebuilt from a run, never a second source of truth). `as_of` carries the
        recorded run date, not today."""

    def finding(self, result: CheckResult) -> str:
        """A short human string for the matrix (e.g. '$3.66M / 27 receipts',
        'pipeline-proven zero'). Default is generic; subclasses override with the
        source-specific phrasing the dossier renders."""
        if result.present:
            return "PRESENT (match=%d review=%d)" % (result.match, result.review)
        return "proven zero (no_match=%d)" % result.no_match


# --------------------------------------------------------------------------- #
# Shared evidence-path plumbing (every checker stages under one tree, namespaced
# by key so two checkers' generic FINDINGS.md / runlog.txt never collide).
# --------------------------------------------------------------------------- #
def evidence_dir(key: str) -> Path:
    d = paths.WORK / "checkers" / "evidence" / key
    d.mkdir(parents=True, exist_ok=True)
    return d


def rel(path) -> str:
    """Repo-relative posix path for a stable, readable evidence_path column."""
    try:
        return Path(path).resolve().relative_to(paths.ROOT).as_posix()
    except ValueError:
        return Path(path).as_posix()


def today() -> date:
    return date.today()


def systems(*parts: str) -> List[str]:
    return [p for p in parts if p]


def read_csv_rows(path) -> List[dict]:
    """Read a staged evidence CSV (explicit UTF-8 + newline="")."""
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def tally(rows, col: str = "match_confidence",
          buckets=("match", "review", "no_match")) -> dict:
    """Roll a classified evidence CSV up into the match/review/no_match counts.
    Values outside `buckets` (or a missing column) are ignored -- a checker whose
    evidence omits no_match rows simply reports no_match=0."""
    t = {b: 0 for b in buckets}
    for r in rows:
        v = r.get(col)
        if v in t:
            t[v] += 1
    return t


__all__ = ["CheckResult", "ProbeResult", "SourceChecker",
           "evidence_dir", "rel", "today", "systems", "read_csv_rows", "tally"]
