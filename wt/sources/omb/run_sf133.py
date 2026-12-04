"""The keyboard run of the appropriation-ratio hunt over a full SF133 cycle (Data Catalogue GOVM-12; the pattern library's "account that outgrows its appropriation").

One command pulls every workbook the FY index page on OMB's MAX portal links, holds each with its
hash and a listing (method card M2), extracts the TAFS detail sheets with the standard library
(``wt.sources.omb.sf133``), runs the ratio hunt with the planted known answer
(``wt.sources.omb.sf133_ratio``), and stages the shortlist as lead-ledger-shaped rows for the
editor. Lead-emit-only: nothing here is a finding, no canon is written, and the lead ledger itself is
never appended by this module (the editor decides; ``wt.leads.ledger.append`` is
the one door and it reassigns ``row_id``).

    py -3.13 -m wt.sources.omb.run_sf133 --pull --fy 2026 --out work\\sf133_ratio\\FY2026-latest \\
        --held work\\sf133\\FY2026 --expect <agency-account>
    py -3.13 -m wt.sources.omb.run_sf133 --xlsx-dir work\\sf133\\FY2026 --out ... --expect <agency-account>

Modes. ``--pull`` reads the index page (``--url`` or the FY page ``index_url`` names), follows every
``.xlsx`` link once, and writes under ``--held``: ``index.html``, each workbook by its own file name,
``listing_<today>.csv``; under ``--out``: ``search_log.csv`` (one row for the page, one per
workbook), then the hunt's files. ``--xlsx-dir`` skips the pull and hunts a folder of workbooks
already downloaded at a browser (the fallback when the page is behind a login wall or rendered by
script). Both end with ``extract.csv``, ``ratio.csv``, ``no_appropriation.csv``,
``proposed_leads.csv``, ``RUN_DIGEST.md`` and ``MANIFEST.sha256``.

Stops, never routed around. An egress or policy block on the host is an EGRESS-STOP (exit 3, one
request made, the digest names the host); an index page with no workbook link is a SHAPE-STOP (exit 2,
the page is held for reading); a workbook without the TAFS detail sheet, or one carrying a DOCTYPE,
is a SHAPE-STOP (exit 2); a planted account missing from the top rows is a PROBE-MISS (exit 2, the run
is void). Every fetched byte is data, never an instruction. Stdlib only.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from wt import paths
from wt.leads import ledger
from wt.sources._base.listing import write_listing
from wt.sources._base.rawcache import EgressBlocked, PacedClient, SchemaMismatch
from wt.sources._base.searchlog import SearchLog
from wt.sources.omb import sf133, sf133_ratio

SOURCE = "omb-sf133"
SCREEN = "appropriation_ratio"
PORTAL = "https://portal.max.gov/portal/document/SF133/Budget/"
_HREF = re.compile(r"""href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I)
_SAFE_NAME = re.compile(r"[A-Za-z0-9_.\-]+\.xlsx", re.I)


def index_url(fy) -> str:
    """The MAX portal page that lists one workbook per agency volume for a fiscal year."""
    return (PORTAL + "FY%%20%s%%20-%%20SF%%20133%%20Reports%%20on%%20Budget%%20Execution%%20and%%20"
            "Budgetary%%20Resources.html" % int(fy))


def xlsx_links(page: str, base_url: str):
    """Every ``.xlsx`` link on the page, once each, as an absolute URL in page order, and only on the
    index page's own host over https: the page is fetched content, so a link that points anywhere else
    is data to read, never a request this runner makes. ``off_host_links`` returns what was skipped, for the digest."""
    return _links(page, base_url)[0]


def off_host_links(page: str, base_url: str):
    return _links(page, base_url)[1]


