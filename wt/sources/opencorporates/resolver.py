"""OpenCorporates match-adjudication gate (pure, network-free, unit-tested).

Given a target org name (and, when known, a jurisdiction prior) plus OC
candidates already fetched by the client, decide
match / no_match / ambiguous. Encodes the parent/subsidiary trap and the
evidence standard exactly as the EDGAR gate does, plus two OC-specific
policies that the registry tier forces:

  - **Jurisdiction prior.** When the org's jurisdiction is known (from its
    GLEIF/EDGAR record), a candidate in a different jurisdiction is rejected.
    Registries are exact-name searchable and dense with cross-jurisdiction
    homographs; jurisdiction is the cheapest disconfirming signal.
  - **Name-collision hold-out.** Registries carry many near-duplicates
    ("… LLC" vs "… Holdings LLC"); more than one survivor is **ambiguous**,
    never an auto-pick. A company number is never invented from a
    name-substring (cf. the never-manufacture-a-CIK rule on the EDGAR side).

Token-parse core and reject-rule mechanism delegate to wt.sources._base.names;
the constant sets, the jurisdiction gate, and the confidence policy are OC
policy and stay here.

NOTE (scaffold, 2026-06-30): this gate is live and tested, but it adjudicates
candidates the *client* has not yet been wired to fetch (oc_client is guarded
until the hydration kickoff is signed). The constant sets and confidence
thresholds below are first-pass defaults to be re-pinned at that kickoff
against a real candidate sample — see docs/sources/OpenCorporates_README.md.
"""
from dataclasses import dataclass, field
from typing import List

from wt.sources._base.names import parse as _base_parse, reject_rules

# Legal forms across jurisdictions. A single-letter-segmented form ("L.P." ->
# "lp") survives dot removal in tokenize(). International forms are included
# because OC spans 140+ jurisdictions; re-pin the live set at the kickoff.
FORM_TOKENS = {"lp", "llc", "ltd", "inc", "ldc", "bv", "sarl", "sa", "kk",
               "plc", "gmbh", "ag", "oy", "ab", "as", "nv", "pty", "srl",
               "spa", "sas", "oao", "ooo"}
# Tokens that mark a *related vehicle* (GP / adviser / sub-vehicle), not the
# entity itself — the asymmetric role gate, identical intent to EDGAR.
ROLE_TOKENS = {"gp", "associates", "management", "advisors", "adviser",
               "manager", "issuer", "employees", "agency", "holdings",
               "holdco", "aiv", "spv"}
# Generic, jurisdiction-agnostic noise. Deliberately does NOT drop a shared
# cohort token (a resolver over one family of funds may; the registry
# connector is general). A per-run cohort distinguisher
# is a parse(drop_tokens=...) knob to set at the kickoff, the gleif pattern.
GENERIC = {"the", "of", "a", "and", "company", "co"}


def parse(name):
    return _base_parse(name, form_tokens=FORM_TOKENS, generic=GENERIC,
                       role_tokens=ROLE_TOKENS)


def _norm_juris(j):
    """Loose jurisdiction-code compare: case-fold and unify '-'/'_' so a prior
    of 'US-DE' (canon's stored subdivision form) compares equal to OC's
    'us_de'. Exact OC-code normalization is a kickoff item once the live
    jurisdiction vocabulary is sampled."""
    return (j or "").strip().lower().replace("-", "_")


@dataclass
class Candidate:
    company_number: str
    name: str
    jurisdiction: str = ""        # OC code, e.g. "us_de", "gb"
    status: str = ""              # "Active" | "Dissolved" | ...


@dataclass
class Resolution:
    status: str = "no_match"          # matched | no_match | ambiguous
    company_number: str = ""
    jurisdiction: str = ""
    matched_name: str = ""
    basis: str = ""
    confidence: float = 0.0
    reject_reasons: List[str] = field(default_factory=list)
    candidate_numbers: List[str] = field(default_factory=list)


def adjudicate(target_name, candidates, *, target_jurisdiction=""):
    """Pure gate over already-fetched OC candidates.

    target_jurisdiction: the org's known jurisdiction prior (from GLEIF/EDGAR),
    or "" when unknown. When given, it is a hard disconfirming gate; when
    absent, name+form alone carry a lower matched confidence.
    """
    t = parse(target_name)
    survivors, rejected = [], []
    for c in candidates:
        p = parse(c.name)
        rr = reject_rules(t, p, role="asymmetric", detailed=True)
        # OC-specific: jurisdiction prior is a disconfirming gate (local policy).
        if target_jurisdiction and c.jurisdiction and \
                _norm_juris(target_jurisdiction) != _norm_juris(c.jurisdiction):
            rr.append(f"jurisdiction_mismatch:{c.jurisdiction}")
        (survivors if not rr else rejected).append((c, rr))

    if len(survivors) == 1:
        c = survivors[0][0]
        corroborated = bool(target_jurisdiction and c.jurisdiction)
        basis = ("oc: exact core + legal-form + jurisdiction prior"
                 if corroborated else "oc: exact core + legal-form (no jurisdiction prior)")
        if c.status and c.status.lower() != "active":
            basis += f"; status={c.status}"
        return Resolution("matched", c.company_number, c.jurisdiction, c.name,
                          basis, 0.95 if corroborated else 0.85, [],
                          [c.company_number])
    if len(survivors) > 1:
        return Resolution("ambiguous", "", "", "", "multiple equally-plausible",
                          0.5, [f"{len(survivors)} candidates survived the gate"],
                          [c.company_number for c, _ in survivors])
    reasons = sorted({r for _, rs in rejected for r in rs})
    return Resolution("no_match", "", "", "", "", 0.0, reasons,
                      [c.company_number for c, _ in rejected])
