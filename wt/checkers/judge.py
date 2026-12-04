"""The adversarial-pass receipt: proof that the editorial judge actually ran on THIS text.

the hard rules. The editorial-judge skill has said since it was written that it is the
STANDARD and the enforcement is a subagent ("dispatch a Task agent carrying this persona"). One report was drafted with the skill loaded and self-applied, no subagent
dispatched in either round, and the maintainer's own reads then found what the pass exists to find: a headline
figure that dropped a qualifier the body carried, a legal conclusion never established, five cited
statutes none of which had been read, and a page of prose that announced its own logic. The skill
was not wrong. It was not run.

A rule that lives only as an instruction is a rule that gets skipped under load, so this module makes
the pass structural. A deliverable carries a receipt keyed to the SHA-256 of its own markdown:

  * missing receipt   -> the pass never ran
  * digest mismatch   -> the pass ran, then the document was edited; the verdicts are about text
                         that no longer exists, which is worse than no receipt because it looks
                         like coverage

The second case is the one that matters. It is why the receipt keys on content and not on a date.

Scope: only a standard-stamped document owes a receipt (`<!-- meta: ... -->` with the architecture
keys). A legacy memo owes nothing, exactly as the deliverable lints treat it.

What this cannot do: it records that a pass ran and over which bytes, never that the reviewer was
honest or thorough. A receipt can be written without dispatching anything. That half stays with the
author, and the map row says so.

Static and read-only: no network, no canon. ASCII-only stdout (cp1252 lane).
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple

RECEIPT_SUFFIX = ".judge.json"
KILL_SUFFIX = ".killed.txt"
LOCK_SUFFIX = ".locks.txt"
SCHEMA = 5   # 2 (2026-09-26): judge_skill_blob, model_id, checkers_version added; 3 (2026-10-03): edits,
             # the summary of <stem>.edits.jsonl; 4 (2026-10-04): findings, the finding ledger's counts, in
             # place of the retired edit log; 5: front_sha256, the front of the judged
             # text, and post_pass, the edits after the pass. An older receipt still satisfies check().


def receipt_path(md_path: Path) -> Path:
    """The receipt sits beside the document it covers, named from its stem."""
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + RECEIPT_SUFFIX)


def kill_path(md_path: Path) -> Path:
    """The kill list sits beside the document too, and unlike the receipt it is not keyed to a
    digest: what a pass killed stays killed in every later version."""
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + KILL_SUFFIX)


def load_killed(md_path: Path) -> List[str]:
    """One killed claim per line; blank lines and `#` comments ignored. A line beginning `re:` is
    a regular expression; anything else matches as a case-insensitive substring."""
    p = kill_path(md_path)
    if not p.exists():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def _kill_pattern(entry: str):
    import re
    if entry.startswith("re:"):
        return re.compile(entry[3:].strip(), re.I)
    return re.compile(re.escape(entry), re.I)


def killed(md_path: Path, text: str, companions=()) -> List[Tuple[str, str]]:
    """Findings when a killed claim reappears, in the document or in a companion note.

    The failure this encodes: a fix lands on the line the judge cited and the same claim survives as a
    twin, or comes back in the next version as a paraphrase, or rides out in the cover email that
    nobody linted. A phrase list cannot catch every paraphrase; it catches the verbatim return,
    the most common form, and it makes the twin grep a check instead of a memory."""
    entries = load_killed(md_path)
    if not entries:
        return []
    name = Path(md_path).name
    out = []
    for doc_name, body in [(name, text)] + [(n, t) for n, t in companions]:
        lines = body.replace("\r\n", "\n").split("\n")
        for entry in entries:
            rx = _kill_pattern(entry)
            for i, ln in enumerate(lines, 1):
                if rx.search(ln):
                    out.append(("judge_killed_claim",
                                f"{doc_name} L{i}: a claim the pass killed is back ({entry!r}); "
                                "kill it here too, or strike it from the kill list with the reason"))
                    break
    return out


def _eol(raw: bytes) -> str:
    """The line terminator a kill file already uses: CRLF if any CRLF is present, else LF. A new
    (empty) file gets LF. Text-mode writes on Windows turn every LF into CRLF, and an
    append would then rewrite an LF kill list whole; the kill file is
    therefore read and written as bytes and keeps whatever terminator it had."""
    return "\r\n" if b"\r\n" in raw else "\n"


def add_kills(md_path: Path, claims, why: str = "", day: Optional[str] = None) -> int:
    """Append killed claims to the list, under a dated comment carrying the reason; the number added.
    The existing bytes are left as they are and only the new block is added, in the file's own
    line terminator."""
    have = set(load_killed(md_path))
    new = []
    for c in claims:
        c = c.strip()
        if c and c not in have and c not in new:
            new.append(c)
    if not new:
        return 0
    p = kill_path(md_path)
    prior = p.read_bytes() if p.exists() else b""
    eol = _eol(prior)
    block = ([f"# {day or date.today().isoformat()}: {why.strip()}"] if why.strip() else []) + new
    sep = b"" if not prior or prior.endswith(b"\n") else eol.encode("ascii")
    p.write_bytes(prior + sep + (eol.join(block) + eol).encode("utf-8"))
    return len(new)


def lift_kill(md_path: Path, claim: str, why: str, day: Optional[str] = None) -> None:
    """Strike a kill that a later record shows was wrong, leaving a dated comment with the reason
    (one claim, killed as unsourced, came back as Primary once the statute was read)."""
    if not (why or "").strip():
        raise ValueError("a lift carries its reason (--why)")
    p = kill_path(md_path)
    raw = p.read_bytes() if p.exists() else b""
    eol = _eol(raw)
    lines = raw.decode("utf-8").splitlines()
    if not any(ln.strip() == claim.strip() for ln in lines):
        raise ValueError("%r is not on the kill list" % claim)
    keep = [ln for ln in lines if ln.strip() != claim.strip()]
    keep.append(f"# lifted {day or date.today().isoformat()}: {claim.strip()} ({why.strip()})")
    p.write_bytes((eol.join(keep) + eol).encode("utf-8"))


# The lock list. The kill list says what may
# not come back; nothing said what may not change. A settled spelling, a transliteration, an amount, a
# date, a wording the maintainer approved: rounds of edits reworded them as copy, and one case's briefings carried
# names whose settled forms lived only in a reply. The maintainer's ChatGPT-lane playbook names the rule
# ("downstream work may not silently modify a locked fact"); this makes it a check. One lock per line:
#     locked form | variant; variant
# The locked form must appear in the document (a lock is struck on purpose, with its reason, never
# dropped by an edit), and no variant may appear in the document or its cover note. Matching is
# case-insensitive with whitespace and quotes folded; a variant inside an occurrence of the locked
# form is not a contradiction ("Hale" inside "Teodor Hale").

def lock_path(md_path: Path) -> Path:
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + LOCK_SUFFIX)


def _fold(s: str) -> str:
    s = (s or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip().casefold()


def load_locks(md_path: Path) -> List[dict]:
    """[{form, variants, line}] from `<stem>.locks.txt`; blank lines and `#` comments ignored."""
    p = lock_path(md_path)
    if not p.exists():
        return []
    out = []
    for n, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        form, _, rest = s.partition("|")
        variants = [v.strip() for v in rest.split(";") if v.strip()]
        out.append({"form": form.strip(), "variants": variants, "line": n})
    return out


def _ws(s: str) -> str:
    """Whitespace collapsed and curly quotes straightened, case kept."""
    s = (s or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip()


def _form_rx(form: str):
    """The locked form, exact but for its first letter (a wording lock may open a sentence)."""
    f = _ws(form)
    if not f:
        return None
    head = "[%s%s]" % (re.escape(f[0].lower()), re.escape(f[0].upper())) if f[0].isalpha() else re.escape(f[0])
    return re.compile(head + re.escape(f[1:]))


def _blank(text: str, rx) -> str:
    return rx.sub(lambda m: " " * len(m.group(0)), text) if rx else text


def locks(md_path: Path, text: str, companions=()) -> List[Tuple[str, str]]:
    """Findings when a locked form is missing from the document, when a listed variant appears in the
    document or a companion note, or when the locked form appears there in another case ("Callum
    Desrosiers" for "Callum DesRosiers"). Empty when there is no lock list."""
    entries = load_locks(md_path)
    if not entries:
        return []
    name = Path(md_path).name
    out = []
    for e in entries:
        rx = _form_rx(e["form"])
        if rx and not rx.search(_ws(text)):
            out.append(("judge_lock_dropped",
                        f"{name}: the locked form {e['form']!r} is gone (lock line {e['line']}); restore it, or "
                        "strike the lock with the record that changes it"))
    for doc_name, body in [(name, text)] + [(n, t) for n, t in companions]:
        lines = body.replace("\r\n", "\n").split("\n")
        for e in entries:
            rx = _form_rx(e["form"])
            flagged = set()
            for v in e["variants"] + [e["form"]]:
                for i, ln in enumerate(lines, 1):
                    rest = _blank(_ws(ln), rx).casefold()
                    if i not in flagged and _fold(v) and _fold(v) in rest:
                        flagged.add(i)
                        why = ("differs in case from the locked form" if v == e["form"]
                               else f"{v!r} contradicts the locked form")
                        out.append(("judge_lock_contradicted",
                                    f"{doc_name} L{i}: {why} {e['form']!r}; write the locked form, or change "
                                    "the lock with the record that changes it"))
                        break
    return out


# Replacement matching, from an earlier job's edit log (2026-10-03), which
# logged every round a second time, per replacement, in `<stem>.edits.jsonl`. Its two checks, which
# replacements the text shows and an edit that undoes an earlier round's, now run on the finding
# ledger below (2026-10-04), so one record holds each round.

CHIP_WORDS = ("primary", "secondary", "inferred", "lead", "summary")
_ITEM = re.compile(r"(?m)^\s*\d+\.\s")
_ITEM_END = re.compile(r"(?m)^\s*(?:TWIN TABLE|CUT|LANDMINES|KILLED|TALLY|DIGESTS|SCOPE|VERDICT|===)\b")
_QUOTED = re.compile(r'"(.+?)"(?=[.,;:)]?(?:\s|$))', re.S)


def _straight(s: str) -> str:
    return (s or "").replace("\u201c", '"').replace("\u201d", '"')


def _replacement_rx(after: str):
    """The replacement as a pattern over folded text: a bracketed placeholder ("[the entity as the deed
    names it]") matches any short run, a chip ("[Primary]") matches itself. None when too little of it
    is literal to check."""
    parts = re.split(r"(\[[^\]]*\])", _fold(after))
    rx, literal = [], 0
    for part in parts:
        if part.startswith("[") and part.endswith("]") and not part[1:].startswith(CHIP_WORDS):
            rx.append(r".{1,200}?")
        else:
            rx.append(re.escape(part))
            literal += len(re.sub(r"\W", "", part))
    return re.compile("".join(rx)) if literal >= 8 else None


def _shows(edit: str, hay: str, folded: str) -> bool:
    """True when the text carries the replacement: `hay` is the text with whitespace and quotes
    normalized, `folded` the same casefolded. A replacement with a bracketed placeholder matches
    through it, and one with too little literal text to match never shows."""
    if any(not p[1:].startswith(CHIP_WORDS) for p in re.findall(r"\[[^\]]*\]", _fold(edit))):
        rx = _replacement_rx(edit)
        return bool(rx and rx.search(folded))
    ed = _norm(edit)
    return bool(ed) and ed in hay


def _same(a: str, b: str) -> bool:
    fa, fb = _fold(a), _fold(b)
    if not fa or not fb:
        return False
    if fa == fb:
        return True
    short, long_ = sorted((fa, fb), key=len)
    return short in long_ and len(short) / len(long_) >= 0.8


TALLY_LINE = re.compile(r"TALLY:\s*verdicts=(\d+)\s+publish=(\d+)\s+revise=(\d+)\s+hold=(\d+)")


def parse_tally(text: str) -> dict:
    """The judge's closing line, `TALLY: verdicts=N publish=N revise=N hold=N`, as the receipt's
    verdict counts. Takes the LAST such line in `text` (a reply may quote an earlier round's).
    Raises ValueError when no line parses or the three counts do not sum to the total: counts
    retyped by hand drift, and the sum is the check."""
    hits = TALLY_LINE.findall(text or "")
    if not hits:
        raise ValueError("no 'TALLY: verdicts=N publish=N revise=N hold=N' line in the text")
    total, publish, revise, hold = (int(x) for x in hits[-1])
    if publish + revise + hold != total:
        raise ValueError("the tally does not add up: verdicts=%d but publish+revise+hold=%d"
                         % (total, publish + revise + hold))
    return {"publish": publish, "revise": revise, "hold": hold}


def digest(text: str) -> str:
    """SHA-256 of the markdown source, newline-normalised so a checkout does not change it."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


# What judged it (recon 2.3, one speaker's audit record carries
# "rule, model and rubric versions"). A receipt that cannot say which version of the judge
# skill and which checker a document passed under cannot be compared across versions, and
# the judge's false-hold rate stays unmeasured while its escaped-error rate is chased by
# the kill list. The blob ids are git's own content hashes of the two files as they sit on disk, so
# `git cat-file -p <blob>` reproduces the exact rule text that judged the document.
JUDGE_SKILL = Path(__file__).resolve().parents[2] / "skills" / "lt-editorial-judge" / "SKILL.md"
CHECKERS_FILE = Path(__file__).resolve().parent / "deliverable.py"


def blob_id(path: Path) -> str:
    """git's blob sha1 of a file's bytes (`git hash-object`), computed without git."""
    data = Path(path).read_bytes()
    h = hashlib.sha1()
    h.update(b"blob %d\0" % len(data))
    h.update(data)
    return h.hexdigest()


@dataclass
class Receipt:
    document: str
    digest: str
    reviewed: str
    reviewer: str
    verdicts: dict
    notes: str = ""
    judge_skill_blob: str = ""
    model_id: str = ""
    checkers_version: str = ""
    findings: Optional[dict] = None
    front_sha256: str = ""

    def to_json(self) -> str:
        return json.dumps({"schema": SCHEMA, "document": self.document, "digest": self.digest,
                           "reviewed": self.reviewed, "reviewer": self.reviewer,
                           "verdicts": self.verdicts, "notes": self.notes,
                           "judge_skill_blob": self.judge_skill_blob, "model_id": self.model_id,
                           "checkers_version": self.checkers_version, "findings": self.findings or {},
                           "front_sha256": self.front_sha256},
                          indent=2, sort_keys=True) + "\n"


def write(md_path: Path, text: str, reviewer: str, verdicts: dict,
          notes: str = "", reviewed: Optional[str] = None, model_id: str = "") -> Path:
    """Record a completed adversarial pass over `text`. Callers write this AFTER the pass, never
    before: the digest is the claim that these verdicts are about these bytes. The receipt also
    records what judged it: the judge skill's blob, the model id the caller names, and the
    deliverable checker's blob, and the finding ledger's counts when it has rows."""
    md_path = Path(md_path)
    r = Receipt(document=md_path.name, digest=digest(text),
                reviewed=reviewed or date.today().isoformat(),
                reviewer=reviewer, verdicts=dict(verdicts), notes=notes,
                judge_skill_blob=blob_id(JUDGE_SKILL) if JUDGE_SKILL.exists() else "",
                model_id=model_id or "",
                checkers_version=blob_id(CHECKERS_FILE) if CHECKERS_FILE.exists() else "",
                findings=findings_summary(md_path), front_sha256=front_digest(text) or "")
    out = receipt_path(md_path)
    out.write_text(r.to_json(), encoding="utf-8")
    return out


def load(md_path: Path) -> Optional[dict]:
    p = receipt_path(md_path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


def check(md_path: Path, text: str, standard: bool = True) -> List[Tuple[str, str]]:
    """Findings for the ship gate. Empty means the pass ran over exactly this text, or over an
    earlier text whose later edits are recorded as made after the pass (`record_post_pass`).

    The render QA keeps these out of `res["ok"]` and in `res["shippable"]`: a clean build and a
    reviewed document are separate claims, and merging them would make every render canary write
    itself a receipt to stay green."""
    if not standard:
        return []
    name = Path(md_path).name
    data = load(md_path)
    if data is None:
        return [("judge_receipt_missing",
                 f"{name}: no {RECEIPT_SUFFIX} beside it; the adversarial pass has not been "
                 f"recorded for this document (write it with tools/judge_receipt.py AFTER the pass)")]
    have, want = data.get("digest", ""), digest(text)
    if have != want and want not in {e.get("digest") for e in data.get("post_pass") or []}:
        return [("judge_receipt_stale",
                 f"{name}: the receipt covers {have[:12]} and the document is now {want[:12]}; record "
                 f"the edit with tools/judge_receipt.py {name} --post-pass \"<what changed>\" --by <who> "
                 "(an edit after the comprehensive pass is listed, not judged again)")]
    return []


# --- edits after the comprehensive pass ---------------------------------
# "I don't think the judge should be run every single time something changes. It should probably be
# saved for like a comprehensive pass." One briefing drew about 25 judge and reader passes from v1.1 to
# v1.4, most of them because the stale-receipt message above said "re-run the judge" after every edit
# An edit made after the pass is now recorded on the receipt with what changed and
# who made it, and the receipt keeps the digest the pass judged, so the record says which bytes were
# judged and which edits were not. A second pass runs on the maintainer's ask.

def record_post_pass(md_path: Path, text: str, note: str, by: str,
                     day: Optional[str] = None) -> dict:
    """Record `text` as an edit made after the recorded pass. Refuses with no receipt, with an empty
    note or author, and when the text is already covered. Returns the entry written. I/O."""
    if not (note or "").strip() or not (by or "").strip():
        raise ValueError("a post-pass edit records what changed (--post-pass \"...\") and who made it (--by)")
    data = load(md_path)
    if data is None:
        raise ValueError("no %s beside %s: the comprehensive pass has not been recorded, so there is no "
                         "pass to edit after" % (RECEIPT_SUFFIX, Path(md_path).name))
    cur = digest(text)
    entries = list(data.get("post_pass") or [])
    if cur == data.get("digest") or cur in {e.get("digest") for e in entries}:
        raise ValueError("the receipt already covers this text (%s)" % cur[:12])
    entry = {"digest": cur, "front_sha256": front_digest(text) or "",
             "date": day or date.today().isoformat(), "by": by.strip(), "note": note.strip()}
    entries.append(entry)
    data["post_pass"] = entries
    receipt_path(md_path).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return entry


def _reader_carries(md_path: Path, text: str, read_front: str) -> bool:
    """Whether a reader's record that read `read_front` covers `text` through the post-pass chain: `text`
    is a recorded edit after the pass, and the reader read the front the pass judged or an earlier
    edit's. A reader's record already stale at the pass stays stale. I/O."""
    chain = post_pass_edits(md_path, text)
    base = (load(md_path) or {}).get("front_sha256", "")
    if not chain or not base:
        return False
    return read_front in {base} | {e.get("front_sha256") for e in chain[:-1]}


def post_pass_edits(md_path: Path, text: str) -> List[dict]:
    """The post-pass entries up to and including the one that covers `text`, or [] when the pass
    judged `text` itself or nothing covers it. Reads the receipt beside the document."""
    data = load(md_path) or {}
    cur = digest(text)
    entries = list(data.get("post_pass") or [])
    if data.get("digest") == cur:
        return []
    for n, e in enumerate(entries):
        if e.get("digest") == cur:
            return entries[:n + 1]
    return []


# --- the finding ledger (2026-10-03) -------------------------------------------------------------
# The receipt records that a pass ran and its tally, never what became of each finding, and only one
# package kept its raw rounds. So the judge's false-hold rate had no data under
# it, and a correction pushed one way in one round and back in the next left no trace. The SCMP
# proofreader study (Cao et al., C+J '26) logged every suggestion with the editor's response and found
# 458 such reversal pairs in the logs; that is the signal this keeps. One row per offending span and
# its replacement, in `<stem>.findings.csv` beside the document, keyed to the digest of the bytes the
# round judged. Three outcomes, as in that study: applied (read off the text by `reconcile`), overruled
# (a person's call, with the reason) and not-acted (seen and left). Blank means nobody has said.

FINDINGS_SUFFIX = ".findings.csv"
FINDINGS_HEADER = ["round", "digest", "reviewed", "finding", "pair", "where", "line", "verdict", "severity",
                   "rule", "stage", "offending", "edit", "edit_kind", "outcome", "outcome_by", "outcome_why",
                   "outcome_on", "historical",
                   "over_budget"]   # the maintainer's reason for a round past the epoch's four
_REVIEWED = re.compile(r"^\s*Reviewed:\s*(\d{4}-\d{2}-\d{2})", re.M)
OUTCOMES = ("applied", "overruled", "not-acted")
# A numbered finding's severity slot never holds a verdict: the document's VERDICT line and the TALLY
# carry those, and a reply that writes one there is still read.
VERDICT_WORDS = ("publish", "revise", "hold")
# The judge skill's stage list ("The stage says where the fault entered"); a test holds the two together.
STAGES = ("discovery", "retrieval", "extraction", "identity", "corroboration", "completeness", "reasoning",
          "citation", "provenance", "scope")

# The drop-in's numbered finding, one per item, which may wrap:
# `  1. doc.md L7. Blocking. completeness. "offending". why. Replacement: "exact text"`. It carries no
# verdict of its own; the document's VERDICT line and the TALLY do. The stage may carry a `Stage:`
# label: replies write it both ways, and read bare-only the stage column would come out empty
# for the labelled ones. A parenthetical may follow the
# line (`quoted L1 (Chapter 01 status line).`): replies write
# one, and the item is read with it.
# The per-claim block the skill's "What it returns" names, one claim at a time and with no line.
_CLAIM_VERDICT = re.compile(r"^\s*(?:[-*]\s+)?VERDICT:\s*(publish|revise|hold)\b", re.I)
_CLAIM_OBJECTION = re.compile(r"^\s*(?:[-*]\s+)?OBJECTION:\s*\S", re.I)
_CLAIM_EDIT = re.compile(r"^\s*(?:[-*]\s+)?EDIT:\s*(.*?)\s*$")
_NUMBERED_START = re.compile(r"^\s*\d+\.\s+\S.*?\sL\d+")
_NUMBERED = re.compile(r"^\s*(\d+)\.\s+(.+?)\s+L(\d+)(?:\s*[-–]\s*L?\d+)?(?:\s*\([^()]*\))?\.\s+"
                       r"([A-Za-z][A-Za-z-]*)\.\s+"
                       r"(?:(?:(?i:stage):\s*)?([A-Za-z][A-Za-z-]*)\.\s+)?(.*)$", re.S)

# `#### H1. Briefing L76 | VERDICT: hold | severity: critical`, the header the rounds have used since
# 2026-10-03; publish rows are one-line bullets and are not findings.
FINDING_HEAD = re.compile(r"^#{2,6}\s*([A-Za-z]{0,3}\d+)\.\s+(.+?)\s*\|\s*VERDICT:\s*(revise|hold)\s*\|"
                          r"\s*severity:\s*([a-z]+)\b.*$", re.I)
_ANY_HEADING = re.compile(r"^#{1,6}\s")
_RULE = re.compile(r"^\s*RULE:\s*(.+?)\s*$")
_OFFENDING = re.compile(r"^\s*(?:[-*]\s+)?OFFENDING(?:\s*\([^)]*\))?:\s*(.*)$")
_EDIT = re.compile(r"^\s*(?:[-*]\s+)?(?:EDIT|Replacement)(?:\s*\(([^)]*)\))?:\s*(.*)$")
_INLINE_EDIT = re.compile(r"\s+(?:EDIT|Replacement)(?:\s*\([^)]*\))?:\s*")
_BECOMES = re.compile(r'"([^"]+)"\s+becomes\s+(?:"([^"]*)"|(cut)\b)', re.I)
_CUT = re.compile(r"^cut\.?$", re.I)
_LINE_NO = re.compile(r"\bL(\d+)")


def findings_path(md_path: Path) -> Path:
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + FINDINGS_SUFFIX)


def _unquote(s: str) -> str:
    s = s.strip()
    if s[:1] in ('"', "“"):
        close = max(s.rfind('"'), s.rfind("”"))
        if close > 0:
            return s[1:close]
    return s


def _slug(s: str) -> str:
    s = re.sub(r"`[^`]*`|\[[^\]]*\]|\([^)]*\)", " ", s.lower())
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def rule_slugs() -> List[str]:
    """The judge skill's own `## ` sections, as slugs, plus the reader's pass. The sections sit in
    SKILL.md and in the reference files it opens (`references/*.md`)."""
    files = [JUDGE_SKILL] + sorted((JUDGE_SKILL.parent / "references").glob("*.md"))
    slugs = [_slug(m.group(1)) for f in files if f.exists()
             for m in re.finditer(r"^##\s+(.+?)\s*$", f.read_text(encoding="utf-8"), re.M)]
    return slugs + ["reader-pass"]


def normalize_rule(raw: str, slugs: Optional[List[str]] = None) -> str:
    """A finding's RULE line as the slug of the skill section it enforces, or `lint:<check>` for a
    lint warn the judge ruled on. A heading written out ("Writing rules (atomic but unified), item 3")
    or shortened ("Exhaust the reporting") resolves to its section; anything else is refused."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if raw.lower().startswith("lint:"):
        name = raw[5:].strip()
        if re.fullmatch(r"[a-z_]+", name):
            return "lint:" + name
    slugs = rule_slugs() if slugs is None else slugs
    s = _slug(raw)
    for sl in sorted(slugs, key=len, reverse=True):
        if s == sl or s.startswith(sl + "-"):
            return sl
    shortened = [sl for sl in slugs if s and sl.startswith(s + "-")]
    if len(shortened) == 1:
        return shortened[0]
    raise ValueError("RULE %r is not a section of the judge skill; use one of %s, or lint:<check>"
                     % (raw, ", ".join(slugs)))


def _pair(offending: str, value: str) -> Tuple[str, str, str]:
    v = value.strip()
    if _CUT.match(v):
        return offending, "", "cut"
    return offending, _unquote(v), "replace"


def _pairs(body: List[str]) -> Tuple[str, List[Tuple[str, str, str]]]:
    rule, pairs, pending, i = "", [], None, 0
    while i < len(body):
        ln = body[i]
        m = _RULE.match(ln)
        if m:
            rule = m.group(1)
            i += 1
            continue
        m = _OFFENDING.match(ln)
        if m:
            parts = _INLINE_EDIT.split(m.group(1), maxsplit=1)
            if pending is not None:
                pairs.append((pending, "", "none"))
            if len(parts) == 2:
                pairs.append(_pair(_unquote(parts[0]), parts[1]))
                pending = None
            else:
                pending = _unquote(parts[0])
            i += 1
            continue
        m = _EDIT.match(ln)
        if m:
            if "append" in (m.group(1) or "").lower():
                added = [_unquote(m.group(2))] if m.group(2).strip() else []
                j = i + 1
                while j < len(body) and body[j].strip()[:1] in ('"', "“"):
                    added.append(_unquote(body[j]))
                    j += 1
                pairs.append(("", "\n".join(added), "append"))
                i = j
                continue
            if pending is not None:
                pairs.append(_pair(pending, m.group(2)))
                pending = None
            elif not pairs and m.group(2).strip():
                # no span quoted: the edit is an instruction ("give the day in the Date column"); it
                # is kept for a person to mark, because no text check can say whether it was followed
                pairs.append(("", _unquote(m.group(2)), "instruction"))
            # else: a conditional alternative to a span already paired; the first replacement stands
            i += 1
            continue
        for bm in _BECOMES.finditer(ln):
            pairs.append((bm.group(1), "", "cut") if bm.group(3) else (bm.group(1), bm.group(2), "replace"))
        i += 1
    if pending is not None:
        pairs.append((pending, "", "none"))
    return rule, pairs


def _numbered(item: str) -> Optional[dict]:
    """One numbered drop-in finding as a ledger row, or None when the item is not one."""
    m = _NUMBERED.match(_straight(item))
    if not m:
        return None
    head, sep, tail = m.group(6).partition("Replacement:")
    off = _QUOTED.search(head)
    tail = tail.strip()
    rep = re.match(r'"(.+?)"(?=[.,;:)]?(?:\s|$))', tail, re.S)
    if rep:
        edit, kind = rep.group(1).strip(), "replace"
    elif _CUT.match(tail) or re.match(r"cut\b", tail, re.I):
        edit, kind = "", "cut"
    elif not sep or not tail or re.match(r"none\b", tail, re.I):
        edit, kind = "", "none"
    else:
        edit, kind = tail, "instruction"
    return {"finding": m.group(1), "pair": 1, "where": "%s L%s" % (m.group(2).strip(), m.group(3)),
            "line": int(m.group(3)), "verdict": "", "severity": m.group(4).lower(), "rule": "",
            "stage": (m.group(5) or "").lower(), "offending": off.group(1).strip() if off else "",
            "edit": edit, "edit_kind": kind}


def _claim(verdict: str, body: List[str]) -> Optional[dict]:
    """One per-claim `VERDICT / OBJECTION / EDIT` block as a ledger row (no span, no line), or None
    when it is not a finding: a publish, or a bare VERDICT line that carries neither an objection nor
    an edit (the numbered drop-in's verdict for the whole document)."""
    if verdict not in ("revise", "hold"):
        return None
    edits = [m.group(1).strip() for m in (_CLAIM_EDIT.match(ln) for ln in body) if m]
    if not edits and not any(_CLAIM_OBJECTION.match(ln) for ln in body):
        return None
    v = _straight(edits[0]) if edits else ""
    quoted = re.match(r'"(.+?)"(?=[.,;:)]?(?:\s|$))', v, re.S)
    if quoted:
        edit, kind = quoted.group(1).strip(), "replace"
    elif not v or re.match(r"none\b", v, re.I):
        edit, kind = "", "none"
    elif _CUT.match(v):
        edit, kind = "", "cut"
    else:
        edit, kind = v, "replace"          # the skill asks for the exact replacement line, quoted or not
    return {"finding": "", "pair": 1, "where": "", "line": "", "verdict": verdict, "severity": "",
            "rule": "", "stage": "", "offending": "", "edit": edit, "edit_kind": kind}


def parse_findings(text: str) -> List[dict]:
    """Every revise and hold finding in a judge reply, one dict per offending span and its
    replacement. Reads the drop-in's numbered items; the per-claim `VERDICT / OBJECTION / EDIT`
    blocks (ids C1, C2, ... in reply order); and the header form the rounds used before the drop-in:
    the header, then OFFENDING / EDIT (or Replacement) lines, the one-line
    `OFFENDING: "x"  EDIT: "y"` form, `EDIT: cut.`, `EDIT (append):` with quoted lines under it,
    and `"x" becomes "y"` inside a row. A finding with no span still gets one row."""
    blocks, cur, items, claims, open_ = [], None, [], [], None
    for ln in (text or "").splitlines():
        h = FINDING_HEAD.match(ln.strip())
        if h:
            cur, open_ = (h, []), None
            blocks.append(cur)
        elif _ANY_HEADING.match(ln):
            cur, open_ = None, None
        elif cur is not None:
            cur[1].append(ln)
        elif _CLAIM_VERDICT.match(ln):
            open_ = (_CLAIM_VERDICT.match(ln).group(1).lower(), [])
            claims.append(open_)
        elif _NUMBERED_START.match(ln):
            open_ = [ln]
            items.append(open_)
        elif open_ is not None:
            if not ln.strip() or _ITEM_END.match(ln) or _ITEM.match(ln):
                open_ = None              # the item ends; a later continuation belongs to nothing
            else:
                (open_[1] if isinstance(open_, tuple) else open_).append(ln)
    slugs = rule_slugs()
    out = []
    for h, body in blocks:
        rule, pairs = _pairs(body)
        where = h.group(2).strip()
        ln_m = _LINE_NO.search(where)
        for k, (off, edit, kind) in enumerate(pairs or [("", "", "none")], 1):
            out.append({"finding": h.group(1), "pair": k, "where": where,
                        "line": int(ln_m.group(1)) if ln_m else "",
                        "verdict": h.group(3).lower(), "severity": h.group(4).lower(),
                        "rule": normalize_rule(rule, slugs), "stage": "", "offending": off, "edit": edit,
                        "edit_kind": kind})
    for item in items:
        row = _numbered(" ".join(s.strip() for s in item))
        if row:
            out.append(row)
    k = 0
    for verdict, body in claims:
        row = _claim(verdict, body)
        if row:
            k += 1
            out.append(dict(row, finding="C%d" % k))
    return out


def stated_digest(reply: str, name: str) -> Optional[str]:
    """The digest a reply's DIGESTS block gives for `name`, if it gives one."""
    m = re.search(re.escape(name) + r"[^0-9a-f\n]{1,40}?([0-9a-f]{12,64})\b", reply or "")
    return m.group(1) if m else None


def load_findings(md_path: Path) -> List[dict]:
    p = findings_path(md_path)
    if not p.exists():
        return []
    with open(p, encoding="utf-8", newline="") as fh:
        return [{k: (r.get(k) or "") for k in FINDINGS_HEADER} for r in csv.DictReader(fh)]


def _write_findings(md_path: Path, rows: List[dict]) -> Path:
    p = findings_path(md_path)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FINDINGS_HEADER, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FINDINGS_HEADER})
    return p