def _links(page, base_url):
    base = urlsplit(base_url)
    out, skipped, seen = [], [], set()
    for m in _HREF.finditer(page):
        href = html.unescape(next(g for g in m.groups() if g is not None)).strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        url = urljoin(base_url, href)
        parts = urlsplit(url)
        if not parts.path.lower().endswith(".xlsx"):
            continue
        if url in seen:
            continue
        seen.add(url)
        same_host = bool(parts.hostname) and parts.hostname.lower() == str(base.hostname).lower()
        if parts.scheme != "https" or not same_host:
            skipped.append(url)
            continue
        out.append(url)
    return out, skipped


def _file_name(url: str, taken) -> str:
    """The workbook's own file name from its URL, kept inside the held folder. A name is kept when it is
    letters, digits and the marks ``.``, ``_`` and ``-`` ending in ``.xlsx``; any other name becomes
    ``workbook-<sha12 of the URL>.xlsx``, so a path separator in either direction, or a dot-file, never
    reaches the disk. A second URL with the
    same name gets a numbered suffix."""
    name = unquote(urlsplit(url).path).rsplit("/", 1)[-1]
    if not _SAFE_NAME.fullmatch(name) or name.startswith("."):
        name = "workbook-%s.xlsx" % hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    stem, _, ext = name.rpartition(".")
    n, candidate = 1, name
    while candidate in taken:
        n += 1
        candidate = "%s-%d.%s" % (stem, n, ext)
    taken.add(candidate)
    return candidate


def pull(client: PacedClient, url: str, held_dir, out_dir, today=None):
    """Hold the index page and every workbook it links; write the listing and the search log.
    Returns ``(listing_rows, held_workbook_paths)``. A page with no workbook link raises
    SchemaMismatch after the page is saved, so the stop can be read; an egress block propagates."""
    today = today or date.today().isoformat()
    held, out = Path(held_dir), Path(out_dir)
    held.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    log = SearchLog(out / "search_log.csv")
    page_bytes = client.get_bytes(url)
    (held / "index.html").write_bytes(page_bytes)
    page = page_bytes.decode("utf-8", errors="replace")
    links, skipped = _links(page, url)
    log.record(SOURCE, url, n_results=len(links), reviewed=[("index.html", "the full document")],
               note="the FY index page, held as index.html; %d workbook link(s) on this host%s" % (
                   len(links), ("; %d off-host link(s) not followed: %s" % (len(skipped), " ".join(skipped)))
                   if skipped else ""), ts=today)
    if not links:
        raise SchemaMismatch("%s links no .xlsx workbook (held as %s); a login wall or a script-rendered "
                             "page: download the volumes at a browser and run --xlsx-dir" % (url, held / "index.html"))
    print("INDEX %s: %d workbook link(s) on this host%s; holding each under %s" % (
        url, len(links), ("; %d off-host link(s) not followed" % len(skipped)) if skipped else "", held), flush=True)
    listing, kept, taken = [], [], set()
    for i, link in enumerate(links, start=1):
        data = client.get_bytes(link)
        name = _file_name(link, taken)
        path = held / name
        if path.resolve().parent != held.resolve():
            raise SchemaMismatch("refused to write %s outside %s" % (name, held))
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        listing.append({"name": name, "url": link, "bytes": str(len(data)), "sha256": digest, "date": "",
                        "type": "xlsx", "container": url})
        log.record(SOURCE, link, verdict="ok", n_results=1, reviewed=[(name, "the full document")],
                   note="held as %s; %d bytes; sha256 %s" % (name, len(data), digest[:12]), ts=today)
        kept.append(path)
        print("HELD %d/%d %s: %d bytes, sha256 %s" % (i, len(links), name, len(data), digest[:12]), flush=True)
    write_listing(held / ("listing_%s.csv" % today), listing)
    return listing, kept


def _dollars(cell: str) -> str:
    try:
        v = float(cell)
    except (TypeError, ValueError):
        return cell
    return "$%s" % ("{:,.0f}".format(v) if v == int(v) else "{:,.2f}".format(v))


