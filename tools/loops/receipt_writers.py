"""receipt_writers.py - D5 phase 1 (Velocity Rebalance, the maintainer-ratified 2026-07-02):
receipt-driven generation of the four PURE-DATA close-out artifacts, so hand-authored
claims about repo/canon state (the #1 measured lesson class, premise-unverified 28-29/97)
stop being written by hand and can no longer go stale or lie.

Source of truth: the safe_apply JOB RECEIPT (wt.security.safe_apply emits it on a
successful gated apply: job_id, ts, gate, per-file rows before/after + delta + sha256).
Every STATE fact in a generated artifact is derived from the receipt or the file being
edited - never typed. The judgment residue (lesson prose, CHANGELOG narrative, handoff
next-actions) stays authored and is passed IN as arguments.

Writers (all refuse-closed, all preserve existing bytes):
  load_receipt          parse + validate the receipt shape
  derived_facts_line    the generated one-line state summary (bans hand-typed deltas)
  append_changelog      docs/CHANGELOG_v1_to_v2.md entry (facts derived, narrative authored)
  append_deltas         inputs/deltas_log.csv row (lesson_type fail-closed vs the
                        LESSON_TYPE_VOCAB in the sibling cycle_report.py)
  flip_running_status   work/RUNNING.md: flip ONLY the matching job block's status row
  append_lock_log       work/CANON_WRITE_LOCK.md: append one status-log line at EOF
  stanza_skeleton       a handoff-stanza template with the receipt facts pre-filled
                        (printed, never auto-written - the stanza stays authored)

Loaded by path from tools/closeout.py (tools/loops is not a package). Stdlib-only.
ASCII-only output. Unit-tested in tests/test_receipt_close.py.
"""
import csv
import importlib.util as _ilu
import io
import json
import re
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _cycle_report():
    spec = _ilu.spec_from_file_location("cycle_report", _HERE / "cycle_report.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LESSON_TYPE_VOCAB = _cycle_report().LESSON_TYPE_VOCAB


class ReceiptError(ValueError):
    """Receipt missing, unparseable, or not attesting a gated APPLIED state."""


def load_receipt(path):
    """Parse + validate. Refuse-closed: a receipt that does not attest an APPLIED,
    gate-GREEN state cannot drive bookkeeping (it would be the stale-record class
    this module exists to kill)."""
    p = Path(path)
    if not p.exists():
        raise ReceiptError("receipt not found: %s" % path)
    try:
        r = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        raise ReceiptError("receipt unparseable: %s" % e.__class__.__name__)
    if r.get("applied") is not True:
        raise ReceiptError("receipt does not attest an APPLIED state")
    if r.get("gate") != "GREEN":
        raise ReceiptError("receipt gate is %r, not GREEN" % r.get("gate"))
    if not isinstance(r.get("files"), dict) or not r["files"]:
        raise ReceiptError("receipt carries no files")
    return r


def derived_facts_line(receipt):
    """The generated state line: every number comes from the receipt. Pure. A receipt
    carrying a ``sweep`` block appends its five facts."""
    parts = []
    for name in sorted(receipt["files"]):
        f = receipt["files"][name]
        parts.append("%s %+d (%d->%d rows, sha %s)" % (
            name, f.get("delta", 0), f.get("rows_before", 0), f.get("rows_after", 0),
            (f.get("sha256_after") or "")[:8]))
    line = "[receipt %s %s; gate GREEN; %s]" % (
        receipt.get("job_id") or "?", receipt.get("ts") or "?", "; ".join(parts))
    s = receipt.get("sweep")
    if s:
        line += " [sweep: probe %s%s; %d pulled, %d cited; %d negatives read: %s]" % (
            "hit" if s.get("planted_probe_hit") else "MISSED",
            "; counterfactual hit" if s.get("counterfactual_hit") is True else "",
            s.get("rows_pulled", 0), s.get("rows_cited", 0), s.get("negatives_read", 0),
            s.get("negatives_note", ""))
    return line


# The sweep receipt (the model-routing rule's probe rule made a
# recorded fact): one speaker's pulled-versus-cited count and another's negatives sample, on the
# receipt rather than in prose. Refuse-closed: a missed probe voids the sweep and cannot be
# written up as one; cited never exceeds pulled; a sweep that read no negatives has not
# done the single most-skipped check.
SWEEP_KEYS = ("planted_probe_hit", "rows_pulled", "rows_cited", "negatives_read", "negatives_note")
# a reduction of a public document
# that planted a counterfactual copy (tools/loops/counterfactual.py) records its result beside the
# known-answer probe's. Absent when the brief planted none, so a receipt without one is unchanged.
SWEEP_OPTIONAL_KEYS = ("counterfactual_hit",)


def sweep_block(planted_probe_hit, rows_pulled, rows_cited, negatives_read, negatives_note,
                counterfactual_hit=None):
    """The ``sweep`` block of a receipt, validated. Pure. ``counterfactual_hit`` is None when the
    brief planted no counterfactual copy; when it planted one, anything but True is refused."""
    if planted_probe_hit is not True:
        raise ReceiptError("planted known-answer probe MISSED: the sweep's zeros are void and "
                           "the work escalates a tier; no receipt is written for it")
    if counterfactual_hit is not None and counterfactual_hit is not True:
        raise ReceiptError("counterfactual probe MISSED: the leg did not report the altered value, so "
                           "it read its memory or not the page; the reduction is void and the work "
                           "escalates a tier; no receipt is written for it")
    pulled, cited, negs = int(rows_pulled), int(rows_cited), int(negatives_read)
    if pulled < 0 or cited < 0 or negs < 0:
        raise ReceiptError("sweep counts cannot be negative")
    if cited > pulled:
        raise ReceiptError("rows_cited (%d) exceeds rows_pulled (%d)" % (cited, pulled))
    if negs < 1 or not str(negatives_note).strip():
        raise ReceiptError("a sweep receipt records the negatives it read (negatives_read >= 1) "
                           "and what they showed (negatives_note); sampling the negatives is the "
                           "check most often skipped")
    block = {"planted_probe_hit": True, "rows_pulled": pulled, "rows_cited": cited,
             "negatives_read": negs, "negatives_note": str(negatives_note).strip()}
    if counterfactual_hit is True:
        block["counterfactual_hit"] = True
    return block


def changelog_entry(receipt, title, body, date):
    """One CHANGELOG entry. The facts line is DERIVED; title/body are the authored
    narrative. Pure."""
    facts = derived_facts_line(receipt)
    return "\n## [%s] %s\n%s %s\n" % (date, title.strip(), body.strip(), facts)


def append_changelog(path, receipt, title, body, date):
    """Append the entry at EOF (entries are chronological, newest last). Preserves
    the existing bytes exactly and writes the entry in the file's OWN newline
    convention (the CHANGELOG is a CRLF file; an LF entry in it would be the first step of
    a flip of the whole file's line endings). Returns the appended entry text."""
    p = Path(path)
    prior = ""
    if p.exists():
        with io.open(p, encoding="utf-8", newline="") as fh:
            prior = fh.read()
    crlf = prior.count("\r\n")
    nl = "\r\n" if crlf > prior.count("\n") - crlf else "\n"
    entry = changelog_entry(receipt, title, body, date).replace("\r\n", "\n").replace("\n", nl)
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(prior + entry)
    return entry


# Failure-first acceptance columns (PHOENIX Stint B): every
# deltas row dated AFTER the grandfather date must carry the pair -- red_before (the
# job's acceptance check OBSERVED failing before the work; prefix "RED ") and
# green_after (the same check passing after; prefix "GREEN "). A check never seen red
# is the vacuous-acceptance class (count-not-content x13 despite the prose rule); the
# writer refuses it at authoring time, the deltas lint re-refuses it at review time.
DELTAS_HEADER = ["date", "job", "lesson_type", "delta", "source",
                 "red_before", "green_after"]
# ONE constant, cycle_report's (the parity the B+C review flagged as pledged-but-
# unenforced): rows dated <= this predate the failure-first contract.
ACCEPT_GRANDFATHER = _cycle_report().DELTAS_ACCEPT_GRANDFATHER
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _acceptance_ok(red_before, green_after):
    return (str(red_before).startswith("RED ")
            and str(green_after).startswith("GREEN "))


# a check that passed what a person later
# caught is fixed by a planted-fault case that drives the real check and is seen red. The
# canary is owed only where the check that passed guards one of KERNEL_GUARDS. The row says so
# with `guards`, and then names the canary in green_after as `tests/<file>.py::<test>`;
# tools/deltas_add.py resolves and proves it. Every other miss is a lesson row and nothing more.
GATE_CANARY_AFTER = "2026-10-04"
KERNEL_GUARDS = ("canon", "secrets", "injection")
_CANARY_RE = re.compile(r"(tests/[\w/.-]+\.py)::(\w+)")


def canary_refs(text):
    """[(path, test name)] for every `tests/<file>.py::<test>` token in the text. Pure."""
    return _CANARY_RE.findall(str(text or ""))


def deltas_row(job, lesson_type, lesson, source, date, red_before="", green_after="",
               caught_by=None, guards=None):
    """One deltas_log row dict, lesson_type fail-closed against the controlled vocab,
    failure-first pair fail-closed for post-grandfather dates. A blank or non-ISO
    date refuses outright -- an undatable row would otherwise classify as historic
    and slip every date-gated contract (fail-open via the back door). Pure."""
    if lesson_type not in LESSON_TYPE_VOCAB:
        raise ReceiptError("lesson_type %r not in the controlled vocab %s"
                           % (lesson_type, sorted(LESSON_TYPE_VOCAB)))
    if not _ISO_DATE.match(str(date or "")):
        raise ReceiptError("deltas row date must be ISO YYYY-MM-DD, got %r" % date)
    if str(date) > ACCEPT_GRANDFATHER and not _acceptance_ok(red_before, green_after):
        raise ReceiptError(
            "failure-first pair required for a %s row: red_before must start 'RED ' "
            "(the acceptance check observed FAILING before the work) and green_after "
            "must start 'GREEN ' (the same check passing after); got red_before=%r "
            "green_after=%r. A check never seen red proves nothing (PHOENIX Stint B)"
            % (date, red_before, green_after))
    if (red_before or green_after) and not _acceptance_ok(red_before, green_after):
        raise ReceiptError("malformed failure-first pair: red_before=%r green_after=%r "
                           "(prefixes are 'RED ' / 'GREEN ')" % (red_before, green_after))
    if guards and guards not in KERNEL_GUARDS:
        raise ReceiptError("guards %r is not one of %s"
                           % (guards, list(KERNEL_GUARDS)))
    if guards and str(date) > GATE_CANARY_AFTER and not canary_refs(green_after):
        raise ReceiptError(
            "a miss in a check that guards %s names its planted-fault canary in green_after as "
            "tests/<file>.py::<test>: the case that drives the real check with the fault that "
            "slipped, seen red before the fix; got green_after=%r"
            % (guards, green_after))
    return {"date": date, "job": job, "lesson_type": lesson_type,
            "delta": lesson, "source": source,
            "red_before": red_before, "green_after": green_after}


def append_deltas(path, row):
    """Append the row CRLF/LF-faithful to the existing file (newline style detected
    from the file's own first line; new file = LF, 7-col header). Width-aware: a
    legacy 5-col file takes only legacy rows (blank failure-first pair); a row
    CARRYING the pair refuses against a legacy file rather than silently dropping
    the observations -- widen the file first (one-time header+pad migration)."""
    p = Path(path)
    raw = p.read_bytes() if p.exists() else b""
    term = "\r\n" if raw[:raw.find(b"\n") + 1].endswith(b"\r\n") else "\n"
    legacy_file = bool(raw) and b"red_before" not in raw.split(b"\n", 1)[0]
    red, green = row.get("red_before", ""), row.get("green_after", "")
    if legacy_file and (red or green):
        raise ReceiptError(
            "append_deltas: %s still has the legacy 5-col header but the row carries "
            "the failure-first pair; widen the file first (add red_before,green_after "
            "to the header and pad existing rows) -- refusing to drop observations" % p)
    cells = [row["date"], row["job"], row["lesson_type"], row["delta"], row["source"]]
    if not legacy_file:
        cells += [red, green]
    buf = io.StringIO()
    csv.writer(buf, lineterminator=term).writerow(cells)
    line = buf.getvalue()
    header = "" if raw else (",".join(DELTAS_HEADER) + term)
    joiner = "" if (not raw or raw.endswith(b"\n")) else term
    with io.open(p, "a", encoding="utf-8", newline="") as f:
        f.write(header + joiner + line)
    return line


def flip_running_status(text, job_id, new_status):
    """Flip ONLY the status row of the block whose `| job |` row contains job_id.
    Pure on the raw string (line endings preserved). Returns new text.
    Refuse-closed: zero or multiple matching blocks raise ReceiptError."""
    blocks = re.split(r"(\n-{3,}\r?\n)", text)   # keep separators
    hits = [i for i in range(0, len(blocks), 2)
            if re.search(r"^\|\s*job\s*\|.*" + re.escape(job_id), blocks[i],
                         re.MULTILINE | re.IGNORECASE)]
    if len(hits) != 1:
        raise ReceiptError("job-id %r matches %d RUNNING.md blocks (need exactly 1)"
                           % (job_id, len(hits)))
    i = hits[0]
    # (\r?) keeps a CRLF row's carriage return so line endings survive the flip
    new_block, n = re.subn(r"^\|\s*status\s*\|.*\|[ \t]*(\r?)$",
                           lambda m: "| status | %s |%s" % (new_status, m.group(1)),
                           blocks[i], count=1, flags=re.MULTILINE)
    if n != 1:
        raise ReceiptError("no `| status |` row found in the %r block" % job_id)
    blocks[i] = new_block
    return "".join(blocks)


def flip_running_file(path, job_id, new_status):
    p = Path(path)
    if not p.exists():
        return False
    with io.open(p, encoding="utf-8", newline="") as fh:
        raw = fh.read()
    new = flip_running_status(raw, job_id, new_status)
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    return True


def append_lock_log(path, receipt, note, date):
    """One CANON_WRITE_LOCK status-log line at EOF, facts derived from the receipt."""
    p = Path(path)
    if not p.exists():
        return None
    line = "- %s %s %s %s\n" % (date, receipt.get("job_id") or "?",
                                note.strip(), derived_facts_line(receipt))
    with io.open(p, encoding="utf-8", newline="") as fh:
        prior = fh.read()
    joiner = "" if prior.endswith("\n") else "\n"
    with io.open(p, "w", encoding="utf-8", newline="") as f:
        f.write(prior + joiner + line)
    return line


def stanza_skeleton(receipt, date):
    """A handoff-stanza TEMPLATE with the receipt facts pre-filled. Printed for the
    author; the judgment sections stay <AUTHOR> placeholders. Pure."""
    job = receipt.get("job_id") or "<JOB>"
    return (
        "## Terminal session, %s\n\n"
        "**Lane:** terminal. Canonical-writer.\n\n"
        "**Accomplished:**\n- Gated apply landed %s\n- <AUTHOR: what + why>\n\n"
        "**Decisions (the maintainer):** <AUTHOR>\n\n"
        "**Lesson (Expected / Actual / Delta):**\n- **Expected:** <AUTHOR>\n"
        "- **Actual:** <AUTHOR>\n- **Delta:** <AUTHOR>\n\n"
        "**Loose ends:** <AUTHOR or 'none'>\n\n"
        "**Write-scope:** <AUTHOR: enumerate>\n"
        % (job, derived_facts_line(receipt)))