def findings_tally_mismatch(found: List[dict], tally: dict) -> str:
    """Empty when the parsed finding headers add up to the reply's TALLY (hold and revise); else why.
    The ledger refuses a round on it, and tools/skill_evals.py's `findings` assertion uses it to hold
    the judge to a reply the ledger can record."""
    heads = {(f["where"].split()[0].lower() if f["where"] else "", f["finding"]): f["verdict"] for f in found}
    n_hold = sum(1 for v in heads.values() if v == "hold")
    n_rev = sum(1 for v in heads.values() if v == "revise")
    n_any = sum(1 for v in heads.values() if not v)       # numbered items: no verdict of their own
    if (n_hold, n_rev) == (tally["hold"], tally["revise"]) and not n_any:
        return ""
    if n_any and n_hold <= tally["hold"] and n_rev <= tally["revise"] \
            and n_hold + n_rev + n_any == tally["hold"] + tally["revise"]:
        return ""
    return ("the findings do not match the tally: %d finding(s) parsed (%d hold, %d revise, %d numbered), "
            "the TALLY says hold=%d revise=%d; each finding is one numbered item, "
            "'n. <document> L<line>. <severity>. <stage>. \"<offending text>\". <why>. Replacement: ...'"
            % (n_hold + n_rev + n_any, n_hold, n_rev, n_any, tally["hold"], tally["revise"]))


