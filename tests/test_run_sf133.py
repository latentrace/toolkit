"""Canaries for wt.sources.omb.run_sf133: the keyboard runner that pulls
the FY volumes from OMB's portal through the house transport, extracts them, runs the appropriation
ratio hunt with its known-answer probe and stages the shortlist with proposed lead-ledger rows. The
transport is injected, so nothing here touches the network; the workbooks are hand-built Office Open
XML. the frozen-fixture rule: no canon."""
import csv
import pathlib
import zipfile

import pytest

from wt.leads import ledger
from wt.sources._base import rawcache as rc
from wt.sources.omb import run_sf133 as rs

ROOT = pathlib.Path(__file__).resolve().parents[1]
M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
INDEX = ("https://portal.max.gov/portal/document/SF133/Budget/"
         "FY%202026%20-%20SF%20133%20Reports%20on%20Budget%20Execution%20and%20Budgetary%20Resources.html")


def _xlsx_bytes(account, tafs, lines, sheet_name="TAFS detail"):
    """A TAFS-detail workbook as bytes: one account header, one TAFS label, then (line_no, d_s, desc,
    eleven monthly values) rows written as inline strings and numbers. ``sheet_name`` names the one sheet, so
    a summary report (one "Sheet1") can be built from the same parts."""
    rows = ['<row r="1"><c r="B1" t="inlineStr"><is><t>%s</t></is></c></row>' % account,
            '<row r="2"><c r="E2" t="inlineStr"><is><t>%s</t></is></c></row>' % tafs]
    cols = "KLMNOPQRSTU"
    for i, (ln, ds, desc, vals) in enumerate(lines, start=3):
        cells = ['<c r="H%d"><v>%s</v></c>' % (i, ln), '<c r="I%d" t="inlineStr"><is><t>%s</t></is></c>' % (i, ds),
                 '<c r="J%d" t="inlineStr"><is><t>%s</t></is></c>' % (i, desc)]
        cells += ['<c r="%s%d"><v>%s</v></c>' % (cols[k], i, v) for k, v in enumerate(vals) if v is not None]
        rows.append('<row r="%d">%s</row>' % (i, "".join(cells)))
    sheet = '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (M, "".join(rows))
    wb = ('<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="%s" xmlns:r="%s"><sheets>'
          '<sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>' % (M, R, sheet_name))
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>')
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


def _flat(n, months=9):
    return [n] * months + [None, None]


EXAMPLE_WORKBOOK = _xlsx_bytes("980-10-0100   Grand Hall Repair and Restoration",
                       "98-0100 /X - Grand Hall Repair and Restoration",
                       [("1100", "D", "BA: Disc: Appropriation", _flat(1930000)),
                        ("1160", "S", "BA: Disc: Appropriation (total)", _flat(1930000)),
                        ("1700", "D", "BA: Disc: Spending auth: Collected", [0, 0, 0, 0, 0, 0, 0, 236000000, 261000000, None, None]),
                        ("1750", "S", "BA: Disc: Spending auth: Total", [0, 0, 0, 0, 0, 0, 0, 236000000, 271000000, None, None]),
                        ("1910", "S", "Total budgetary resources (disc. and mand.)", _flat(1930000)),
                        ("2190", "S", "New obligations and upward adjustments (total)", _flat(870000))])
PLAIN = _xlsx_bytes("980-50-0052   Salaries and Expenses", "98-0052 /X - Salaries and Expenses",
                    [("1100", "D", "BA: Disc: Appropriation", _flat(100000000)),
                     ("1160", "S", "BA: Disc: Appropriation (total)", _flat(100000000)),
                     ("1700", "D", "BA: Disc: Spending auth: Collected", _flat(3000000)),
                     ("1750", "S", "BA: Disc: Spending auth: Total", _flat(3000000))])
SUMMARY = _xlsx_bytes("Summary", "n/a", [("1", "S", "Total outlays", _flat(1))], sheet_name="Sheet1")
HTML = ('<html><body><h1>FY 2026 SF 133</h1>'
        '<a href="/portal/document/SF133/Budget/FY2026/FY2026_EOP.xlsx">EOP</a> '
        '<a href="https://portal.max.gov/portal/document/SF133/Budget/FY2026/FY2026_DHS.XLSX">DHS</a> '
        '<a href="/portal/document/SF133/Budget/FY2026/FY2026_EOP.xlsx">EOP again</a> '
        '<a href="/portal/document/SF133/Budget/notes.pdf">notes</a></body></html>')
BODIES = {"https://portal.max.gov/portal/document/SF133/Budget/FY2026/FY2026_EOP.xlsx": EXAMPLE_WORKBOOK,
          "https://portal.max.gov/portal/document/SF133/Budget/FY2026/FY2026_DHS.XLSX": PLAIN}


