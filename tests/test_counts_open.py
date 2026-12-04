"""tools/counts_open: open a count in a briefing to the items it counted.

Brief the job's brief, section 6.4. The briefing, its sidecar and a checked label run
are written to tmp_path from the frozen fixtures; documents.csv is a fixture in canon's documents_v2 columns."""
import csv
import shutil
from pathlib import Path

import pytest

from tools import counts_open as co
from tools.corpus_map import labels as lb
from tools.corpus_map import units as un
from wt.checkers import counts as ct

FIX = Path(__file__).parent / "fixtures" / "mention_trace"
TEXT = ("# Fixture briefing\n\nHe named Function Tonics in 4 of 9 minutes read.\n\n"
        "The 3 filings behind it are listed in the annex.\n")


@pytest.fixture
def md(tmp_path):
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-open"
    shutil.copytree(FIX / "run", run_dir)
    lb.prompt(run_dir, units_path, "fixture-model")
    assert lb.check(run_dir)[0] == lb.EXIT_OK
    path = tmp_path / "LatentTrace_Open_Briefing.md"
    path.write_text(TEXT, encoding="utf-8")
    with open(tmp_path / ("LatentTrace_Open_Briefing" + ct.SUFFIX), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ct.COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerow({"figure_id": "C2", "published": "4", "qualifier": "exact", "unit": "minute",
                    "items": "ep1.m0003;ep1.m0006;ep1.m0007;ep2.m0000", "items_sha256": "", "parent": "9 minutes",
                    "run": "runs/fx-open/receipt.json", "label": "Function Tonics"})
        w.writerow({"figure_id": "F1", "published": "3", "qualifier": "exact", "unit": "filing",
                    "items": "S90901;S90902;X-17", "items_sha256": "", "parent": "", "run": "", "label": ""})
    return path


def test_each_unit_opens_at_its_window_with_the_label_quote(md):
    head, lines = co.open_count(md, "C2", documents_path=FIX / "documents.csv")
    assert head == "C2: '4' (exact), 4 distinct minute(s), parent 9 minutes"
    assert lines[0] == 'ep1.m0003  ep1 0:03:00-0:04:00  "My Function Tonics panel came back last week"'
    assert lines[2].startswith('ep1.m0007  ep1 0:07:00-0:08:00  "Function Tonics members get magnesium testing"')
    # without the folds, the earlier name is another label
    assert lines[3] == "ep2.m0000  ep2 0:00:00-0:01:00  no label quote for Function Tonics in this unit"


def test_with_the_folds_the_absorbed_name_opens_too(md):
    _, lines = co.open_count(md, "C2", folds_path=FIX / "folds.csv", documents_path=FIX / "documents.csv")
    assert lines[3].endswith('"We mention functional tonics labs once"')


def test_a_source_id_opens_to_its_document_row_and_another_id_prints_alone(md):
    _, lines = co.open_count(md, "F1", documents_path=FIX / "documents.csv")
    assert lines[0].startswith("S90901  Fixture filing one | Fixture Registry | 2026-01-05 | https://example.org/s901")
    assert lines[2] == "X-17"


def test_a_seeded_sample_is_reproducible_and_keeps_the_sidecar_order(md):
    a = co.open_count(md, "C2", sample=2, documents_path=FIX / "documents.csv")
    b = co.open_count(md, "C2", sample=2, documents_path=FIX / "documents.csv")
    assert a == b and len(a[1]) == 2 and "seeded sample of 2" in a[0]
    order = ["ep1.m0003", "ep1.m0006", "ep1.m0007", "ep2.m0000"]
    got = [ln.split()[0] for ln in a[1]]
    assert got == sorted(got, key=order.index)


def test_the_command_line_prints_ascii_and_refuses_an_unknown_figure(md, capsys):
    assert co.main([str(md), "C2", "--documents", str(FIX / "documents.csv")]) == 0
    out = capsys.readouterr().out
    assert out.isascii() and "ep1.m0006" in out
    assert co.main([str(md), "C9"]) == 1 and "refused: " in capsys.readouterr().out


def test_ascii_line_escapes_non_ascii():
    assert co.ascii_line("İstanbul") == "\\u0130stanbul"