def record_findings(md_path: Path, text: str, reply: str, label: Optional[str] = None,
                    reviewed: Optional[str] = None, historical: bool = False,
                    over_budget: str = "") -> Tuple[Path, int, int]:
    """Append one round's findings to the ledger; (path, rows written, round). Refuses a reply whose
    headers do not add up to its TALLY line, one whose DIGESTS line names other bytes than `text`,
    and a second recording against the same bytes. `label` keeps the findings whose location starts
    with it ("Briefing", "Annex") when one reply judged two documents. `historical` records a round
    kept from before the ledger against the digest its own DIGESTS line states, and needs that line.
    Recording a current round first reconciles the earlier rounds against `text`, the bytes it judged,
    so `reversals` reads their applied edits."""
    tally = parse_tally(reply)
    found = parse_findings(reply)
    mismatch = findings_tally_mismatch(found, tally)
    if mismatch:
        raise ValueError(mismatch)
    name, cur = Path(md_path).name, digest(text)
    said = stated_digest(reply, name)
    if historical:
        if not said:
            raise ValueError("a historical round records against the digest its DIGESTS line gives for %s, "
                             "and this reply gives none" % name)
        cur = said.lower()
    elif said and not cur.startswith(said.lower()):
        raise ValueError("the reply judged %s and %s is now %s; record a round against the bytes it "
                         "read, before the fixes" % (said[:12], name, cur[:12]))
    existing = load_findings(md_path)
    done = sorted({r["round"] for r in existing if r["digest"] == cur})
    if done:
        raise ValueError("findings for these bytes are already recorded (round %s)" % ", ".join(done))
    if label:
        found = [f for f in found if f["where"].lower().startswith(label.strip().lower())]
    rnd = max((int(r["round"]) for r in existing if r["round"].isdigit()), default=0) + 1
    path = findings_path(md_path)
    if not found:
        return path, 0, rnd
    stated_day = _REVIEWED.search(reply) if historical else None
    day = reviewed or (stated_day.group(1) if stated_day else date.today().isoformat())
    if not historical:
        _reconcile_rows(existing, text)   # the bytes this round judged carry the earlier rounds' fixes
    new = [dict(f, round=rnd, digest=cur, reviewed=day, outcome="", outcome_by="", outcome_why="",
                outcome_on="", historical="yes" if historical else "", over_budget=over_budget or "")
           for f in found]
    return _write_findings(md_path, existing + new), len(new), rnd


