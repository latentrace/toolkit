"""tools/corpus_map/units: count units of one size beside the reading chunks.

Frozen fixtures only: the hard-symbol records (read, never copied) and tests/fixtures/mention_trace/
timed_lines.csv, a synthetic episode with a silent minute, lines at 59.9 s and 60.0 s and a sponsor read that
crosses a minute boundary. Records the tests need beyond those are written to tmp_path."""
import csv
import unicodedata
from pathlib import Path

import pytest

from tools.corpus_map import __main__ as cli
from tools.corpus_map import index as ix
from tools.corpus_map import units as un

FIX = Path(__file__).parent / "fixtures"
ENTITY_RECORDS = FIX / "corpus_map_entities" / "records"
TIMED = FIX / "mention_trace" / "timed_lines.csv"


def _index(paths, name="t"):
    return ix.build([Path(p) for p in paths], name)


def _record_texts(index):
    return {d["doc_id"]: "\n\n".join(t for _, t in d["pages"]) for d in index["docs"]}


def _by_record(units):
    out = {}
    for u in units:
        out.setdefault(u["record_id"], []).append(u)
    return out


# ---------------------------------------------------------------- case 1: the denominator is the unit

def test_a_per_unit_share_is_equal_where_per_record_counts_differ_tenfold(tmp_path):
    block = "magnesium " + "word " * 198            # 1,000 characters, one term, ending on a space
    assert len(block) == 1000
    (tmp_path / "long.txt").write_text(block * 10, encoding="utf-8")
    (tmp_path / "short.txt").write_text(block, encoding="utf-8")
    index = _index([tmp_path / "long.txt", tmp_path / "short.txt"])
    texts = _record_texts(index)
    per_record = {d["name"]: texts[d["doc_id"]].count("magnesium") for d in index["docs"]}
    assert per_record == {"long.txt": 10, "short.txt": 1}
    units = un.text_units(index, 1000)
    names = {d["doc_id"]: d["name"] for d in index["docs"]}
    share = {}
    for rid, rows in _by_record(units).items():
        share[names[rid]] = sum("magnesium" in u["text"] for u in rows) / len(rows)
    assert share["long.txt"] == share["short.txt"] == 1.0


# ---------------------------------------------------------------- case 2: the hard symbols

@pytest.mark.parametrize("size", [7, 13, 50, 200])
def test_no_boundary_splits_a_mark_or_zwj_sequence_and_the_units_rebuild_each_record(size):
    index = _index(sorted(ENTITY_RECORDS.glob("*.txt")))
    texts = _record_texts(index)
    units = un.text_units(index, size)
    for rid, rows in _by_record(units).items():
        assert "".join(u["text"] for u in rows) == texts[rid]
        for prev, cur in zip(rows, rows[1:]):
            first = cur["text"][0]
            assert unicodedata.category(first) not in ("Mn", "Mc", "Me", "Cf"), (cur["unit_id"], hex(ord(first)))
            assert not prev["text"].endswith(un.ZWJ), prev["unit_id"]
        assert all(len(u["text"]) <= size for u in rows)
        assert all(int(u["chars"]) == len(u["text"]) for u in rows)


def test_the_entity_records_still_carry_the_marks_this_canary_needs():
    text = "".join(p.read_text(encoding="utf-8") for p in sorted(ENTITY_RECORDS.glob("*.txt")))
    assert un.ZWJ in text and "é" in text and "İ" in text and "深" in text


def test_a_unit_that_crosses_a_page_break_records_both_pages(tmp_path):
    (tmp_path / "two_pages.txt").write_text("alpha " * 30 + "\f" + "beta " * 30, encoding="utf-8")
    index = _index([tmp_path / "two_pages.txt"])
    assert len(index["docs"][0]["pages"]) == 2
    units = un.text_units(index, 120)
    crossing = [u for u in units if u["page_start"] != u["page_end"]]
    assert crossing and crossing[0]["page_start"] == "1" and crossing[0]["page_end"] == "2"
    assert units[0]["page_start"] == "1" and units[0]["offset_start"] == "0"
    assert units[-1]["page_end"] == "2"


# ---------------------------------------------------------------- case 3: CJK has no whitespace

def test_cjk_with_no_whitespace_still_cuts_at_size(tmp_path):
    (tmp_path / "cjk.txt").write_text("深圳市" * 400, encoding="utf-8")
    units = un.text_units(_index([tmp_path / "cjk.txt"]), 100)
    assert len(units) == 12 and all(len(u["text"]) == 100 for u in units)
    assert not any(u["short"] for u in units)


def test_a_short_final_unit_is_marked(tmp_path):
    (tmp_path / "r.txt").write_text("word " * 50, encoding="utf-8")        # 250 characters, then stripped or not
    units = un.text_units(_index([tmp_path / "r.txt"]), 200)
    assert len(units) == 2 and units[-1]["short"] == "yes" and units[0]["short"] == ""


