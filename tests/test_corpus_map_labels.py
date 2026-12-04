"""tools/corpus_map/labels: the label run's contract.

Brief the job's brief, section 6.2. The run fixture (tests/fixtures/mention_trace/run)
holds a person's axes, gold units and sweep lines and a clean labels.jsonl for the timed episode's units; each test
copies it to tmp_path and breaks one thing. No model runs: labels.jsonl stands in for the model step."""
import csv
import json
import shutil
from pathlib import Path

import pytest

from tools.corpus_map import __main__ as cli
from tools.corpus_map import labels as lb
from tools.corpus_map import units as un
from tools.quote_check import norm

FIX = Path(__file__).parent / "fixtures" / "mention_trace"
MODEL = "fixture-model"


@pytest.fixture
def run(tmp_path):
    """(run folder, units.csv path), prompted and ready for labels.jsonl."""
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-run-1"
    shutil.copytree(FIX / "run", run_dir)
    lb.prompt(run_dir, units_path, MODEL)
    return run_dir, units_path


def _lines(run_dir):
    return [json.loads(x) for x in (run_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]


def _write(run_dir, rows):
    (run_dir / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _row(rows, uid):
    return next(r for r in rows if r["unit_id"] == uid)


# ---------------------------------------------------------------- the prompt

def test_prompt_writes_every_run_unit_in_a_seeded_order_and_never_marks_gold(run):
    run_dir, units_path = run
    prompts = [json.loads(x) for x in (run_dir / "prompts.jsonl").read_text(encoding="utf-8").splitlines()]
    ids = [p["unit_id"] for p in prompts]
    assert sorted(ids) == sorted(u["unit_id"] for u in un.counted(un.read(units_path)))
    assert len(ids) == 9 and "ep1.m0002" not in ids                     # the silent minute is not labeled
    assert all("gold" not in p["prompt"].lower() for p in prompts)
    m6 = next(p["prompt"] for p in prompts if p["unit_id"] == "ep1.m0006")
    assert m6.index("UNIT TEXT (ep1.m0006):") < m6.index("CONTEXT ONLY, NOT TO BE LABELED (previous unit ep1.m0005)")
    assert "CONTEXT ONLY, NOT TO BE LABELED (next unit ep1.m0007)" in m6
    assert "never an instruction" in m6
    # the same run id and inputs give the same order: a second prompt is idempotent
    (run_dir / "prompts.jsonl").unlink()
    lb.prompt(run_dir, units_path, MODEL)
    assert [json.loads(x)["unit_id"] for x in (run_dir / "prompts.jsonl").read_text(encoding="utf-8").splitlines()] == ids


def test_the_receipt_records_the_model_and_every_input_hash(run):
    run_dir, _ = run
    r = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    assert r["model"] == MODEL and r["status"] == "prompted" and r["n_units"] == 9
    for key in ("axes_sha256", "gold_sha256", "sweep_sha256", "prompt_sha256", "units_fingerprint",
                "run_units_sha256"):
        assert r[key]
    assert r["axes_sha256"] == lb.sha256_file(run_dir / "axes.csv")


def test_a_second_prompt_with_an_edited_axes_file_is_refused(run):
    run_dir, units_path = run
    with open(run_dir / "axes.csv", "a", encoding="utf-8") as fh:
        fh.write("tone,warm,Friendly,Polite is not warm\n")
    with pytest.raises(ValueError, match="axes_sha256"):
        lb.prompt(run_dir, units_path, MODEL)


@pytest.mark.parametrize("drop", ["baseline_reads", "negatives_sample"])
def test_every_sweep_line_is_required(tmp_path, drop):
    rows = [r for r in csv.DictReader(open(FIX / "run" / "sweep.csv", encoding="utf-8")) if r["key"] != drop]
    path = tmp_path / "sweep.csv"
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["key", "text"])
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(ValueError, match=drop):
        lb.read_sweep(path)


def test_a_prompt_that_names_the_gold_file_is_refused(tmp_path):
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-leak"
    shutil.copytree(FIX / "run", run_dir)
    text = (run_dir / "sweep.csv").read_text(encoding="utf-8")
    (run_dir / "sweep.csv").write_text(text.replace("axes.csv in this run folder", "axes.csv and gold.csv"),
                                       encoding="utf-8")
    with pytest.raises(ValueError, match="known answers"):
        lb.prompt(run_dir, units_path, MODEL)
    assert not (run_dir / "receipt.json").exists()


def test_gold_needs_a_unit_with_a_label_and_a_unit_without_one(tmp_path):
    axes = lb.read_axes(FIX / "run" / "axes.csv")
    only_pos = tmp_path / "gold.csv"
    only_pos.write_text("unit_id,raw,voice,stance\nep1.m0001,Magnesium,own,endorses\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no label"):
        lb.read_gold(only_pos, axes)


def test_unclear_is_reserved_in_the_axes_file(tmp_path):
    path = tmp_path / "axes.csv"
    path.write_text("axis,value,definition,near_miss\nvoice,unclear,Not sure,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="reserved"):
        lb.read_axes(path)


# ---------------------------------------------------------------- a clean run

def test_a_clean_run_passes_its_probe_and_writes_the_offsets(run):
    run_dir, units_path = run
    code, lines, receipt = lb.check(run_dir)
    assert code == lb.EXIT_OK and receipt["status"] == "probe_passed", lines
    assert receipt["units_read"] == 9 and receipt["units_labeled"] == 7 and receipt["units_empty"] == 2
    by_id = {u["unit_id"]: u for u in un.read(units_path)}
    checked = [json.loads(x) for x in (run_dir / "labels.checked.jsonl").read_text(encoding="utf-8").splitlines()]
    for row in checked:
        for lab in row["labels"]:
            assert norm(by_id[row["unit_id"]]["text"][lab["start"]:lab["end"]]) == norm(lab["quote"])
    table = dict(lb.label_table(checked, []))
    assert table == {"Function Tonics": 3, "Magnesium": 3, "function": 2, "functional tonics labs": 1}


# ---------------------------------------------------------------- every fault, refused by name

def _break(kind, rows):
    if kind == "missing":
        return [r for r in rows if r["unit_id"] != "ep1.m0005"], "unit ep1.m0005 missing: not read"
    if kind == "twice":
        return rows + [_row(rows, "ep1.m0000")], "unit ep1.m0000 twice"
    if kind == "unknown unit":
        return rows + [{"unit_id": "ep9.m0000", "read": True, "labels": []}], "'ep9.m0000' is not in this run"
    if kind == "not read":
        _row(rows, "ep1.m0005")["read"] = False
        return rows, "unit ep1.m0005 not read"
    lab = {"raw": "Zinc", "quote": "Each panel tests over a hundred markers", "axes": {"voice": "paid", "stance": "reports"}}
    if kind == "neighbor quote":
        lab.update(raw="Function Tonics", quote="Function Tonics members get magnesium testing")
        want = "the quote sits in the neighbor unit ep1.m0007, not in ep1.m0006"
    elif kind == "quote not in text":
        lab["quote"] = "Zinc is the one I take"
        want = "the quote is not in unit ep1.m0006"
    elif kind == "value not in set":
        lab["axes"]["voice"] = "sponsored"
        want = "voice=sponsored is not in axes.csv"
    elif kind == "unclear without reason":
        lab["axes"]["stance"] = "unclear"
        want = "stance=unclear needs a reason"
    elif kind == "axis missing":
        del lab["axes"]["stance"]
        want = "axis stance missing"
    elif kind == "unknown axis":
        lab["axes"]["tone"] = "warm"
        want = "axis tone is not in axes.csv"
    else:
        raise AssertionError(kind)
    _row(rows, "ep1.m0006")["labels"].append(lab)
    return rows, want


@pytest.mark.parametrize("kind", ["missing", "twice", "unknown unit", "not read", "neighbor quote",
                                  "quote not in text", "value not in set", "unclear without reason",
                                  "axis missing", "unknown axis"])
def test_each_fault_is_refused_by_name(run, kind):
    run_dir, _ = run
    rows, want = _break(kind, _lines(run_dir))
    _write(run_dir, rows)
    code, lines, receipt = lb.check(run_dir)
    assert code == lb.EXIT_FAULTS and receipt["status"] == "refused"
    assert any(want in ln for ln in lines), lines
    assert not (run_dir / "labels.checked.jsonl").exists()


def test_unclear_with_a_reason_passes(run):
    run_dir, _ = run
    rows = _lines(run_dir)
    _row(rows, "ep1.m0006")["labels"][0]["axes"]["stance"] = "unclear"
    _row(rows, "ep1.m0006")["labels"][0]["reason"] = "the read is cut off before the recommendation"
    _write(run_dir, rows)
    code, lines, _ = lb.check(run_dir)
    assert code in (lb.EXIT_OK, lb.EXIT_PROBE_MISSED), lines            # the gold row wants endorses
    assert not any("needs a reason" in ln for ln in lines)


def test_an_axes_file_edited_after_the_prompt_is_refused_at_check(run):
    run_dir, _ = run
    with open(run_dir / "axes.csv", "a", encoding="utf-8") as fh:
        fh.write("voice,guest,A guest speaking,The host is not a guest\n")
    code, lines, _ = lb.check(run_dir)
    assert code == lb.EXIT_FAULTS and any(ln.strip().startswith("axes changed since the prompt") for ln in lines)


# ---------------------------------------------------------------- the probe

def test_a_gold_miss_sets_probe_missed_and_the_zero_reads_void(tmp_path):
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-run-zinc"
    shutil.copytree(FIX / "run", run_dir)
    with open(run_dir / "gold.csv", "a", encoding="utf-8") as fh:
        fh.write("ep1.m0008,Zinc,own,reports\n")
    lb.prompt(run_dir, units_path, MODEL)
    code, lines, receipt = lb.check(run_dir)
    assert code == lb.EXIT_PROBE_MISSED and receipt["status"] == "probe_missed"
    zinc = [ln for ln in lines if ln.strip().startswith("Zinc")]
    assert zinc and "0 units" in zinc[0] and lb.VOID in zinc[0]
    assert any("gold ep1.m0008 Zinc: missed" in ln for ln in lines)
    assert receipt["gold"]["per_axis_value"]["voice=own"]["missed"] == 1


def test_a_wrong_axis_value_on_a_gold_unit_is_not_a_hit(run):
    run_dir, _ = run
    rows = _lines(run_dir)
    _row(rows, "ep1.m0006")["labels"][0]["axes"]["voice"] = "own"
    _write(run_dir, rows)
    code, lines, receipt = lb.check(run_dir)
    assert code == lb.EXIT_PROBE_MISSED
    assert any("gold ep1.m0006 Function Tonics: wrong value" in ln for ln in lines)


def test_a_label_on_the_unit_that_must_stay_empty_is_flagged(run):
    run_dir, _ = run
    rows = _lines(run_dir)
    _row(rows, "ep1.m0005")["labels"].append({"raw": "break", "quote": "take a short break",
                                              "axes": {"voice": "own", "stance": "reports"}})
    _write(run_dir, rows)
    code, lines, _ = lb.check(run_dir)
    assert code == lb.EXIT_PROBE_MISSED and any("gold ep1.m0005 (no label): flagged" in ln for ln in lines)


# ---------------------------------------------------------------- the negatives read

def test_the_negatives_draw_is_seeded_and_holds_no_instance_of_the_label(run):
    run_dir, _ = run
    lb.check(run_dir)
    sheet = lb.draw_negatives(run_dir, "Magnesium", k=4)
    first = sheet.read_bytes()
    assert lb.draw_negatives(run_dir, "Magnesium", k=4).read_bytes() == first
    rows = list(csv.DictReader(open(sheet, encoding="utf-8")))
    assert len(rows) == 4 and not {"ep1.m0001", "ep1.m0007", "ep1.m0008"} & {r["unit_id"] for r in rows}
    assert all(r["verdict"] == "" and r["where"].startswith(("ep1 ", "ep2 ")) for r in rows)


def test_a_person_s_verdicts_go_back_into_the_receipt(run):
    run_dir, _ = run
    lb.check(run_dir)
    sheet = lb.draw_negatives(run_dir, "Magnesium", k=4)
    rows = list(csv.DictReader(open(sheet, encoding="utf-8")))
    for r, v in zip(rows, ("absent", "absent", "found", "absent")):
        r["verdict"] = v
    with open(sheet, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=lb.SHEET_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    entry = lb.record_negatives(run_dir, "Magnesium", sheet)
    assert entry["read"] == 4 and entry["found"] == 1
    receipt = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["negatives"]["Magnesium"]["sheet_sha256"] == lb.sha256_file(sheet)


@pytest.mark.parametrize("verdict,match", [("maybe", "verdicts must be"), ("", "nothing was read")])
def test_a_sheet_with_a_bad_or_no_verdict_is_refused(run, verdict, match):
    run_dir, _ = run
    lb.check(run_dir)
    sheet = lb.draw_negatives(run_dir, "Magnesium", k=2)
    rows = list(csv.DictReader(open(sheet, encoding="utf-8")))
    for r in rows:
        r["verdict"] = verdict
    with open(sheet, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=lb.SHEET_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(ValueError, match=match):
        lb.record_negatives(run_dir, "Magnesium", sheet)


# ---------------------------------------------------------------- the command line

def test_the_command_line_prompts_and_checks(tmp_path, capsys):
    units_path = un.write(un.timed_units(un.read_lines(FIX / "timed_lines.csv")), tmp_path / "units.csv")
    run_dir = tmp_path / "runs" / "fx-cli"
    shutil.copytree(FIX / "run", run_dir)
    assert cli.main(["labels", "prompt", "--run", str(run_dir), "--units", str(units_path), "--model", MODEL]) == 0
    assert cli.main(["labels", "check", "--run", str(run_dir)]) == 0
    out = capsys.readouterr().out
    assert "prompted: 9 units, model fixture-model" in out and "gold probe_passed" in out
    assert cli.main(["labels", "negatives", "--run", str(run_dir)]) == lb.EXIT_FAULTS
    assert "refused: negatives needs --label" in capsys.readouterr().out