def _norm(s: str) -> str:
    s = (s or "").replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", " ", s).strip()


def _reconcile_rows(rows: List[dict], text: str, day: Optional[str] = None) -> int:
    hay, folded = _norm(text), _fold(text)
    applied = 0
    for r in rows:
        if r["outcome"]:
            continue
        off, ed, kind = _norm(r["offending"]), _norm(r["edit"]), r["edit_kind"]
        hit = ((kind == "replace" and _shows(r["edit"], hay, folded) and (not off or off not in hay or off in ed))
               or (kind == "cut" and off and off not in hay)
               or (kind == "append" and ed and ed in hay))
        if hit:
            r.update(outcome="applied", outcome_by="auto", outcome_why="",
                     outcome_on=day or date.today().isoformat())
            applied += 1
    return applied


def reconcile(md_path: Path, text: str, day: Optional[str] = None) -> dict:
    """Mark `applied` (by `auto`) every open finding whose fix the text now shows: the replacement
    present (a bracketed placeholder in it matching any short run) and the offending span gone, the
    cut span gone, the appended lines present. A fix in other words, a replacement with nothing
    literal to match, or no fix, stays open for a person to mark; nothing here decides an overrule."""
    rows = load_findings(md_path)
    applied = _reconcile_rows(rows, text, day)
    if applied:
        _write_findings(md_path, rows)
    return {"applied": applied, "open": sum(1 for r in rows if not r["outcome"])}