# ---------------------------------------------------------------- case 4: timed windows

def test_timed_windows_assign_lines_by_time_code_and_keep_the_silent_minute():
    units = un.timed_units(un.read_lines(TIMED), 60)
    ep1 = [u for u in units if u["record_id"] == "ep1"]
    ids = [u["unit_id"] for u in ep1]
    assert ids == ["ep1.m%04d" % k for k in range(9)]
    assert ep1[0]["text"].endswith("Right at the edge of the first minute.")          # 59.9 s
    assert ep1[1]["text"].startswith("And here the second minute starts.")             # 60.0 s
    assert ep1[2]["empty"] == "yes" and ep1[2]["text"] == ""
    assert ep1[6]["text"].startswith("This episode is brought to you by Function Tonics.")
    assert ep1[7]["text"].startswith("and Function Tonics members")
    assert ep1[-1]["short"] == "yes" and ep1[-1]["start_s"] == "480" and ep1[-1]["end_s"] == "540"
    assert [u["prev_unit"] for u in ep1[:2]] == ["", "ep1.m0000"] and ep1[-1]["next_unit"] == ""
    ep2 = [u for u in units if u["record_id"] == "ep2"]
    assert len(ep2) == 1 and ep2[0]["short"] == ""


def test_the_denominator_leaves_out_the_empty_window_and_says_so():
    units = un.timed_units(un.read_lines(TIMED), 60)
    assert len(units) == 10 and len(un.counted(units)) == 9
    assert un.denominator(units) == ("share of 9 units of 60 seconds (1 empty window left out, "
                                     "1 short final unit)")


@pytest.mark.parametrize("tc,seconds", [("00:00:59.9", 59.9), ("7:17", 437.0), ("1:02:03", 3723.0),
                                        ("417.5", 417.5)])
def test_time_codes_parse(tc, seconds):
    assert un.parse_timecode(tc) == pytest.approx(seconds)


def test_a_time_code_that_is_not_one_is_refused():
    with pytest.raises(ValueError):
        un.parse_timecode("seven seventeen")


# ---------------------------------------------------------------- case 5: reproducible

def test_two_builds_give_the_same_file_and_fingerprint(tmp_path):
    index = _index(sorted(ENTITY_RECORDS.glob("*.txt")))
    a, b = un.text_units(index, 50), un.text_units(_index(sorted(ENTITY_RECORDS.glob("*.txt"))), 50)
    assert un.render(a) == un.render(b) and un.fingerprint(a) == un.fingerprint(b)
    t1, t2 = un.timed_units(un.read_lines(TIMED)), un.timed_units(un.read_lines(TIMED))
    assert un.fingerprint(t1) == un.fingerprint(t2)
    path = un.write(t1, tmp_path / "units.csv")
    assert un.read(path) == [{k: r[k] for k in un.COLUMNS} for r in t1]
    assert path.read_bytes() == un.render(t1).encode("utf-8")


# ---------------------------------------------------------------- case 6: the multi-label clause

def test_the_multi_label_clause_appears_exactly_when_a_unit_carries_two_labels():
    units = un.timed_units(un.read_lines(TIMED), 60)
    single = {"ep1.m0001": {"Magnesium"}, "ep1.m0003": {"Function Tonics"}, "ep1.m0008": {"Magnesium"}}
    table, line = un.shares(units, single)
    assert un.MULTI_LABEL not in line
    assert table[0][0] == "Magnesium" and table[0][1] == 2 and round(table[0][2], 1) == 22.2
    double = dict(single, **{"ep1.m0007": {"Function Tonics", "Magnesium"}})
    _, line2 = un.shares(units, double)
    assert line2.endswith("; " + un.MULTI_LABEL)


def test_a_label_on_an_empty_window_is_not_counted():
    units = un.timed_units(un.read_lines(TIMED), 60)
    table, _ = un.shares(units, {"ep1.m0002": {"Magnesium"}})
    assert table == []


# ---------------------------------------------------------------- the command line

def test_the_command_line_writes_units_and_prints_the_denominator(tmp_path, capsys):
    out = tmp_path / "units.csv"
    assert cli.main(["units", "--name", "fx", "--seconds", "60", "--timed", str(TIMED), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "10 units over 2 records (timed, 60 seconds)" in printed
    assert "share of 9 units of 60 seconds" in printed
    with open(out, encoding="utf-8", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 10
    index_path = ix.save(_index(sorted(ENTITY_RECORDS.glob("*.txt"))), tmp_path / "index.json")
    out2 = tmp_path / "units_text.csv"
    assert cli.main(["units", "--index", str(index_path), "--chars", "200", "--out", str(out2)]) == 0
    assert "(text, 200 characters)" in capsys.readouterr().out and out2.exists()


def test_timed_mode_needs_both_flags():
    with pytest.raises(SystemExit):
        cli.main(["units", "--name", "fx", "--seconds", "60"])
