"""tools/corpus_map/entities: identifiers found literally in held records, and the entity pages built on them.

Leg A (2026-10-28), the canary. Eight one-page records under tests/fixtures/corpus_map_entities/records carry
each identifier kind and the hard symbols: Turkish I-dot and dotless i in a company name beside its LEI, a
Cyrillic name with its OGRN, a decomposed accent, a zero-width joiner inside an LEI, a Chinese name with its
USCC (once in fullwidth digits), leading-zero CIK and UK company numbers, two courts on one page, and the
Louisiana register and URL forms the probe corpora print. expected_mentions.csv was written by hand from the
records, and the extractor is checked against it cell by cell. symbols_expected.csv and regex_probes.csv
record, by hand, what the engine's own text functions do to each symbol, so a change of Python or of its
Unicode tables shows here first. Non-ASCII characters in the expected files are written <U+XXXX>.

Leg B, the pages: the same records indexed by the corpus map and looked up in
nodes.csv, nineteen fictional rows in canon's columns. no live data: frozen fixtures, no canon."""
import csv
import re
import unicodedata
from pathlib import Path

import pytest

from tools import page_map as pm
from tools.corpus_map import __main__ as cli
from tools.corpus_map import entities as en
from tools.corpus_map import index as ix
from tools.corpus_map import query as qy

FIX = Path(__file__).parent / "fixtures" / "corpus_map_entities"
RECORDS = FIX / "records"
COLUMNS = ("record", "page", "line", "kind", "scheme", "status", "raw", "value", "note")
_ESC = re.compile(r"<U\+([0-9A-F]{4,6})>")


def _unesc(cell):
    return _ESC.sub(lambda m: chr(int(m.group(1), 16)), cell)