def reversals(md_path: Path, rnd: int) -> List[str]:
    """Round `rnd`'s replacements that would undo an earlier round's applied edit: its span is that
    edit's replacement and its replacement that edit's span (A to B, then B to A). The skill sends
    each to the maintainer as a question, because a rule that flips between rounds is undecided."""
    rows = load_findings(md_path)
    mine = [r for r in rows if r["round"] == str(rnd) and r["edit_kind"] == "replace" and r["offending"]]
    done = [r for r in rows if r["round"].isdigit() and int(r["round"]) < rnd
            and r["outcome"] == "applied" and r["edit_kind"] == "replace"]
    out = []
    for r in mine:
        for old in done:
            if _same(r["offending"], old["edit"]) and _same(r["edit"], old["offending"]):
                ref = r["finding"] if r["pair"] in ("", "1") else "%s.%s" % (r["finding"], r["pair"])
                out.append("round %d finding %s would undo round %s finding %s: %r became %r, and this "
                           "proposes %r again; do not apply it, ask the maintainer which holds"
                           % (rnd, ref, old["round"], old["finding"], old["offending"], old["edit"], r["edit"]))
                break
    return out


def findings_summary(md_path: Path) -> dict:
    """Counts over the whole ledger, every round: span pairs and each outcome. {} with no ledger."""
    rows = load_findings(md_path)
    if not rows:
        return {}
    out = {"pairs": len(rows), "applied": 0, "overruled": 0, "not-acted": 0, "open": 0}
    for r in rows:
        out[r["outcome"] if r["outcome"] in OUTCOMES else "open"] += 1
    return out