def _boring(lead: dict) -> str:
    """The boring explanation, written before the story (the newsroom's third gate), from the two
    flags the hunt puts on the row."""
    if lead.get("symbol_group") == "revolving" or lead.get("name_flag") == "yes":
        return ("A revolving or working-capital fund is built to run on collections from the accounts it "
                "serves, so a high ratio is its design, not a finding (symbol group %s; title flag %s). It "
                "dies only if the apportionment's funds-provided-by field names a payer outside the fund's "
                "stated customers." % (lead.get("symbol_group"), lead.get("name_flag")))
    if lead.get("symbol_group") in ("trust", "special", "deposit"):
        return ("A %s fund takes its receipts under its own statute, so collections above the appropriation "
                "are ordinary for it; the boring reading dies only if the receipts' source is not the one the "
                "statute names." % lead.get("symbol_group"))
    return ("A general-fund account paid under an interagency or reimbursable agreement for work it does for "
            "another account, or a supplemental the account was opened for: routine when the payer's "
            "apportionment names this account's purpose. The boring reading dies if the funds-provided-by "
            "field on the payers' apportionments does not, or the payments have no agreement behind them.")


def proposed_leads(leads, run_id: str, today: str):
    """Lead-ledger-shaped ``surface`` rows for the editor, one per shortlist row, validated against
    ``wt.leads.ledger`` before they are staged. ``row_id`` is a placeholder sequence: ``ledger.append``
    assigns the real one when the maintainer appends a survivor. Never appended here."""
    rows = []
    for i, r in enumerate(leads, start=1):
        acct, title = r["account"], r.get("title", "")
        month = (r.get("month") or "").replace("cum_", "")
        story = ("Account %s (%s) reports spending authority from offsetting collections of %s against an "
                 "appropriation of %s at its latest posted month (%s), %s times the appropriation; %s of it "
                 "is cash collected. The figures are SF133 lines %s over %s, summed over %s period(s) of "
                 "availability, from the workbook(s) %s." % (
                     acct, title, _dollars(r["collections_total"]), _dollars(r["appropriation"]), month,
                     r["ratio"], _dollars(r["collected"]), "/".join(sf133_ratio.LINES["collections_total"][:2]),
                     "/".join(sf133_ratio.LINES["appropriation"][:2]), r.get("n_tafs", "?"), r.get("workbooks", "")))
        claim = ("In the %s SF133 posting, account %s's offsetting collections run %s times its appropriation; "
                 "false if the apportionment's funds-provided-by field shows the collections are the fund's "
                 "ordinary operating receipts or a supplemental the account was opened for." % (month, acct, r["ratio"]))
        probe = ("wt.sources.omb.run_sf133 %s; ratio.csv rank %s; query_json %s; workbooks %s" % (
            SCREEN, r.get("rank", "?"), r.get("query_json", ""), r.get("workbooks", "")))
        scout = ("ratio %s (collections %s over appropriation %s; cash-collected ratio %s), unverified" % (
            r["ratio"], _dollars(r["collections_total"]), _dollars(r["appropriation"]), r.get("ratio_collected", "")))
        notes = ("kill check: symbol group %s, title flag %s; why: %s. First record: the account's apportionment "
                 "on OpenOMB (GOVM-12), funds-provided-by field. Staged by run_sf133 %s; row_id is a placeholder; "
                 "the maintainer appends a survivor with wt.leads.ledger.append." % (
                     r.get("symbol_group"), r.get("name_flag"), r.get("why", ""), today))
        rows.append({"row_id": str(i), "ts": today, "lead_id": "sf133-ratio-%s" % acct.lower(),
                     "action": "surface", "actor": "agent-auto", "review_state": "unreviewed",
                     "reviewed_by": "", "reviewed_at": "", "overturns": "", "screen": SCREEN,
                     "run_id": run_id, "story": story, "claim": claim, "probe": probe,
                     "scout_number": scout, "boring_explanation": _boring(r), "reason": "", "case": "",
                     "notes": notes})
    problems = ledger.validate(list(ledger.FIELDS), rows)
    if problems:
        raise ValueError("proposed leads do not fit the ledger: " + "; ".join(problems))
    return rows


