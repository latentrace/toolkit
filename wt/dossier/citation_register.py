"""The citation register: one row per source a package cites, and whether to keep a copy of it.

A partner checks a sentence against its source. That needs a citation, not a copy: where the
record lives (its URL and an archived copy), what was read there (the passage, carried by each
claim), and a fingerprint of what was read. So the register holds pointers by default, and a copy
only where a pointer would fail the partner or the house:

  * the Internet Archive holds no copy of the page (``none``; IA-scoped, and no archive.today
    fallback, per docs/sources/WAYBACK_README.md), or its copy is not a clean capture (a
    redirect, an error page: a status other than 200, which the README says to spot-check);
  * the page is on a host where pages change or vanish (social, video, messaging);
  * the page is behind a login or paywall a partner cannot open (PACER and the like);
  * the archive's copy was captured more than CAPTURE_WINDOW_DAYS from the read the ledger states,
    or, where the ledger states no read, more than that before the ledger's latest date, so it
    may show another version of the page (the Protocol's paras
    157 to 160 define authenticity as an item shown unchanged since it was collected);
  * a person says so (``keep_override``), as for the record behind a Primary claim about a
    powerful person, whose exact bytes matter if the claim is challenged.

The rule writes ``keep_copy`` (yes, no, or pending while the lookup is unfinished) and its reasons.
``capture_check`` says what the capture's date was compared with. The availability API answers
with the latest capture, not the one nearest the read, so a lookup run long after the read can
draw a copy the rule then keeps; a capture after a bare ledger date is not kept, because nothing
says which version was read.
A person's columns (``keep_override``, ``override_reason``, ``held_path``, ``read_sha256``) are
never written by code and are carried across every rebuild. ``held_path`` and ``read_sha256`` are
filled by the next step, the join from the quote bindings to each source id (C7); until then they
stay as a person left them.

Stdlib only; reads the package's source ledgers (wt.dossier.ledger_claims.parse_ledger) and the
lookup checkpoint (wt.sources.wayback.lookup); writes only the register.
"""
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from wt.dossier.ledger_claims import LedgerRow, parse_ledger

REGISTER_COLS = ["source_id", "record", "custodian", "record_date", "url",
                 "archive_outcome", "archive_url", "archive_timestamp", "archive_status",
                 "looked_up_at", "capture_check", "keep_copy", "keep_reason",
                 "keep_override", "override_reason", "held_path", "read_sha256"]
PERSON_COLS = ("keep_override", "override_reason", "held_path", "read_sha256")

# Hosts whose pages change or vanish: posts are edited and deleted, channels close, videos go
# private. A copy is kept even when the archive holds one, because the archive's copy of these
# hosts is often a login wall or an empty player.
VOLATILE_HOSTS = frozenset("""t.me telegram.me telegram.org x.com twitter.com instagram.com
facebook.com fb.com fb.watch tiktok.com youtube.com youtu.be vk.com ok.ru threads.net
linkedin.com truthsocial.com rumble.com""".split())
# Hosts a partner cannot open from a link: paid or login-gated court and legal databases.
GATED_HOSTS = frozenset("""pacer.uscourts.gov pacer.gov lexisnexis.com westlaw.com
bloomberglaw.com law360.com""".split())

REASON_NONE = "no Internet Archive copy (IA-scoped)"
REASON_VOLATILE = "the page can change or vanish (social, video or messaging host)"
REASON_GATED = "behind a login or paywall a partner cannot open"
REASON_NO_URL = "no public URL in the source ledger"
REASON_PENDING = "archive lookup not finished"
REASON_UNCLEAN = "the archive's copy is not a clean capture (status %s); spot-check it"
REASON_FAR = "the archive's copy is from %s, %d days from the read on %s; it may show another version"
REASON_BEFORE = ("the archive's copy is from %s, %d days before the ledger's date %s; it may show "
                 "an earlier version")
_CAPTURE_MARK = "the archive's copy is from "

# A month either side of the read. A registry page changes with each filing and a news page
# rarely, so this is a house limit, not a measured one; a person widens it for a row by override.
CAPTURE_WINDOW_DAYS = 30