def set_outcome(md_path: Path, ref: str, outcome: str, by: str, why: str = "",
                day: Optional[str] = None) -> int:
    """Mark finding `ref` ("R4" for every span in it, "R4.2" for one) in its latest round; the number
    of rows marked. An overrule carries its reason, as the verdict ledger's overruled column does."""
    if outcome not in OUTCOMES:
        raise ValueError("outcome %r: use one of %s" % (outcome, ", ".join(OUTCOMES)))
    if not (by or "").strip():
        raise ValueError("say who decided (--by)")
    if outcome == "overruled" and not (why or "").strip():
        raise ValueError("an overrule carries its reason (--why)")
    fid, _, pair = ref.strip().partition(".")
    rows = load_findings(md_path)
    hits = [r for r in rows if r["finding"] == fid and (not pair or r["pair"] == pair)]
    if hits:
        latest = max(int(r["round"]) for r in hits)
        hits = [r for r in hits if int(r["round"]) == latest]
    if not hits:
        raise ValueError("no finding %s in %s" % (ref, findings_path(md_path).name))
    for r in hits:
        r.update(outcome=outcome, outcome_by=by.strip(), outcome_why=(why or "").strip(),
                 outcome_on=day or date.today().isoformat())
    _write_findings(md_path, rows)
    return len(hits)


