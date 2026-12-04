"""Canaries for wt.sources.omb: the appropriation-ratio hunt, "the
account that outgrows its appropriation" in the pattern library, run over the SF133 budget-execution
lines as the OMB workbooks carry them. The fixture under tests/fixtures/sf133_ratio/ is hand-made and
fictional (Treasury agency 99 does not exist). the frozen-fixture rule: no canon, no network."""
import csv
import json
import pathlib

import pytest

from wt.sources.omb import sf133, sf133_ratio as sr

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "sf133_ratio" / "extract.csv"


@pytest.fixture(scope="module")
def rows():
    return sf133.read_extract(FIX)


def _by(leads):
    return {r["account"]: r for r in leads}


def test_the_fund_group_is_read_from_the_account_symbol():
    assert sf133.fund_group("0100") == "general"
    assert sf133.fund_group("4321") == "revolving"
    assert sf133.fund_group("4501") == "revolving"
    assert sf133.fund_group("5123") == "special"
    assert sf133.fund_group("8044") == "trust"
    assert sf133.fund_group("8420") == "trust"
    assert sf133.fund_group("zzzz") == "other"


def test_the_extract_reader_refuses_a_file_without_the_sf133_columns(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line_no"):
        sf133.read_extract(p)


def test_accounts_are_keyed_by_tafs_account_and_summed_over_their_periods(rows):
    accts = sr.accounts(rows)
    gh = accts["99-0101"]
    assert gh["title"] == "Grand Hall Repair" and gh["n_tafs"] == 2 and gh["month"] == "cum_Jul"
    assert gh["appropriation"] == 2_000_000
    # the no-year component's 260,000,000 plus the annual component's 50,000,000
    assert gh["collections_total"] == 310_000_000 and gh["collected"] == 300_000_000
    assert gh["anticipated"] == 10_000_000 and gh["obligations"] == 67_000_000


def test_a_reclassified_collection_is_counted_once_at_the_account_month(rows):
    """The 25/29 component moved its collections from the discretionary line (through June) to the
    mandatory line (July). Read at the account's latest month, the discretionary line is zero and the
    mandatory line carries the sum, so the 148,500,000 is counted once."""
    c = sr.accounts(rows)["99-0505"]
    assert c["month"] == "cum_Jul" and c["collections_total"] == 148_500_000 and c["collected"] == 148_500_000


def test_the_ratio_ranks_the_account_that_outgrew_its_appropriation_first(rows):
    leads, no_approp = sr.ratio_hunt(rows)
    got = _by(leads)
    assert [r["account"] for r in leads][:2] == ["99-0101", "99-0505"]
    assert got["99-0101"]["rank"] == "1" and float(got["99-0101"]["ratio"]) == 155.0
    assert float(got["99-0505"]["ratio"]) == 148.5
    # ordinary salaries account: collections at 3 percent of its appropriation, never a lead
    assert "99-0202" not in got
    # under the collections floor even at a ratio of nine
    assert "99-0404" not in got
    # a trust fund fed by its own receipts ranks and is flagged for the kill check
    assert got["99-8044"]["symbol_group"] == "trust" and float(got["99-8044"]["ratio"]) == 3.0
    # anticipated-only collections rank on the total and say so
    g = got["99-0303"]
    assert float(g["ratio"]) == 40.0 and float(g["ratio_collected"]) == 0.0 and "anticipated" in g["why"]
    # the revolving fund has no appropriation at all, so it sits in its own table, flagged twice
    assert [r["account"] for r in no_approp] == ["99-4321"]
    assert no_approp[0]["symbol_group"] == "revolving" and no_approp[0]["name_flag"] == "yes"
    for r in leads + no_approp:
        q = json.loads(r["query_json"])
        assert q["hunt"] == "appropriation_ratio" and q["lines"]["appropriation"] == ["1160", "1260", "1100", "1200"]


def test_the_floors_and_the_cut_can_be_moved(rows):
    leads, _ = sr.ratio_hunt(rows, min_ratio=100.0)
    assert [r["account"] for r in leads] == ["99-0101", "99-0505"]
    leads, _ = sr.ratio_hunt(rows, min_collections=0, min_ratio=2.0)
    assert "99-0404" in _by(leads)


def test_cli_writes_the_tables_a_digest_and_a_manifest(tmp_path):
    out = tmp_path / "run"
    assert sr.main(["--extract", str(FIX), "--out", str(out), "--expect", "99-0101"]) == 0
    names = {p.name for p in out.iterdir()}
    assert {"ratio.csv", "no_appropriation.csv", "RUN_DIGEST.md", "MANIFEST.sha256"} <= names
    with open(out / "ratio.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["account"] == "99-0101" and list(rows[0]) == sr.COLUMNS
    digest = (out / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "LEAD" in digest and "HIT" in digest and "revolving" in digest


def test_a_missed_known_answer_voids_the_run(tmp_path):
    out = tmp_path / "run"
    assert sr.main(["--extract", str(FIX), "--out", str(out), "--expect", "99-0202"]) == 2
    assert "PROBE-MISS" in (out / "RUN_DIGEST.md").read_text(encoding="utf-8")


def _tiny_xlsx(path, sheet_name="TAFS detail"):
    """A minimal Office Open XML workbook written with the standard library: a cover sheet and the
    TAFS detail sheet with one account header, one TAFS label and two line rows, mixing shared
    strings, inline strings, integers and a decimal."""
    import zipfile
    M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    shared = ["100-10-0100   Grand Hall Repair and Restoration",
              "98-0100 /X - Grand Hall Repair and Restoration", "D", "1700"]
    def s(i):
        return '<c r="%s" t="s"><v>%d</v></c>'
    sheet = ['<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="%s"><sheetData>' % M,
             '<row r="1"><c r="B1" t="s"><v>0</v></c></row>',
             '<row r="2"><c r="E2" t="s"><v>1</v></c></row>',
             '<row r="3"><c r="H3"><v>1100</v></c><c r="I3" t="s"><v>2</v></c>'
             '<c r="J3" t="inlineStr"><is><t>BA: Disc: Appropriation</t></is></c>'
             + "".join('<c r="%s3"><v>1930000</v></c>' % col for col in "KLMNOPQRS") + '</row>',
             '<row r="4"><c r="H4" t="s"><v>3</v></c><c r="I4" t="s"><v>2</v></c>'
             '<c r="J4" t="inlineStr"><is><t>BA: Disc: Spending auth: Collected</t></is></c>'
             '<c r="R4"><v>236000000</v></c><c r="S4"><v>261000000.5</v></c></row>',
             '<row r="5"><c r="J5" t="inlineStr"><is><t>a note row</t></is></c></row>',
             '</sheetData></worksheet>']
    sst = ('<?xml version="1.0" encoding="UTF-8"?><sst xmlns="%s" count="4" uniqueCount="4">' % M
           + "".join("<si><t>%s</t></si>" % x for x in shared) + "</sst>")
    wb = ('<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="%s" xmlns:r="%s"><sheets>'
          '<sheet name="Cover" sheetId="1" r:id="rId1"/><sheet name="%s" sheetId="2" r:id="rId2"/>'
          '</sheets></workbook>' % (M, R, sheet_name))
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="x" Target="/xl/worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="x" Target="sharedStrings.xml"/></Relationships>')
    cover = '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="%s"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>SF 133</t></is></c></row></sheetData></worksheet>' % M
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/sharedStrings.xml", sst)
        z.writestr("xl/worksheets/sheet1.xml", cover)
        z.writestr("xl/worksheets/sheet2.xml", "".join(sheet))
    return path


def test_a_workbook_is_read_with_the_standard_library_alone(tmp_path):
    """The SF133 volumes are Office Open XML; the reader walks the zip's sheet XML itself (shared
    strings, inline strings, numbers, sparse rows), so neither the lane nor the keyboard needs
    openpyxl. The known answer: the two line rows of the example account come back in the extract
    shape with their account header and TAFS label carried down."""
    wb = _tiny_xlsx(tmp_path / "FY2026_EOP.xlsx")
    rows = sf133.extract_workbook(wb)
    assert [r["line_no"] for r in rows] == ["1100", "1700"]
    assert rows[0]["account"] == "100-10-0100 Grand Hall Repair and Restoration"
    assert rows[0]["tafs"] == "98-0100 /X - Grand Hall Repair and Restoration"
    assert rows[0]["cum_Nov"] == "1930000" and rows[0]["cum_Jul"] == "1930000" and rows[0]["cum_Aug"] == ""
    assert rows[1]["cum_Jun"] == "236000000" and rows[1]["cum_Jul"] == "261000000.5"
    assert rows[1]["d_s"] == "D" and rows[1]["line_desc"] == "BA: Disc: Spending auth: Collected"
    assert rows[0]["workbook"] == "FY2026_EOP"
    with pytest.raises(ValueError, match="TAFS detail"):
        sf133.extract_workbook(_tiny_xlsx(tmp_path / "other.xlsx", sheet_name="Summary"))


def test_a_workbook_part_carrying_a_dtd_is_refused_before_it_is_parsed(tmp_path):
    """A downloaded workbook is fetched content. Office Open XML parts carry
    no document type declaration, so one that does is refused on its bytes before any XML parser
    sees it, which closes the external-entity and entity-expansion routes without a dependency."""
    import zipfile
    wb = _tiny_xlsx(tmp_path / "hostile.xlsx")
    with zipfile.ZipFile(wb) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["xl/worksheets/sheet2.xml"] = (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
                                         + parts["xl/worksheets/sheet2.xml"].split(b"?>", 1)[1])
    bad = tmp_path / "hostile2.xlsx"
    with zipfile.ZipFile(bad, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    with pytest.raises(ValueError, match="DOCTYPE"):
        sf133.extract_workbook(bad)
    # the declaration pushed past any prefix a byte scan would read, behind a long comment: still refused
    deep = (b'<?xml version="1.0"?><!--' + b" " * 20000 + b'--><!DOCTYPE x [<!ENTITY a "aaaa">]>'
            + parts["xl/worksheets/sheet2.xml"].split(b"?>", 1)[1])
    parts["xl/worksheets/sheet2.xml"] = deep
    deeper = tmp_path / "hostile3.xlsx"
    with zipfile.ZipFile(deeper, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    with pytest.raises(ValueError, match="DOCTYPE"):
        sf133.extract_workbook(deeper)
    # a shared-strings part is covered too
    with zipfile.ZipFile(wb) as z2:
        parts = {n: z2.read(n) for n in z2.namelist()}
    parts["xl/sharedStrings.xml"] = (b'<?xml version="1.0"?><!DOCTYPE sst [<!ENTITY a "x">]>'
                                     + parts["xl/sharedStrings.xml"].split(b"?>", 1)[1])
    sst = tmp_path / "hostile4.xlsx"
    with zipfile.ZipFile(sst, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    with pytest.raises(ValueError, match="DOCTYPE"):
        sf133.extract_workbook(sst)


def test_the_workbook_walk_reads_the_tafs_detail_layout_without_openpyxl():
    """The extractor's row walk is a pure function over cell tuples, so the layout (account header in
    column B, the TAFS label in columns C to F, line number in H, D/S in I, description in J, eleven
    monthly cumulatives from K) is tested here; openpyxl only supplies the tuples on a local machine."""
    cells = [
        (None, "100-10-0100   Grand Hall Repair and Restoration", None, None, None, None, None, None, None, None),
        (None, None, None, None, "98-0100 /X - Grand Hall Repair and Restoration", None, None, None, None, None),
        (None, None, None, None, None, None, None, 1100, "D", "BA: Disc: Appropriation",
         1930000, 1930000, 1930000, 1930000, 1930000, 1930000, 1930000, 1930000, 1930000, None, None),
        (None, None, None, None, None, None, None, "1700", "D", "BA: Disc: Spending auth: Collected",
         0, 0, 0, 0, 0, 0, 0, 236000000, 261000000.0, None, None),
        (None, None, None, None, None, None, None, None, None, "a note row", None),
    ]
    rows = sf133.walk_tafs_detail(iter(cells), "FY2026 EOP (July posting)")
    assert len(rows) == 2 and list(rows[0]) == sf133.EXTRACT_COLUMNS
    assert rows[0]["tafs"] == "98-0100 /X - Grand Hall Repair and Restoration" and rows[0]["line_no"] == "1100"
    # an integer-valued float is written as the integer, so the extract reads like the keyboard tool's
    assert rows[1]["cum_Jul"] == "261000000" and rows[1]["cum_Aug"] == "" and rows[0]["workbook"].startswith("FY2026")