CHECK_READ = "%d days from the read"
CHECK_LEDGER = "read date not stated; checked against the ledger's date"
CHECK_NO_DATE = "no full date in the ledger to check against"
CHECK_BAD_TS = "the capture's date did not parse"

_MONTHS = ("January February March April May June July August September October November "
           "December").split()
# "October 7, 2026", "October 7 and 8, 2026" (the last day counts), "October 7 to 9, 2026"
_LONG_DATE = re.compile(r"\b(%s)\s+(\d{1,2})((?:\s*(?:,|and|to)\s*\d{1,2}\b)*),?\s+(\d{4})\b"
                        % "|".join(_MONTHS))
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_READ = re.compile(r"\bread\b", re.I)


def _dates(text: str) -> List[date]:
    """Every full date in the text, in the order written; impossible dates are dropped."""
    found: List[Tuple[int, date]] = []
    for m in _LONG_DATE.finditer(text or ""):
        days = re.findall(r"\d{1,2}", m.group(3)) or [m.group(2)]
        try:
            found.append((m.start(), date(int(m.group(4)), _MONTHS.index(m.group(1)) + 1, int(days[-1]))))
        except ValueError:
            pass
    for m in _ISO_DATE.finditer(text or ""):
        try:
            found.append((m.start(), date(int(m.group(1)), int(m.group(2)), int(m.group(3)))))
        except ValueError:
            pass
    return [d for _, d in sorted(found, key=lambda x: x[0])]


def read_date(cell: str) -> Optional[date]:
    """The read date a ledger's Date cell states: the last full date in the last clause that says
    "read" ("read October 7, 2026"; "Filed May 2, 2025; read in full October 9, 2026"). A bare
    date is None, because it may be the record's own date."""
    clauses = [c for c in (cell or "").split(";") if _READ.search(c)]
    dates = _dates(clauses[-1]) if clauses else []
    return dates[-1] if dates else None


def ledger_date(cell: str) -> Optional[date]:
    """The latest full date anywhere in the cell, whatever it dates."""
    dates = _dates(cell)
    return max(dates) if dates else None