def round_warnings(md_path: Path, text: str, found: List[dict]) -> List[str]:
    """Checks on a round's own proposals before anyone applies them (SCMP's consolidation layer
    rejects suggestions that alter protected terminology, Cao et al., C+J '26). A replacement that
    carries a phrase on the kill list, so a fix does not write back what an earlier round
    killed. A finding whose span sits in the owner's verbatim block: the judge skill says it is a
    question for the maintainer, not an edit. A stage off the skill's list, which the retro count cannot place.
    A verdict word in a numbered finding's severity slot. Warnings only; the author decides."""
    from wt.checkers.deliverable import verbatim_lines   # deliverable does not import this module
    lines = text.replace("\r\n", "\n").split("\n")
    held = _norm(" ".join(ln for n, ln in enumerate(lines, 1) if n in verbatim_lines(lines)))
    kills = [(e, _kill_pattern(e)) for e in load_killed(md_path)]
    out = []
    for f in found:
        ref = "%s.%s" % (f["finding"], f["pair"]) if str(f.get("pair", 1)) != "1" else f["finding"]
        for entry, rx in kills:
            if f["edit"] and rx.search(f["edit"]):
                out.append("%s: the replacement brings back a killed claim (%r); take the fix without it, "
                           "or lift the kill with its reason" % (ref, entry))
                break
        if f.get("stage") and f["stage"] not in STAGES:
            out.append("%s: stage %r is not on the skill's list (%s); retros count findings by stage"
                       % (ref, f["stage"], ", ".join(STAGES)))
        if not f.get("verdict") and f.get("severity") in VERDICT_WORDS:
            out.append("%s: severity %r is a verdict word; the severity says how bad the fault is, and the "
                       "VERDICT line and the TALLY carry the verdict" % (ref, f["severity"]))
        if held and f["offending"] and _norm(f["offending"]) in held:
            out.append("%s: the finding edits the owner's verbatim block; it is a question for the maintainer, "
                       "not an edit" % ref)
    return out


def findings_check(md_path: Path, text: str) -> List[Tuple[str, str]]:
    """Warn class for the ship gate: findings from a round over earlier bytes that nobody has given
    an outcome. A round over the current bytes is still being worked and owes nothing yet, and a
    historical round (recorded after the document shipped) is for mining, not a warn."""
    cur = digest(text)
    open_rows = [r for r in load_findings(md_path)
                 if not r["outcome"] and r["digest"] != cur and r["historical"] != "yes"]
    if not open_rows:
        return []
    rounds = sorted({r["round"] for r in open_rows}, key=lambda x: int(x) if x.isdigit() else 0)
    return [("judge_findings_open",
             "%s: %d finding pair(s) from round %s have no outcome; run tools/judge_receipt.py "
             "--reconcile, then mark the rest --outcome ID=overruled or ID=not-acted"
             % (Path(md_path).name, len(open_rows), ", ".join(rounds)))]


# --- the reader's record ---------------------------------
# Judge rounds read every line, and the skill's reader's pass ("page one answers the
# assignment's questions, in the partner's order") is a step of its own, since a front can pass
# every line check and still not answer the assignment. Before round 1 on a partner
# briefing the judge reads the front alone, with the memo's assignment and the previous
# briefing's front in the dispatch, and grades each question; the author records the reply beside the
# document (`tools/judge_receipt.py <doc> --reader <reply>`), keyed on the front's own bytes (the dek
# and What matters, so a body edit does not stale it). Render QA refuses SHIPPABLE without it, on a
# changed front, or on a tier-1 question graded weak or absent with no override line from the maintainer. The
# code reads presence, freshness and the grade field; whether a grade is right is the maintainer's read.
READER_SUFFIX = ".reader.md"
GRADES = ("answered", "partial", "weak", "absent")
_READER_SHA = re.compile(r"^front_sha256:\s*([0-9a-f]{64})\s*$", re.M)
_READER_FIELD = re.compile(r"^(reviewed|reviewer|verdict):\s*(.*?)\s*$", re.M)
OVERRIDE = re.compile(r"^Override:\s*the maintainer on (\d{4}-\d{2}-\d{2}):\s*(\S.*?)\s*$", re.M)
_VERDICT_WORD = re.compile(r"^\s*VERDICT[^:\n]*:\s*(?:[^\n]*?:\s*)?(publish|revise|hold)\b", re.I | re.M)


def reader_path(md_path: Path) -> Path:
    md_path = Path(md_path)
    return md_path.parent / (md_path.stem + READER_SUFFIX)


def front_text(text: str) -> Optional[str]:
    """The bytes the reader's pass reads: the dek line and the What matters block, from its heading to
    the line before the next `##`. None when the document has no What matters. Pure."""
    from wt.checkers import deliverable as dl
    doc = dl.parse(text)
    wm = doc.what_matters
    if wm is None:
        return None
    lines = text.replace("\r\n", "\n").split("\n")
    stop = next((n for n in doc.h2_lines if n > wm.line), len(lines) + 1)
    dek = [lines[doc.dek_line - 1]] if doc.dek_line else []
    return "\n".join(dek + lines[wm.line - 1:stop - 1]).rstrip("\n") + "\n"


def front_digest(text: str) -> Optional[str]:
    ft = front_text(text)
    return None if ft is None else hashlib.sha256(ft.encode("utf-8")).hexdigest()


def parse_reader(reply: str) -> dict:
    """The reader's pass reply: {"rows": [{"id", "grade", "new", "strongest"}], "verdict"}. A row is a
    table row whose first cell is a question id and whose second is a grade. Pure."""
    rows = []
    for ln in reply.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip().strip("*") for c in s.strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"Q\d{1,2}", cells[0]) and cells[1].lower() in GRADES:
            rows.append({"id": cells[0], "grade": cells[1].lower(),
                         "new": cells[2] if len(cells) > 2 else "",
                         "strongest": cells[3] if len(cells) > 3 else ""})
    v = _VERDICT_WORD.search(reply)
    return {"rows": rows, "verdict": v.group(1).lower() if v else ""}


def write_reader(md_path: Path, text: str, reply: str, reviewer: str, day: Optional[str] = None) -> Path:
    """Record a reader's pass beside the document, against the front it read. Refuses a reply with no
    graded question or no verdict, and a document with no What matters. I/O."""
    got = parse_reader(reply)
    if not got["rows"]:
        raise ValueError("the reply grades no question: one table row per question of the memo, "
                         "| Q1 | answered, partial, weak or absent | new since the last briefing | "
                         "strongest record on the front |")
    if not got["verdict"]:
        raise ValueError("the reply carries no VERDICT line")
    sha = front_digest(text)
    if sha is None:
        raise ValueError("%s has no What matters section for the reader's pass to read" % Path(md_path).name)
    out = ["# Reader's pass: %s" % Path(md_path).name, "",
           "front_sha256: %s" % sha,
           "reviewed: %s" % (day or date.today().isoformat()),
           "reviewer: %s" % reviewer,
           "verdict: %s" % got["verdict"], "",
           "| Q | Grade | New since the previous briefing | Strongest record on the front |",
           "|---|---|---|---|"]
    for r in got["rows"]:
        out.append("| %s | %s | %s | %s |" % (r["id"], r["grade"], r["new"].replace("|", "/"),
                                            r["strongest"].replace("|", "/")))
    out += ["", "<!-- the maintainer's override of a grade goes on its own line below, in this form: "
                "Override: the maintainer on YYYY-MM-DD: the reason -->", ""]
    p = reader_path(md_path)
    p.write_text("\n".join(out), encoding="utf-8", newline="\n")
    return p


