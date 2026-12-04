"""wt/checkers/counts: a count in a briefing opens to the items it counted.

Each test writes a small briefing and its
`<stem>.counts.csv` to tmp_path; a label run, where one is needed, is the frozen run fixture prompted and checked
in tmp_path. The warn's negative cases are the three shipped lines the brief's probe 4 found, quoted as shipped."""
import csv
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tools.corpus_map import labels as lb
from tools.corpus_map import units as un
from wt.checkers import counts as ct
from wt.checkers import deliverable as dl

FIX = Path(__file__).parent / "fixtures" / "mention_trace"

TEXT = """# Fixture briefing

The show ran 812 episodes from 2019 to 2024. The pattern-of-life read holds 231 rows from 812 episodes, each a place he named.

He named Function Tonics in 4 of 9 minutes read.

Magnesium came up in 33.3% of the 9 minutes read.

His show named the forum in 12 of 812 episodes.

He never names Zinc in the 9 minutes read.
"""
ROWS_231 = ["r%04d" % i for i in range(1, 232)]
FH = "ep1.m0003;ep1.m0006;ep1.m0007;ep2.m0000"
MG = "ep1.m0001;ep1.m0007;ep1.m0008"
NINE = "ep1.m0000;ep1.m0001;ep1.m0003;ep1.m0004;ep1.m0005;ep1.m0006;ep1.m0007;ep1.m0008;ep2.m0000"
TWELVE = ";".join("ep%03d" % i for i in range(1, 13))


@pytest.fixture
def desk(tmp_path):
    """A briefing folder holding a checked label run under runs/fx-counts and the 231-row items file."""
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-counts"
    shutil.copytree(FIX / "run", run_dir)
    lb.prompt(run_dir, units_path, "fixture-model")
    assert lb.check(run_dir)[0] == lb.EXIT_OK
    (tmp_path / "counts").mkdir()
    (tmp_path / "counts" / "C1.txt").write_text("".join(r + "\n" for r in ROWS_231), encoding="utf-8")
    return tmp_path


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(desk, rows, text=TEXT):
    md = desk / "LatentTrace_Fixture_Briefing.md"
    md.write_text(text, encoding="utf-8")
    with open(desk / ("LatentTrace_Fixture_Briefing" + ct.SUFFIX), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ct.COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in ct.COLUMNS})
    return md


def _clean_rows(desk):
    return [
        {"figure_id": "C1", "published": "231", "qualifier": "exact", "unit": "row", "items": "file:counts/C1.txt",
         "items_sha256": _sha(desk / "counts" / "C1.txt")},
        {"figure_id": "C2", "published": "4", "qualifier": "exact", "unit": "minute", "items": FH,
         "parent": "9 minutes", "run": "runs/fx-counts/receipt.json", "label": "Function Tonics"},
        {"figure_id": "C3", "published": "33.3%", "qualifier": "exact", "unit": "minute", "items": MG,
         "parent": "9 minutes", "run": "runs/fx-counts/receipt.json", "label": "Magnesium"},
        {"figure_id": "C4", "published": "12", "qualifier": "exact", "unit": "episode", "items": TWELVE,
         "parent": "812 episodes"},
    ]


def _kinds(violations):
    return sorted(k for k, _ in violations)