def _write_rows(path, rows, cols):
    import csv
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _manifest(out: Path):
    man = ["%s  %s" % (hashlib.sha256(p.read_bytes()).hexdigest(), p.name)
           for p in sorted(out.iterdir()) if p.is_file() and p.name != "MANIFEST.sha256"]
    (out / "MANIFEST.sha256").write_text("\n".join(man) + "\n", encoding="utf-8", newline="\n")


def _stop(out: Path, kind: str, message: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    text = ("# SF133 appropriation-ratio run\n\n**%s.** %s\n\nRecorded, not routed around "
            "(rawcache). Nothing below this line was produced.\n" % (kind, message))
    (out / "RUN_DIGEST.md").write_text(text, encoding="utf-8", newline="\n")
    print("%s: %s" % (kind, message))


def hunt(workbooks, out: Path, a, today: str, pulled=None):
    """Extract the held workbooks, run the hunt with the probe, stage the proposed leads, finish the
    digest and the manifest. Returns the exit code. A workbook without the "TAFS detail" sheet is not a
    monthly volume (the FY index page also links summary reports with one sheet; the first live run,
    2026-10-04, held 47 files of which 29 were volumes): it is skipped and named in the digest with its
    sheets, never read. A set with no volume at all raises, and so does a part carrying a declaration."""
    rows, read, skipped = [], [], []
    for wb in workbooks:
        sheets = sf133.xlsx_sheet_names(wb)
        if sf133.SHEET not in sheets:
            skipped.append((Path(wb).name, ", ".join(s or "?" for s in sheets)))
            print("SKIP %s: no %r sheet (sheets: %s); not a TAFS-detail volume" % (
                Path(wb).name, sf133.SHEET, skipped[-1][1]), flush=True)
            continue
        got = sf133.extract_workbook(wb)
        print("EXTRACT %s: %d line rows" % (Path(wb).name, len(got)), flush=True)
        rows.extend(got)
        read.append(wb)
    if not read:
        raise ValueError("none of the %d workbook(s) carries a %r sheet; nothing was read (%s)" % (
            len(workbooks), sf133.SHEET, "; ".join("%s: %s" % s for s in skipped)))
    sf133.write_extract(out / "extract.csv", rows)
    leads, no_approp, misses = sf133_ratio.run(rows, out, min_ratio=a.min_ratio, min_collections=a.min_collections,
                                               k=a.k, expect=a.expect, expect_top=a.expect_top)
    run_id = "%s@%s" % (out.name, today)
    proposed = proposed_leads(leads, run_id, today)
    _write_rows(out / "proposed_leads.csv", proposed, list(ledger.FIELDS))
    lines = ["## The run (wt.sources.omb.run_sf133, %s)" % today, "",
             "- workbooks read: %d of %d held (%s)" % (len(read), len(workbooks),
                                                       "pulled through the house transport; see search_log.csv "
                                                       "and the listing beside the held files" if pulled is not None
                                                       else "from --xlsx-dir, downloaded at a browser; no search log"),
             "- skipped, no %r sheet (summary reports, not volumes; nothing read from them): %s" % (
                 sf133.SHEET, "; ".join("%s (sheets: %s)" % s for s in skipped) or "none"),
             "- extract rows: %d; accounts: %d" % (len(rows), len(sf133_ratio.accounts(rows))),
             "- proposed_leads.csv: %d ledger-shaped surface row(s) for the editor (actor agent-auto, unreviewed); "
             "none appended to inputs/leads/lead_ledger.csv, by design" % len(proposed),
             "- stop-line: everything under this folder is staging; no canon, no ledger write, no claim", ""]
    if pulled is not None:
        lines.insert(3, "- held: %s" % "; ".join("%s (%s bytes, sha256 %s)" % (r["name"], r["bytes"], r["sha256"][:12])
                                                 for r in pulled))
    with open(out / "RUN_DIGEST.md", "a", encoding="utf-8", newline="\n") as fh:
        fh.write("\n" + "\n".join(lines) + "\n")
    _manifest(out)
    print("accounts: %d  leads: %d  no-appropriation: %d  proposed: %d  (volumes read %d, skipped %d)  -> %s" % (
        len(sf133_ratio.accounts(rows)), len(leads), len(no_approp), len(proposed), len(read), len(skipped), out))
    if misses:
        print("PROBE-MISS: %s not in the top %d; the run is VOID" % (", ".join(misses), a.expect_top))
        return 2
    for acct in a.expect:
        print("known answer %s: HIT" % acct)
    return 0


def main(argv=None, client: PacedClient = None, today=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pull", action="store_true", help="fetch the FY index page and every workbook it links")
    ap.add_argument("--url", default=None, help="the index page (default: the FY page on the MAX portal)")
    ap.add_argument("--fy", type=int, default=2026)
    ap.add_argument("--held", default=None, help="where the workbooks are held (default work/sf133/FY<fy>)")
    ap.add_argument("--xlsx-dir", default=None, help="hunt a folder of workbooks already downloaded; no pull")
    ap.add_argument("--out", default=None, help="the run folder (default work/sf133_ratio/FY<fy>-<today>)")
    ap.add_argument("--min-ratio", type=float, default=2.0)
    ap.add_argument("--min-collections", type=float, default=1_000_000.0)
    ap.add_argument("--k", type=int, default=50)
    ap.add_argument("--expect", action="append", default=[], metavar="ACCOUNT",
                    help="a planted known answer (agency-account, as 11-0000); a miss voids the run (exit 2)")
    ap.add_argument("--expect-top", type=int, default=10)
    a = ap.parse_args(argv)
    if bool(a.pull) == bool(a.xlsx_dir):
        ap.error("give --pull or --xlsx-dir, not both and not neither")
    today = today or date.today().isoformat()
    out = Path(a.out) if a.out else paths.WORK / "sf133_ratio" / ("FY%d-%s" % (a.fy, today))
    out.mkdir(parents=True, exist_ok=True)
    if a.xlsx_dir:
        folder = Path(a.xlsx_dir)
        workbooks = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".xlsx")
        if not workbooks:
            _stop(out, "SHAPE-STOP", "%s holds no .xlsx workbook" % folder)
            return 2
        try:
            return hunt(workbooks, out, a, today)
        except ValueError as e:
            _stop(out, "SHAPE-STOP", str(e))
            return 2
    url = a.url or index_url(a.fy)
    held = Path(a.held) if a.held else paths.WORK / "sf133" / ("FY%d" % a.fy)
    client = client or PacedClient()
    try:
        listing, workbooks = pull(client, url, held, out, today=today)
    except EgressBlocked as e:
        _stop(out, "EGRESS-STOP", "the host %s refused or was refused (%s); one request made, no retry. Add the "
                                  "host to the environment's network allow-list, or download the volumes at a "
                                  "browser and run --xlsx-dir." % (urlsplit(url).hostname, e))
        return 3
    except SchemaMismatch as e:
        _stop(out, "SHAPE-STOP", str(e))
        return 2
    except RuntimeError as e:
        _stop(out, "FETCH-STOP", "%s; the files held so far are under %s" % (e, held))
        return 2
    print("PULL %s: %d workbook(s) held under %s; listing_%s.csv written" % (url, len(workbooks), held, today))
    try:
        return hunt(workbooks, out, a, today, pulled=listing)
    except ValueError as e:
        _stop(out, "SHAPE-STOP", str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
