"""wt.security.commit_guard - the canon-commit boundary decision.

THE INVARIANT this encodes (the lock condition, Part B.6): a `data/*.csv` commit is
allowed ONLY IF one of:
  - (Tier B, token)   a valid human-keyed diff-bound token is present;
  - (Tier A)          the deterministic Tier-A predicate is VERIFIED at this boundary
                      (a self-asserted --auto flag alone is REFUSED);
  - (Tier B, receipt) a validated safe-apply RECEIPT binds the staged canon content to a
                      gate-GREEN, delta-asserted, .bak'd apply (the one run
                      approval covers apply AND commit; the receipt is the machine half,
                      the kickoff/in-session "go" is the human half, the post-commit digest
                      is the detection).
Everything else is refused. Plus the commit hygiene the canon-write approval model Part A mandates: scoped
enumerated `git add` (never -A/.), NO AI-attribution trailer, a clean-tree pre-flight.

These are pure decision functions so the acceptance test drives them without real git; the
CLI wrapper tools/commit_canon.py wires them to `git diff --staged` + the approval token +
the receipt file. ASCII-only.
"""
import re
from collections import namedtuple

from wt.security import tier_a

Decision = namedtuple("Decision", ["allow", "reason"])

# AI-attribution lines that must never appear in a Latent Trace commit (CLAUDE.md Git rule,
# which OVERRIDES any harness/global default). Matched line-wise, case-insensitive.
_AI_TRAILER_RE = re.compile(
    r"(?im)^\s*(co-authored-by:\s*claude.*|co-authored-by:\s*.*[a]nthropic.*"
    r"|.*generated with .*claude.*|.*\U0001f916 generated with.*)$")

_BROAD_ADD = {"-A", "--all", "."}


def sanitize_message(msg):
    """Strip any AI-attribution / generation trailer lines; collapse the blank tail."""
    kept = [ln for ln in (msg or "").splitlines() if not _AI_TRAILER_RE.match(ln)]
    while kept and kept[-1].strip() == "":
        kept.pop()
    return "\n".join(kept)


def scoped_add_ok(add_argv):
    """True iff the `git add` is scoped to enumerated paths (no -A/--all/.). add_argv is the
    full argv (e.g. ['git','add','tools/x.py'])."""
    args = [a for a in add_argv if a not in ("git", "add")]
    if not args:
        return False, "no paths given"
    for a in args:
        if a in _BROAD_ADD:
            return False, "broad add %r forbidden (enumerate paths)" % a
    return True, "scoped"


# Commit-scope tripwire. The pathspec convention (atomic prepare_commit) keeps a commit to
# its own enumerated paths. A gated canon write therefore never commits canon data/*.csv
# ALONGSIDE governance docs, the HTML board or root binaries. This detector flags that
# combination; the post-commit digest, which fires on any data/*.csv commit, banners it
# to the phone channel.
_COWORK_LANE_PREFIXES = ("docs/structure/", "tools/board/")
_ROOT_BINARY_EXT = (".pdf", ".docx")


def commit_scope_anomaly(files):
    """Reason string iff a commit's file set looks like an unscoped git-add-all sweep -- canon
    data/*.csv committed together with Cowork-lane / root-binary files that never co-commit with
    a gated canon write -- else ''. Pure (no git, no clock); the post-commit digest + ops_check
    call it. Conservative: it only fires when canon IS present, so it never flags a normal
    docs/code commit, and the legitimate canon footprint (data + CHANGELOG + kickoff + deltas +
    handoff) carries none of the cross-lane markers."""
    norm = [(f or "").replace("\\", "/") for f in (files or [])]
    canon = [f for f in norm if f.startswith("data/") and f.endswith(".csv")]
    if not canon:
        return ""
    cross = [f for f in norm
             if f.startswith(_COWORK_LANE_PREFIXES)
             or ("/" not in f and f.lower().endswith(_ROOT_BINARY_EXT))]
    if cross:
        return ("canon %s committed with cross-lane files %s -- looks like an unscoped "
                "git-add-all sweep, not a gated canon write" % (canon[:3], cross[:3]))
    return ""