def archive_date(timestamp: str) -> Optional[date]:
    """The day of a Wayback timestamp (YYYYMMDDhhmmss)."""
    m = re.match(r"(\d{4})(\d{2})(\d{2})", timestamp or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def capture_check(lookup: Optional[dict], date_cell: str = "") -> Tuple[str, str]:
    """(what the capture's date was compared with, the reason to keep a copy or "").

    Only a clean found copy is checked; the other outcomes have their own reasons in keep_rule."""
    lookup = lookup or {}
    if lookup.get("outcome") != "found" or str(lookup.get("archive_status", "") or "") not in ("", "200"):
        return "", ""
    taken = archive_date(str(lookup.get("archive_timestamp", "") or ""))
    if taken is None:
        return CHECK_BAD_TS, ""
    read = read_date(date_cell)
    if read is not None:
        gap = abs((taken - read).days)
        far = gap > CAPTURE_WINDOW_DAYS
        return CHECK_READ % gap, (REASON_FAR % (taken.isoformat(), gap, read.isoformat()) if far else "")
    dated = ledger_date(date_cell)
    if dated is None:
        return CHECK_NO_DATE, ""
    before = (dated - taken).days
    far = before > CAPTURE_WINDOW_DAYS
    return CHECK_LEDGER, (REASON_BEFORE % (taken.isoformat(), before, dated.isoformat()) if far else "")


def host_of(url: str) -> str:
    try:
        h = (urlparse(url or "").hostname or "").lower()
    except ValueError:
        return ""
    for p in ("www.", "m.", "mobile."):
        if h.startswith(p):
            h = h[len(p):]
    return h


def _on(host: str, hosts: Iterable[str]) -> bool:
    return any(host == h or host.endswith("." + h) for h in hosts)


def is_gated(host: str) -> bool:
    # ecf.<district>.uscourts.gov is PACER's filing side; the public court sites are not gated
    return _on(host, GATED_HOSTS) or (host.startswith("ecf.") and host.endswith(".uscourts.gov"))


def keep_rule(url: str, lookup: Optional[dict], date_cell: str = "") -> Tuple[str, str]:
    """(keep_copy, reasons) for one source: yes, no, or pending. ``date_cell`` is the ledger's
    Date cell, read for the date the record was read."""
    reasons: List[str] = []
    if not url or urlparse(url).scheme not in ("http", "https"):
        reasons.append(REASON_NO_URL)
    else:
        host = host_of(url)
        if _on(host, VOLATILE_HOSTS):
            reasons.append(REASON_VOLATILE)
        if is_gated(host):
            reasons.append(REASON_GATED)
        outcome = (lookup or {}).get("outcome", "")
        status = str((lookup or {}).get("archive_status", "") or "")
        if outcome == "none":
            reasons.append(REASON_NONE)
        elif outcome == "found" and status not in ("", "200"):
            reasons.append(REASON_UNCLEAN % status)
        elif outcome == "found":
            far = capture_check(lookup, date_cell)[1]
            if far:
                reasons.append(far)
        elif not reasons:
            return "pending", REASON_PENDING
    return ("yes", "; ".join(reasons)) if reasons else ("no", "")


def sources(md_path, extra_ledgers: Iterable = ()) -> Dict[str, LedgerRow]:
    """Every ledger row the package can cite; the document's own ledger wins, as in build."""
    out: Dict[str, LedgerRow] = {}
    for extra in extra_ledgers or ():
        out.update(parse_ledger(Path(extra).read_text(encoding="utf-8")))
    out.update(parse_ledger(Path(md_path).read_text(encoding="utf-8")))
    return out


def load_register(path: Path) -> Dict[str, dict]:
    path = Path(path)
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as f:
        return {r["source_id"]: r for r in csv.DictReader(f) if r.get("source_id")}


def build_register(rows: Dict[str, LedgerRow], lookups: Dict[str, dict],
                   previous: Optional[Dict[str, dict]] = None) -> List[dict]:
    previous = previous or {}
    out = []
    for sid, lr in rows.items():
        lk = lookups.get(lr.url) if lr.url else None
        keep, why = keep_rule(lr.url, lk, lr.date)
        row = {"source_id": sid, "record": lr.record, "custodian": lr.custodian,
               "record_date": lr.date, "url": lr.url,
               "archive_outcome": (lk or {}).get("outcome", "") if lr.url else "",
               "archive_url": (lk or {}).get("archive_url", ""),
               "archive_timestamp": (lk or {}).get("archive_timestamp", ""),
               "archive_status": (lk or {}).get("archive_status", ""),
               "looked_up_at": (lk or {}).get("looked_up_at", ""),
               "capture_check": capture_check(lk, lr.date)[0] if lr.url else "",
               "keep_copy": keep, "keep_reason": why}
        before = previous.get(sid, {})
        for c in PERSON_COLS:
            row[c] = before.get(c, "")
        out.append(row)
    return out


def write_register(rows: List[dict], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=REGISTER_COLS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in REGISTER_COLS})
    tmp.replace(path)
    return path


def summary(rows: List[dict]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        key = r.get("keep_override") or r.get("keep_copy") or ""
        out[key] = out.get(key, 0) + 1
    return out


def capture_counts(rows: List[dict]) -> Dict[str, int]:
    """Clean copies by what their date was checked against, and how many the rule kept for it."""
    out = {"read": 0, "ledger": 0, "none": 0, "far": 0}
    for r in rows:
        note = r.get("capture_check", "")
        if re.fullmatch(CHECK_READ.replace("%d", r"\d+"), note):
            out["read"] += 1
        elif note == CHECK_LEDGER:
            out["ledger"] += 1
        elif note in (CHECK_NO_DATE, CHECK_BAD_TS):
            out["none"] += 1
        if _CAPTURE_MARK in r.get("keep_reason", ""):
            out["far"] += 1
    return out