def load_reader(md_path: Path) -> Optional[dict]:
    p = reader_path(md_path)
    if not p.is_file():
        return None
    t = p.read_text(encoding="utf-8")
    sha = _READER_SHA.search(t)
    fields = {m.group(1): m.group(2) for m in _READER_FIELD.finditer(t)}
    return {"front_sha256": sha.group(1) if sha else "", "rows": parse_reader(t)["rows"],
            "verdict": fields.get("verdict", ""), "reviewed": fields.get("reviewed", ""),
            "reviewer": fields.get("reviewer", ""),
            "overrides": [(m.group(1), m.group(2)) for m in OVERRIDE.finditer(t)]}


def reader_check(md_path: Path, text: str, assignment) -> List[Tuple[str, str]]:
    """Fail class at the ship gate for a partner briefing with an assignment: the reader's record is
    present, read the current front, grades every question of the memo, and grades no tier-1 question
    weak or absent unless the maintainer's override line stands in the record. Reads the file beside the document."""
    name = Path(md_path).name
    rec = load_reader(md_path)
    if rec is None:
        return [("reader_missing", "no reader's record beside %s: before round 1 the judge reads the front "
                 "against the memo's questions; record the reply with tools/judge_receipt.py %s --reader "
                 "<reply>" % (name, name))]
    cur = front_digest(text) or ""
    if rec["front_sha256"] != cur and not _reader_carries(md_path, text, rec["front_sha256"]):
        return [("reader_stale", "the reader's record read a front (%s) that is no longer this one (%s): the "
                 "dek or What matters changed since; record the edit with tools/judge_receipt.py %s "
                 "--post-pass \"<what changed>\" --by <who>"
                 % ((rec["front_sha256"] or "none")[:12], cur[:12], name))]
    graded = {r["id"]: r for r in rec["rows"]}
    out = []
    missing = [r["id"] for r in (assignment or []) if r["id"] not in graded]
    if missing:
        out.append(("reader_incomplete", "the reader's record grades no row for %s" % ", ".join(missing)))
    for r in assignment or []:
        g = graded.get(r["id"])
        if r.get("tier") == 1 and g and g["grade"] in ("weak", "absent") and not rec["overrides"]:
            out.append(("reader_tier1_weak", "%s (tier 1) is graded %s on the front: it does not ship until the "
                        "front answers it, or the maintainer overrides (Override: the maintainer on YYYY-MM-DD: <reason>)"
                        % (r["id"], g["grade"])))
    return out


# --- the round budget ---------------------
# Without a budget, research keeps landing between judge rounds and every round judges new text,
# and a budget that each fold reopens does not bound them. The judge is saved for a
# comprehensive pass. An installment (opened by the memo's Decision, and after a version is
# ready to send by its `Ready:` line, or by a `Sent:` line where one is kept) gets one pass of three rounds: the reader's pass, one adversarial round over the whole package
# and one verification of its fixes. Folds do not open a budget. A fourth round is refused unless the maintainer
# allows it (`--over-budget "the maintainer: <reason>"`, written into the round's ledger rows). Rounds already in a
# ledger are counted and never refused. A round with no finding writes no ledger row, so it is not counted.
ROUND_BUDGET = 3
OVER_BUDGET = re.compile(r"^\s*the maintainer:\s*\S")


def epoch_rounds(md_path: Path, start: str) -> List[str]:
    """The ledger's round numbers reviewed on or after `start` (an ISO date), in order."""
    rounds = {r["round"] for r in load_findings(md_path) if r["reviewed"] >= start}
    return sorted(rounds, key=lambda x: int(x) if x.isdigit() else 0)


def round_budget_refusal(md_path: Path, memo_text: Optional[str], over_budget: Optional[str] = None) -> str:
    """Why a new round on a partner briefing is refused, or "" when it may be recorded: the memo must
    record the maintainer's Decision, and the current epoch must hold fewer than ROUND_BUDGET rounds unless
    `over_budget` carries the maintainer's reason."""
    from wt.checkers import finding_memo as fm
    if memo_text is None:
        return ("no finding memo beside %s: the memo's Decision is the research freeze, and round 1 waits "
                "for it" % Path(md_path).name)
    bad = fm.sent_faults(memo_text)
    if bad:
        return ("the memo's line %r carries no calendar date: correct it (Ready: <version> for <partner> on "
                "YYYY-MM-DD), because it says which installment this round belongs to" % bad[0])
    eps = fm.epochs(memo_text)
    if not eps:
        return ("the memo records no Decision (Lead: <n>, Decided by: the maintainer on <YYYY-MM-DD>): the maintainer's Decision "
                "is the research freeze, and round 1 waits for it")
    start, label = eps[-1]
    done = epoch_rounds(md_path, start)
    if len(done) < ROUND_BUDGET or (over_budget and OVER_BUDGET.match(over_budget)):
        return ""
    return ("this would be round %d of the installment %s opened on %s (rounds %s already): an installment "
            "gets one comprehensive pass of %d rounds, the reader's pass, one adversarial round over the whole "
            "package and one verification of its fixes. Record later edits with --post-pass; the maintainer "
            "can ask for another round with --over-budget \"the maintainer: <reason>\""
            % (len(done) + 1, label, start, ", ".join(done), ROUND_BUDGET))


__all__ = ["RECEIPT_SUFFIX", "KILL_SUFFIX", "LOCK_SUFFIX", "SCHEMA", "Receipt",
           "receipt_path", "digest", "write", "load", "check", "kill_path", "load_killed", "killed",
           "lock_path", "load_locks", "locks", "add_kills", "lift_kill", "FINDINGS_SUFFIX",
           "FINDINGS_HEADER", "OUTCOMES", "STAGES", "findings_path", "parse_findings", "findings_tally_mismatch",
           "round_warnings", "normalize_rule", "rule_slugs", "stated_digest", "load_findings",
           "record_findings", "reconcile", "reversals", "findings_summary", "set_outcome", "findings_check",
           "READER_SUFFIX", "GRADES", "reader_path", "front_text", "front_digest", "parse_reader",
           "write_reader", "load_reader", "reader_check", "ROUND_BUDGET", "epoch_rounds",
           "round_budget_refusal", "record_post_pass", "post_pass_edits"]