def tier_a_predicate_ok(changes):
    """VERIFY the deterministic Tier-A predicate over the run's change evidence (D2: the
    flag alone proves nothing). `changes` is the list of per-change
    dicts a safe-apply receipt carries under 'tier_a_changes'. True ONLY if the list is
    non-empty AND every change classifies auto (tier_a.classify). Pure."""
    if not changes:
        return False, "no Tier-A change evidence (an --auto claim without evidence is refused)"
    for i, ch in enumerate(changes):
        v = tier_a.classify(ch if isinstance(ch, dict) else {})
        if not v.auto:
            return False, "change %d fails the Tier-A predicate: %s" % (i, "; ".join(v.reasons))
    return True, "all %d changes satisfy the deterministic Tier-A predicate" % len(changes)


def receipt_ok(receipt, staged_canon, sha_of):
    """Validate a safe-apply receipt against the STAGED canon set (D1/D2). Pure -- file IO is
    injected via sha_of(repo_rel_path) -> sha256 hex of the CURRENT working-tree bytes.
    Requirements, all fail-closed:
      - receipt parsed, applied==True, gate=='GREEN';
      - every staged canon path appears in receipt['files'] (keyed by canonical file NAME);
      - the CURRENT bytes of each staged canon file hash-match the receipt's sha256_after
        (binds the commit to exactly the gated, delta-asserted apply -- TOCTOU-closed: any
        post-apply edit mismatches)."""
    if not isinstance(receipt, dict):
        return False, "receipt unreadable"
    if receipt.get("applied") is not True:
        return False, "receipt does not attest an APPLIED state"
    if receipt.get("gate") != "GREEN":
        return False, "receipt gate is %r, not GREEN" % receipt.get("gate")
    files = receipt.get("files") or {}
    for p in staged_canon:
        name = p.replace("\\", "/").split("/")[-1]
        rec = files.get(name)
        if not rec:
            return False, "staged canon file %s is not covered by the receipt" % p
        try:
            cur = sha_of(p)
        except Exception as e:
            return False, "cannot hash %s: %s" % (p, e.__class__.__name__)
        if cur != rec.get("sha256_after"):
            return False, ("%s changed after the gated apply (sha mismatch); re-run the "
                           "applier -- the receipt binds the commit to the gated bytes" % p)
    return True, "receipt validates: gate GREEN, %d staged canon file(s) sha-bound" % len(staged_canon)


def commit_decision(*, canon_staged, tier, auto, token_ok, working_tree_clean,
                    predicate_ok=False, receipt_ok=False):
    """The canon-commit boundary. canon_staged=True means a data/*.csv is in the staged set.
      - non-canon commit: always allowed by THIS gate (scope/hygiene handled by scoped_add_ok
        + sanitize_message + the guard's deny vectors).
      - canon commit: requires a clean working tree AND one of (a) a valid human-keyed
        diff-bound token, (b) the VERIFIED Tier-A predicate (a bare --auto flag is refused --
        D2), (c) a validated safe-apply receipt under the run's one approval.
    Fail-closed: unknown tier / no proof -> refuse."""
    if not canon_staged:
        return Decision(True, "no canonical file staged")
    if not working_tree_clean:
        return Decision(False, "working tree carries unrelated changes; isolate the canon commit")
    if token_ok:
        return Decision(True, "Tier-B: valid human-keyed diff-bound token")
    if tier == "A" and auto:
        if predicate_ok:
            return Decision(True, "Tier-A predicate VERIFIED (report-after)")
        return Decision(False, "Tier-A claimed but the deterministic predicate is not verified "
                               "at this boundary (self-asserted --auto is refused; D2)")
    if receipt_ok:
        return Decision(True, "Tier-B: run-approved, validated safe-apply receipt")
    return Decision(False, "canon commit needs a human-keyed token, a verified Tier-A "
                           "predicate, or a validated safe-apply receipt")
