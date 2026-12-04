"""wt.security.stops_budget - the stops-budget lint over a signed kickoff.

the loop-to-completion rule as amended (Velocity Rebalance D1): ONE approval - a signed kickoff or one
in-session "go" - pre-authorises apply AND the scoped commit for EVERY batch under an unchanged
contract. A batch re-stops ONLY for a new unsettled adjudication, an expected-delta MISMATCH or a
hazard, or a contract change.

The hydration-kickoff skill states that rule in prose. This module is the CODE-TRUE gate for the
half of it that leaves an artifact: an AUTHORIZED kickoff whose batch plan still tells its operator
to stop and ask. It reads the kickoff only; the skill line covers a session that pauses in chat.

Deliberately narrow, because a false positive here would train the operator to ignore it:
  - it reads ONLY the batch-plan section, where the stops budget applies;
  - it fires ONLY when the sign-off records an actual approval (an unsigned draft may say anything);
  - it exempts every stop the budget DOES require, so the re-stop clause never trips it.

Pure: every function takes text and returns data. No file I/O, no repo reads. ASCII-only.
"""
import re

# The batch-plan section: "## 6. Batch plan" through the next "## " heading. Numbering has moved
# across template revisions, so match the title rather than the number.
_BATCH_SECTION = re.compile(r"^##\s*\d*\.?\s*Batch plan\b.*?(?=^##\s|\Z)",
                            re.MULTILINE | re.DOTALL | re.IGNORECASE)

# A sign-off that records a real approval. "Signed: ____" (the blank template) is not one.
_SIGNOFF_SECTION = re.compile(r"^##\s*Sign-?off\b.*?(?=^##\s|\Z)",
                              re.MULTILINE | re.DOTALL | re.IGNORECASE)
_APPROVED = re.compile(r"(?:^-\s*Signed:\s*(?!_)\S)|(?:\[x\])|(?:\bapproved\b)",
                       re.MULTILINE | re.IGNORECASE)

# Stop-and-ask phrasings the stops budget never required.
_STOP = re.compile(
    r"\b(?:"
    r"stops?\s+and\s+waits?\s+for\s+approval"
    r"|wait(?:s|ing)?\s+for\s+approval"
    r"|await(?:s|ing)?\s+approval"
    r"|pause\s+for\s+approval"
    r"|ask(?:s|ing)?\s+(?:\w+\s+){0,2}?before\s+(?:apply|applying|each|the\s+next)"
    r"|confirm\s+before\s+(?:apply|applying|each|the\s+next)"
    r")\b", re.IGNORECASE)

# The stops the budget DOES require. A sentence carrying one of these is the rule being stated,
# not a breach of it, so it is exempt.
_REQUIRED = re.compile(
    r"\b(?:re-?stops?|mismatch|hazard|contract\s+change|new\s+(?:unsettled\s+)?adjudication"
    r"|only\s+for|gate\s+is\s+red)\b", re.IGNORECASE)


def batch_plan(text):
    """The batch-plan section of a kickoff, or '' when it has none."""
    m = _BATCH_SECTION.search(text or "")
    return m.group(0) if m else ""


def authorized(text):
    """True when the kickoff's sign-off records an actual approval (signature or in-session go)."""
    m = _SIGNOFF_SECTION.search(text or "")
    return bool(m and _APPROVED.search(m.group(0)))


def _sentences(block):
    return [s.strip() for s in re.split(r"(?<=[.;:])\s+|\n", block) if s.strip()]


def unrequired_stops(text):
    """The batch-plan sentences telling the operator to stop and ask, EXCLUDING every stop the
    stops budget requires. Returns the offending sentences, in order."""
    return [s for s in _sentences(batch_plan(text))
            if _STOP.search(s) and not _REQUIRED.search(s)]


def check(text):
    """Problem strings for an AUTHORIZED kickoff whose batch plan still says stop and ask.

    Silent on an unsigned draft: nothing is authorized yet, so no stop is unrequired."""
    if not authorized(text):
        return []
    return ["batch plan tells the operator to stop and ask although the run is already "
            "authorized (one approval covers every batch; re-stop only for a new "
            "adjudication, a MISMATCH or hazard, or a contract change): %r" % s
            for s in unrequired_stops(text)]