def _rows(name):
    with open(FIX / name, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _found():
    """(row dict, page text, mention) for every mention in every record, in record and offset order."""
    out = []
    for path in sorted(RECORDS.glob("*.txt")):
        for n, text in pm.load(path).pages:
            for m in en.extract(text):
                row = {"record": path.name, "page": str(n), "line": str(text.count("\n", 0, m.start) + 1),
                       "kind": m.kind, "scheme": m.scheme, "status": m.status, "raw": en.escape(m.raw),
                       "value": m.value, "note": m.note}
                out.append((row, text, m))
    return out


def test_the_fixture_still_carries_every_hard_symbol():
    text = "".join(p.read_text(encoding="utf-8") for p in sorted(RECORDS.glob("*.txt")))
    for cp, what in ((0x130, "Turkish dotted capital I"), (0x131, "Turkish dotless i"),
                     (0x200D, "zero-width joiner"), (0x41E, "Cyrillic O"), (0x6DF1, "a CJK ideograph"),
                     (0xFF19, "a fullwidth digit")):
        assert chr(cp) in text, "the fixture lost %s (U+%04X)" % (what, cp)
    # an editor that saves NFC would compose the accent and void the decomposed-accent case
    assert "e" + chr(0x301) in text and unicodedata.normalize("NFC", text) != text
    assert "0001234567" in text and "01234567" in text and "\nA related filing by the same issuer, CIK 1234567" in text


def test_the_extractor_matches_the_hand_written_file_cell_by_cell():
    expected = _rows("expected_mentions.csv")
    actual = [row for row, _, _ in _found()]
    diffs = []
    for i in range(max(len(expected), len(actual))):
        e = expected[i] if i < len(expected) else {}
        a = actual[i] if i < len(actual) else {}
        for col in COLUMNS:
            if e.get(col) != a.get(col):
                diffs.append("row %d %s: expected %r, got %r" % (i + 1, col, e.get(col), a.get(col)))
    assert not diffs, "%d cell(s) differ:\n%s" % (len(diffs), "\n".join(diffs))


def test_the_hand_written_file_agrees_with_the_records_it_was_written_from():
    # independent of the extractor: each expected raw is printed on the line the file gives it, so a red
    # cell above is the extractor's offset or reading, not a slip in the expected file
    for row in _rows("expected_mentions.csv"):
        pages = dict(pm.load(RECORDS / row["record"]).pages)
        line = pages[int(row["page"])].split("\n")[int(row["line"]) - 1]
        assert _unesc(row["raw"]) in line, row


@pytest.mark.parametrize("row", _rows("symbols_expected.csv"), ids=lambda r: r["id"])
def test_the_engines_text_functions_do_what_the_table_records(row):
    s = _unesc(row["input"])
    got = {"casefold": s.casefold()}
    for form in ("NFC", "NFD", "NFKC", "NFKD"):
        got[form.lower()] = unicodedata.normalize(form, s)
    diffs = ["%s: recorded %s, engine %s" % (k, row[k], en.escape(v))
             for k, v in got.items() if _unesc(row[k]) != v]
    assert not diffs, "\n".join(diffs)


@pytest.mark.parametrize("row", _rows("regex_probes.csv"), ids=lambda r: r["id"])
def test_the_regex_engine_does_what_the_probe_table_records(row):
    flags = 0
    for f in row["flags"]:
        flags |= {"I": re.IGNORECASE, "A": re.ASCII}[f]
    hit = re.search(row["pattern"], _unesc(row["input"]), flags)
    assert ("match" if hit else "none") == row["expected"]


# --- leg B: the pages ---------------------------------------------------------------------------------------

NODES = FIX / "nodes.csv"
PAGED = {"O99001", "O99002", "O99003", "O99004", "O99005", "O99006", "O99007", "O99008", "O99009", "O99010", "O99011",
         "O99012", "O99014", "O99017"}


def _build(tmp_path, out="entities"):
    if not (tmp_path / "index.json").exists():
        ix.save(ix.build([str(RECORDS)], "fixture"), tmp_path / "index.json")
    corpus = qy.Corpus.open(tmp_path / "index.json")
    return tmp_path / out, en.build_pages(corpus, NODES, tmp_path / out)


def _page(out, nid):
    return (out / ("%s.md" % nid)).read_text(encoding="utf-8")


def _section(text, heading):
    """The lines under one '## ' heading, up to the next."""
    return text.split("\n## " + heading, 1)[1].split("\n## ", 1)[0]


def test_a_page_for_every_node_holding_a_found_identifier_and_no_other(tmp_path):
    out, summary = _build(tmp_path)
    pages = {p.stem for p in out.glob("*.md")} - {"index", "unmatched", "collisions", "unresolved"}
    assert pages == PAGED
    assert summary["pages"] == len(PAGED)


def test_leading_zero_forms_join_on_both_sides(tmp_path):
    out, _ = _build(tmp_path)
    linked = _section(_page(out, "O99001"), "Linked mentions")      # canon holds 0001234567
    for where in ("r1_sec_form_d.txt | 1 | 6", "r1_sec_form_d.txt | 1 | 8", "r8_louisiana_registers.txt | 1 | 7"):
        assert where in linked
    linked = _section(_page(out, "O99006"), "Linked mentions")      # canon holds CH:1234567
    assert "r3_companies_house.txt | 1 | 3" in linked and "r3_companies_house.txt | 1 | 5" in linked


def test_a_name_with_no_identifier_is_unresolved_and_links_nothing(tmp_path):
    out, _ = _build(tmp_path)
    for nid in ("O99001", "O99007"):
        page = _page(out, nid)
        assert "r5_sdny_docket.txt | 1 | 3" in _section(page, "UNRESOLVED")
        assert "r5_sdny_docket.txt" not in _section(page, "Linked mentions")
    # the name on a page that also prints the node's identifier is not listed as unresolved
    assert "r1_sec_form_d.txt" not in _section(_page(out, "O99001"), "UNRESOLVED")


def test_masked_unchecked_and_unplaced_identifiers_are_unresolved_and_on_no_page(tmp_path):
    out, summary = _build(tmp_path)
    text = (out / "unresolved.md").read_text(encoding="utf-8")
    for row in ("r4_irs_990.txt | 1 | 4 | tax | masked", "r2_lei_turkey.txt | 1 | 6 | lei | checksum",
                "r6_ru_cn_registers.txt | 1 | 4 | ogrn | checksum",
                "r5_sdny_docket.txt | 1 | 6 | reg_company | register_unknown",
                "r8_louisiana_registers.txt | 1 | 6 | reg_company | register_unknown",
                "r7_wdla_related.txt | 1 | 4 | docket | court_unknown"):
        assert row in text, row
    assert summary["unresolved"] == 6
    for nid in PAGED:
        assert "12-34XXXXX" not in _page(out, nid) and "TEST00ISTANBUL000123" not in _page(out, nid)


def test_two_nodes_holding_one_identifier_are_a_collision_listed_and_never_merged(tmp_path):
    out, summary = _build(tmp_path)
    text = (out / "collisions.md").read_text(encoding="utf-8")
    assert "DEMO00GRAPH000012155" in text and "O99004" in text and "O99005" in text
    assert summary["collisions"] == 1
    for nid, other in (("O99004", "O99005"), ("O99005", "O99004")):     # both keep a page, and each names the other
        assert other in _page(out, nid)


def test_an_identifier_held_by_no_node_is_a_lead_in_unmatched(tmp_path):
    out, summary = _build(tmp_path)
    text = (out / "unmatched.md").read_text(encoding="utf-8")
    assert "| inn |  | 0043012346 |" in text
    assert "| docket | EASTERN DISTRICT OF LOUISIANA | 2:19-cv-01234 |" in text
    assert summary["unmatched"] == 2


def test_a_number_inside_a_longer_number_links_nothing(tmp_path):
    # the live false link grep made: DIFC 0337 inside CourtListener docket id 9900337
    out, _ = _build(tmp_path)
    assert not (out / "O99013.md").exists()
    linked = _section(_page(out, "O99014"), "Linked mentions")
    assert "docket:9900337" in linked and "6:26-cv-00001" in linked


def test_dockets_key_only_case_nodes_and_say_where_canon_holds_them(tmp_path):
    out, _ = _build(tmp_path)
    assert not (out / "P99016.md").exists()        # a party's notes print the docket; a party is not the case
    assert not (out / "O99019.md").exists()        # nor an organization named after the case
    assert "key_identifier" in _section(_page(out, "O99014"), "Identifiers found")
    assert "key_identifier" in _section(_page(out, "O99017"), "Identifiers found")


def test_a_docket_cited_in_an_events_notes_is_not_its_identifier(tmp_path):
    # Canon's O97464, a 2019 hunt, cites two FOIA suits in its notes; a record citing
    # one of them carries no identifier of the hunt. O99018 cites O99017's docket the same way.
    out, summary = _build(tmp_path)
    assert not (out / "O99018.md").exists()
    assert "O99018" not in (out / "collisions.md").read_text(encoding="utf-8") and summary["collisions"] == 1


def test_a_redirect_tombstone_holds_no_identifier(tmp_path):
    out, _ = _build(tmp_path)
    assert not (out / "O99015.md").exists() and "O99015" not in (out / "collisions.md").read_text(encoding="utf-8")


def test_every_page_opens_with_nav_and_carries_one_fingerprint(tmp_path):
    out, summary = _build(tmp_path)
    for p in out.glob("*.md"):
        text = p.read_text(encoding="utf-8")
        assert text.split("\n", 1)[0] == qy.NAV, p.name
        assert "build %s" % summary["fingerprint"] in text, p.name


def test_a_rebuild_is_byte_identical_and_drops_a_stale_page(tmp_path):
    out, first = _build(tmp_path)
    before = {p.name: p.read_bytes() for p in out.glob("*.md")}
    (out / "O90000.md").write_text("stale", encoding="utf-8")
    _, second = _build(tmp_path)
    assert {p.name: p.read_bytes() for p in out.glob("*.md")} == before
    assert first["fingerprint"] == second["fingerprint"]


def test_the_command_line_builds_the_pages(tmp_path, capsys):
    ix.save(ix.build([str(RECORDS)], "fixture"), tmp_path / "index.json")
    rc = cli.main(["entities", "--index", str(tmp_path / "index.json"), "--nodes", str(NODES),
                   "--out", str(tmp_path / "pages")])
    assert rc == 0 and (tmp_path / "pages" / "index.md").exists()
    assert "14 pages" in capsys.readouterr().out