def _fake_fetch(url, timeout, method="GET", body=None, headers=None):
    if url == INDEX:
        return 200, HTML.encode("utf-8")
    if url in BODIES:
        return 200, BODIES[url]
    return 404, b""


def _client(fetch=_fake_fetch):
    return rc.PacedClient(fetch=fetch, min_interval=0, sleep=lambda s: None)


def test_the_index_page_yields_each_workbook_link_once_as_an_absolute_url():
    links = rs.xlsx_links(HTML, INDEX)
    assert links == ["https://portal.max.gov/portal/document/SF133/Budget/FY2026/FY2026_EOP.xlsx",
                     "https://portal.max.gov/portal/document/SF133/Budget/FY2026/FY2026_DHS.XLSX"]
    assert rs.index_url(2026) == INDEX and "FY%202025" in rs.index_url(2025)


def test_a_pull_holds_each_volume_with_a_listing_and_a_search_log_row(tmp_path, capsys):
    held = tmp_path / "held"
    out = tmp_path / "run"
    listing, rows = rs.pull(_client(), INDEX, held, out, today="2026-10-05")
    shown = capsys.readouterr().out.splitlines()
    assert shown[0].startswith("INDEX ") and "2 workbook link(s)" in shown[0]
    assert shown[1].startswith("HELD 1/2 FY2026_EOP.xlsx:") and shown[2].startswith("HELD 2/2 FY2026_DHS.XLSX:")
    assert sorted(p.name for p in held.iterdir()) == ["FY2026_DHS.XLSX", "FY2026_EOP.xlsx", "index.html", "listing_2026-10-05.csv"]
    assert [r["name"] for r in listing] == ["FY2026_EOP.xlsx", "FY2026_DHS.XLSX"]
    assert all(len(r["sha256"]) == 64 and int(r["bytes"]) > 0 for r in listing)
    assert (held / "listing_2026-10-05.csv").exists()
    with open(out / "search_log.csv", encoding="utf-8", newline="") as fh:
        log = list(csv.DictReader(fh))
    assert len(log) == 3 and log[0]["source"] == "omb-sf133" and all(r["verdict"] == "ok" for r in log)