def _record_negatives(desk, label, verdicts=("absent", "absent")):
    run_dir = desk / "runs" / "fx-counts"
    sheet = lb.draw_negatives(run_dir, label, k=len(verdicts))
    rows = list(csv.DictReader(open(sheet, encoding="utf-8")))
    for r, v in zip(rows, verdicts):
        r["verdict"] = v
    with open(sheet, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=lb.SHEET_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    lb.record_negatives(run_dir, label, sheet)


# ---------------------------------------------------------------- clean

def test_a_clean_sidecar_passes(desk):
    md = _write(desk, _clean_rows(desk))
    assert ct.check(TEXT, md) == []


def test_no_sidecar_means_no_check(desk):
    md = desk / "LatentTrace_Fixture_Briefing.md"
    md.write_text(TEXT, encoding="utf-8")
    assert ct.check(TEXT, md) == [] and ct.check(TEXT, None) == []


# ---------------------------------------------------------------- the brief's red cases

def test_230_items_against_a_published_231_is_a_mismatch(desk):
    (desk / "counts" / "C1.txt").write_text("".join(r + "\n" for r in ROWS_231[:-1]), encoding="utf-8")
    rows = _clean_rows(desk)[:1]
    rows[0]["items_sha256"] = _sha(desk / "counts" / "C1.txt")
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_mismatch"]


def test_a_duplicate_id_is_named(desk):
    rows = _clean_rows(desk)[1:2]
    rows[0]["items"] = "ep1.m0003;" + FH
    v = ct.check(TEXT, _write(desk, rows))
    assert _kinds(v) == ["counted_duplicate"] and "ep1.m0003" in v[0][1]


def test_of_812_episodes_against_a_parent_of_811_is_refused(desk):
    rows = _clean_rows(desk)[3:4]
    rows[0]["parent"] = "811 episodes"
    v = ct.check(TEXT, _write(desk, rows))
    assert _kinds(v) == ["counted_parent"] and "of 812" in v[0][1]


def test_a_never_figure_with_no_negatives_entry_is_refused_and_passes_once_read(desk):
    row = {"figure_id": "C5", "published": "9", "qualifier": "exact", "unit": "minute", "items": NINE,
           "parent": "", "run": "runs/fx-counts/receipt.json", "label": "Zinc"}
    text = "# Fixture briefing\n\nHe never names Zinc in the 9 minutes read.\n"
    v = ct.check(text, _write(desk, [row], text))
    assert _kinds(v) == ["counted_zero_unprobed"]
    _record_negatives(desk, "Zinc")
    assert ct.check(text, _write(desk, [row], text)) == []


def test_a_figure_from_a_probe_missed_run_is_refused(desk):
    receipt_path = desk / "runs" / "fx-counts" / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["status"] = "probe_missed"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    v = ct.check(TEXT, _write(desk, _clean_rows(desk)[1:2]))
    assert _kinds(v) == ["counted_probe_missed"]


# ---------------------------------------------------------------- the other refusals

def test_an_items_file_edited_after_its_hash_is_refused(desk):
    rows = _clean_rows(desk)[:1]
    (desk / "counts" / "C1.txt").write_text("".join(r + "\n" for r in ROWS_231) + "r9999\n", encoding="utf-8")
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_items_changed"]


def test_a_missing_items_file_and_a_file_with_no_hash_are_refused(desk):
    rows = _clean_rows(desk)[:1]
    rows[0]["items"] = "file:counts/none.txt"
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_items_missing"]
    rows = _clean_rows(desk)[:1]
    rows[0]["items_sha256"] = ""
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_items_changed"]


def test_an_inline_list_may_pin_its_hash(desk):
    rows = _clean_rows(desk)[3:4]
    items = rows[0]["items"].split(";")
    rows[0]["items_sha256"] = hashlib.sha256(ct.list_bytes(items)).hexdigest()
    assert ct.check(TEXT, _write(desk, rows)) == []
    rows[0]["items_sha256"] = "0" * 64
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_items_changed"]


def test_a_sentence_that_never_says_what_was_counted_is_refused(desk):
    rows = _clean_rows(desk)[:1]
    rows[0]["unit"] = "passage"
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_no_unit"]


def test_a_figure_the_page_restates_with_another_qualifier_is_refused(desk):
    text = TEXT.replace("holds 231 rows", "holds more than 231 rows")
    assert _kinds(ct.check(text, _write(desk, _clean_rows(desk)[:1], text))) == ["counted_qualifier"]


def test_a_figure_the_page_does_not_print_is_refused(desk):
    rows = _clean_rows(desk)[3:4]
    rows[0]["published"] = "13"
    kinds = _kinds(ct.check(TEXT, _write(desk, rows)))
    assert "counted_not_found" in kinds and "counted_mismatch" in kinds


def test_a_percent_is_recomputed_over_its_parent(desk):
    rows = _clean_rows(desk)[2:3]
    rows[0]["parent"] = "8 minutes"
    kinds = _kinds(ct.check(TEXT, _write(desk, rows)))
    assert "counted_mismatch" in kinds and "counted_parent" in kinds


def test_a_zero_with_no_run_is_refused(desk):
    text = "# Fixture briefing\n\nThe forum appears in 0 of the 812 episodes.\n"
    row = {"figure_id": "C6", "published": "0", "qualifier": "exact", "unit": "episode", "items": "",
           "parent": "812 episodes"}
    v = ct.check(text, _write(desk, [row], text))
    assert _kinds(v) == ["counted_bad_row"]                        # an empty items cell is a malformed row
    row["items"] = ";"
    assert _kinds(ct.check(text, _write(desk, [row], text))) == ["counted_zero_unprobed"]


@pytest.mark.parametrize("status,kind", [("prompted", "counted_run_unchecked"), ("refused", "counted_run_unchecked")])
def test_a_run_that_was_never_checked_clean_is_refused(desk, status, kind):
    receipt_path = desk / "runs" / "fx-counts" / "receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["status"] = status
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    assert _kinds(ct.check(TEXT, _write(desk, _clean_rows(desk)[1:2]))) == [kind]


def test_a_missing_run_receipt_is_refused(desk):
    rows = _clean_rows(desk)[1:2]
    rows[0]["run"] = "runs/none/receipt.json"
    assert _kinds(ct.check(TEXT, _write(desk, rows))) == ["counted_run_missing"]


@pytest.mark.parametrize("bad", [{"qualifier": "roughly-ish"}, {"published": "four"}, {"unit": ""},
                                 {"parent": "nine"}])
def test_a_malformed_row_is_reported_not_raised(desk, bad):
    row = dict(_clean_rows(desk)[3], **bad)
    assert _kinds(ct.check(TEXT, _write(desk, [row]))) == ["counted_bad_row"]


# ---------------------------------------------------------------- the registry and the shipped baseline

def test_the_lints_ride_the_deliverable_registry(desk):
    rows = _clean_rows(desk)[3:4]
    rows[0]["parent"] = "811 episodes"
    md = _write(desk, rows)
    results = {r.name: r for r in dl.lint(TEXT, base_dir=desk, md_path=md)}
    assert "counted_figures" not in dl.WARN_LINTS and "counts_unrecorded" in dl.WARN_LINTS
    assert [k for k, _ in results["counted_figures"].violations] == ["counted_parent"]
    assert "counts_unrecorded" in results


# ---------------------------------------------------------------- the warn

SHIPPED_FALSE_POSITIVES = [
    "The Ledger's account of a June 3, 2024 Harbor Trade Weekly report says the firm paid the consultant to speak.",
    "$95 million is 15 times $5 million plus $20 million with no escalation at all.",
    "It equals the missed share, times 1.4, times that year's fee under the concession.",
]


@pytest.mark.parametrize("line", SHIPPED_FALSE_POSITIVES)
def test_the_warn_leaves_the_three_shipped_lines_alone(tmp_path, line):
    md = tmp_path / "x.md"
    assert ct.unrecorded(line + "\n", md) == []


@pytest.mark.parametrize("line", ["He mentioned Function Tonics 4 times across the minutes read.",
                                  "Magnesium appears in 3 of 9 minutes read."])
def test_the_warn_fires_on_a_mention_count_with_no_row(tmp_path, line):
    md = tmp_path / "x.md"
    v = ct.unrecorded(line + "\n", md)
    assert len(v) == 1 and v[0][0] == "counts_unrecorded" and "x.counts.csv" in v[0][1]


def test_the_warn_is_quiet_where_a_row_prints_the_figure(desk):
    md = _write(desk, _clean_rows(desk))
    warned = ct.unrecorded(TEXT, md)
    assert [w for w in warned if "4 of 9" in w[1] or "12 of 812" in w[1]] == []