def test_an_egress_block_is_a_recorded_stop_and_never_a_retry(tmp_path):
    calls = []

    def blocked(url, timeout, method="GET", body=None, headers=None):
        calls.append(url)
        raise rc.EgressBlocked("tunnel/policy block on %s (403)" % url)

    code = rs.main(["--pull", "--out", str(tmp_path / "run"), "--held", str(tmp_path / "held"),
                    "--fy", "2026", "--expect", "98-0100"], client=_client(blocked))
    assert code == 3 and calls == [INDEX]
    digest = (tmp_path / "run" / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "EGRESS-STOP" in digest and "portal.max.gov" in digest


def test_an_index_without_workbook_links_is_a_shape_stop_with_the_page_saved(tmp_path):
    def nolinks(url, timeout, method="GET", body=None, headers=None):
        return 200, b"<html><body>Please sign in</body></html>"

    code = rs.main(["--pull", "--out", str(tmp_path / "run"), "--held", str(tmp_path / "held")], client=_client(nolinks))
    assert code == 2
    assert (tmp_path / "held" / "index.html").read_text(encoding="utf-8").startswith("<html>")
    assert "SHAPE-STOP" in (tmp_path / "run" / "RUN_DIGEST.md").read_text(encoding="utf-8")


def test_the_keyboard_run_pulls_hunts_and_stages_ledger_shaped_leads(tmp_path):
    out = tmp_path / "run"
    code = rs.main(["--pull", "--out", str(out), "--held", str(tmp_path / "held"), "--fy", "2026",
                    "--expect", "98-0100"], client=_client(), today="2026-10-05")
    assert code == 0
    with open(out / "ratio.csv", encoding="utf-8", newline="") as fh:
        leads = list(csv.DictReader(fh))
    assert leads and leads[0]["account"] == "98-0100" and float(leads[0]["ratio"]) > 100
    assert "98-0052" not in {r["account"] for r in leads}
    assert (out / "extract.csv").exists() and "HIT" in (out / "RUN_DIGEST.md").read_text(encoding="utf-8")
    with open(out / "proposed_leads.csv", encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        header, prop = rd.fieldnames, list(rd)
    assert header == ledger.FIELDS and len(prop) == 1
    assert ledger.validate(header, prop) == []
    row = prop[0]
    assert row["lead_id"] == "sf133-ratio-98-0100" and row["action"] == "surface" and row["actor"] == "agent-auto"
    assert row["review_state"] == "unreviewed" and "340" in row["scout_number"] or "140" in row["scout_number"]
    assert row["boring_explanation"] and row["claim"] and row["probe"]


def test_already_downloaded_volumes_are_hunted_without_a_pull(tmp_path, capsys):
    d = tmp_path / "FY2026"
    d.mkdir()
    (d / "a.xlsx").write_bytes(EXAMPLE_WORKBOOK)
    (d / "b.xlsx").write_bytes(PLAIN)
    (d / "Rpt_SS_Cab_Leg_Judicial_2026.xlsx").write_bytes(SUMMARY)
    out = tmp_path / "run"
    code = rs.main(["--xlsx-dir", str(d), "--out", str(out), "--expect", "98-0100"], client=_client())
    assert code == 0 and (out / "ratio.csv").exists() and not (out / "search_log.csv").exists()
    digest = (out / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "workbooks read: 2 of 3 held" in digest and "Rpt_SS_Cab_Leg_Judicial_2026.xlsx (sheets: Sheet1)" in digest
    assert "SKIP Rpt_SS_Cab_Leg_Judicial_2026.xlsx: no 'TAFS detail' sheet" in capsys.readouterr().out
    code = rs.main(["--xlsx-dir", str(d), "--out", str(tmp_path / "run2"), "--expect", "98-0052"], client=_client())
    assert code == 2


def test_a_folder_with_no_volume_at_all_is_a_shape_stop(tmp_path):
    d = tmp_path / "FY2026"
    d.mkdir()
    (d / "Rpt_SS_Cab_Leg_Judicial_2026.xlsx").write_bytes(SUMMARY)
    code = rs.main(["--xlsx-dir", str(d), "--out", str(tmp_path / "run")], client=_client())
    digest = (tmp_path / "run" / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert code == 2 and "SHAPE-STOP" in digest and "none of the 1 workbook(s)" in digest


def test_a_link_off_the_index_host_or_off_https_is_recorded_and_never_followed(tmp_path):
    page = HTML.replace("</body>", '<a href="https://evil.example/x.xlsx">x</a> '
                                   '<a href="http://portal.max.gov/portal/document/SF133/Budget/FY2026/plain.xlsx">p</a></body>')
    assert rs.xlsx_links(page, INDEX) == rs.xlsx_links(HTML, INDEX)
    assert rs.off_host_links(page, INDEX) == ["https://evil.example/x.xlsx",
                                              "http://portal.max.gov/portal/document/SF133/Budget/FY2026/plain.xlsx"]
    calls = []

    def fetch(url, timeout, method="GET", body=None, headers=None):
        calls.append(url)
        if url == INDEX:
            return 200, page.encode("utf-8")
        return (200, BODIES[url]) if url in BODIES else (404, b"")

    rs.pull(_client(fetch), INDEX, tmp_path / "held", tmp_path / "run", today="2026-10-05")
    assert "https://evil.example/x.xlsx" not in calls and not any(u.startswith("http:") for u in calls)
    with open(tmp_path / "run" / "search_log.csv", encoding="utf-8", newline="") as fh:
        first = next(csv.DictReader(fh))
    assert "2 off-host link(s) not followed" in first["note"] and "evil.example" in first["note"]


def test_a_hostile_file_name_in_a_link_never_leaves_the_held_folder(tmp_path):
    bad = "https://portal.max.gov/portal/document/SF133/Budget/FY2026/..%5C..%5Cowned.xlsx"
    dot = "https://portal.max.gov/portal/document/SF133/Budget/.hidden.xlsx"
    page = ('<html><body><a href="%s">a</a> <a href="%s">b</a> '
            '<a href="/portal/document/SF133/Budget/FY2026/FY2026_EOP.xlsx">c</a></body></html>' % (bad, dot))

    def fetch(url, timeout, method="GET", body=None, headers=None):
        if url == INDEX:
            return 200, page.encode("utf-8")
        return 200, BODIES.get(url, PLAIN)

    held = tmp_path / "held"
    listing, kept = rs.pull(_client(fetch), INDEX, held, tmp_path / "run", today="2026-10-05")
    names = sorted(p.name for p in kept)
    assert all(p.resolve().parent == held.resolve() for p in kept) and len(kept) == 3
    assert "FY2026_EOP.xlsx" in names and all(n.startswith("workbook-") for n in names if n != "FY2026_EOP.xlsx")
    assert not (tmp_path / "owned.xlsx").exists() and not (tmp_path / "held" / "..").is_file()
    assert rs._file_name("https://portal.max.gov/a/b.xlsx", {"b.xlsx"}) == "b-2.xlsx"
