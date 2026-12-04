"""the deltas log gets a signature the miner can count.

199 of 463 deltas rows were `other`, each named once, so loop_mine saw no recurrence in nearly half
the log. A Tier 2 labelling pass (probe 8 of 8, verbatim evidence) proposed classes; on the maintainer's
delegation ("use your best judgement ... and continue") ten were adopted into the closed vocabulary.
The labels and the check that caught each failure ride in a sidecar, inputs/deltas_signature.csv,
keyed by (date, job, sha12 of the lesson text), so the append-only deltas shards keep their
seven-column contract. The sidecar types an `other` row and never retypes a typed one.
no live data: every file under tmp_path.
"""
import csv
import importlib.util
import pathlib
import shutil
import subprocess

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(rel, name):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sl = _load("tools/loops/shard_logs.py", "shard_logs_sig")
cr = _load("tools/loops/cycle_report.py", "cycle_report_sig")
da = _load("tools/deltas_add.py", "deltas_add_sig")

ADOPTED = {"claim-contradicts-record", "editorial-judgment-miss", "gate-blind-spot",
           "layout-or-budget-fault", "qualifier-misapplied", "convention-not-mechanized",
           "data-shape-mismatch", "runtime-behavior-assumed", "concurrent-lane-collision",
           "instance-fixed-not-class"}


def test_the_ten_adopted_classes_are_in_the_closed_vocabulary():
    assert ADOPTED <= cr.LESSON_TYPE_VOCAB
    # folded into a parent, not adopted on their own
    assert "stale-state-relied-on" not in cr.LESSON_TYPE_VOCAB
    assert "fixture-misleads-test" not in cr.LESSON_TYPE_VOCAB


def _row(lt, delta, date="2026-09-20", job="J"):
    return {"date": date, "job": job, "lesson_type": lt, "delta": delta, "source": "s",
            "red_before": "", "green_after": ""}


def test_a_signature_types_an_other_row_and_never_retypes_a_typed_one():
    rows = [_row("other", "[x] a gate passed it"), _row("commit-scope", "[y] swept a file")]
    sigs = {sl.signature_key(rows[0]): {"lesson_type": "gate-blind-spot", "caught_by": "jkr"},
            sl.signature_key(rows[1]): {"lesson_type": "gate-blind-spot", "caught_by": "suite"}}
    out = sl.apply_signatures(rows, sigs)
    assert out[0]["lesson_type"] == "gate-blind-spot" and out[0]["caught_by"] == "jkr"
    assert out[1]["lesson_type"] == "commit-scope" and out[1]["caught_by"] == "suite"
    assert rows[0]["lesson_type"] == "other"       # the input rows are not mutated


def test_a_signature_types_an_off_vocabulary_row_and_keeps_its_label():
    """Ten hand-written rows carried labels off the vocabulary (`prose-voice` three times), so the
    miner counted each as a class of its own; the sidecar types them without editing the shard."""
    rows = [_row("prose-voice", "[x] the limit stated six times"), _row("commit-scope", "[y] swept")]
    sigs = {sl.signature_key(rows[0]): {"lesson_type": "qualifier-misapplied", "caught_by": "jkr"},
            sl.signature_key(rows[1]): {"lesson_type": "qualifier-misapplied"}}
    out = sl.apply_signatures(rows, sigs)
    assert (out[0]["lesson_type"], out[0]["lesson_type_orig"]) == ("qualifier-misapplied", "prose-voice")
    assert out[1]["lesson_type"] == "commit-scope" and "lesson_type_orig" not in out[1]
    assert sl.untyped("other") and sl.untyped("prose-voice")
    assert not sl.untyped("commit-scope") and not sl.untyped("")


def test_orient_warns_on_an_off_vocabulary_row_the_sidecar_leaves_untyped():
    oc = _load("ops_check.py", "ops_check_sig")
    rows = [_row("prose-voice", "[x] untyped"), _row("commit-scope", "[y] typed")]
    found = oc.deltas_vocab_findings(rows, cr.LESSON_TYPE_VOCAB)
    assert len(found) == 1 and "'prose-voice' is off the vocabulary" in found[0]
    assert oc.deltas_vocab_findings(rows[1:], cr.LESSON_TYPE_VOCAB) == []


def test_the_live_log_reads_on_the_vocabulary_through_the_sidecar():
    rows = sl.read_deltas_rows(_ROOT)
    off = [(r["job"], r["lesson_type"]) for r in rows
           if r.get("lesson_type") and r["lesson_type"] not in cr.LESSON_TYPE_VOCAB]
    assert off == []


def test_the_key_ignores_line_endings_and_edge_whitespace():
    a = _row("other", "line one\r\nline two ")
    b = _row("other", "line one\nline two")
    assert sl.signature_key(a) == sl.signature_key(b)


def test_append_signature_refuses_off_vocab_values(tmp_path):
    with pytest.raises(ValueError):
        sl.append_signature(tmp_path, {"date": "2026-10-04", "job": "J", "delta_sha12": "a" * 12,
                                       "lesson_type": "made-up-class", "caught_by": "", "basis": "b"})
    with pytest.raises(ValueError):
        sl.append_signature(tmp_path, {"date": "2026-10-04", "job": "J", "delta_sha12": "a" * 12,
                                       "lesson_type": "", "caught_by": "the-moon", "basis": "b"})


def _sig(job, ch="a", **kw):
    return dict({"date": "2026-10-28", "job": job, "delta_sha12": ch * 12, "lesson_type": "",
                 "caught_by": "self-probe", "basis": "deltas_add --caught-by"}, **kw)


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True)


def _commit(root, msg, *paths):
    for args in (("add", "--", *paths), ("commit", "-q", "-m", msg, "--", *paths)):
        p = _git(root, *args)
        assert p.returncode == 0, p.stdout + p.stderr


def test_two_branches_that_each_append_a_signature_merge_without_a_conflict(tmp_path):
    """every landing on main conflicted each open branch in this one file
    (merged main four times, three), each conflict rows that both
    sides had appended. The repo's own .gitattributes merges the file as a union: one header, every
    row once."""
    root = tmp_path / "repo"
    root.mkdir()
    shutil.copyfile(_ROOT / ".gitattributes", root / ".gitattributes")
    rel = "inputs/deltas_signature.csv"
    assert _git(root, "init", "-q", "-b", "main").returncode == 0
    sl.append_signature(root, _sig("BASE", "1"))
    _commit(root, "base", ".gitattributes", rel)
    assert _git(root, "switch", "-q", "-c", "topic").returncode == 0
    sl.append_signature(root, _sig("TOPIC", "2"))
    _commit(root, "topic", rel)
    assert _git(root, "switch", "-q", "main").returncode == 0
    sl.append_signature(root, _sig("MAIN", "3"))
    _commit(root, "main", rel)
    assert _git(root, "switch", "-q", "topic").returncode == 0
    m = _git(root, "merge", "--no-edit", "main")
    text = sl.signature_path(root).read_text(encoding="utf-8")
    assert m.returncode == 0 and "<<<<<<<" not in text, m.stdout + m.stderr
    assert text.count(",".join(sl.SIGNATURE_HEADER)) == 1
    assert sorted(r["job"] for r in sl._read_csv_rows(sl.signature_path(root))) == ["BASE", "MAIN", "TOPIC"]


def test_append_signature_refuses_a_line_break_the_union_merge_could_splice(tmp_path):
    """The union merges line by line: two records that each span two lines and end on the same line
    merged into one (proof, case 7). One record per line is what makes it safe."""
    for row in (_sig("J", basis="first\nsecond"), _sig("J\nK"), _sig("J", basis="carriage\rreturn")):
        with pytest.raises(ValueError):
            sl.append_signature(tmp_path, row)
    assert not sl.signature_path(tmp_path).exists()


def test_read_deltas_rows_applies_the_sidecar(tmp_path):
    (tmp_path / "inputs" / "deltas").mkdir(parents=True)
    shard = tmp_path / "inputs" / "deltas" / "J.csv"
    with open(shard, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(_row("other", "d").keys()), lineterminator="\n")
        w.writeheader()
        w.writerow(_row("other", "[z] the qualifier sat on the wrong claim"))
    r = sl.read_deltas_rows(tmp_path)[0]
    assert r["lesson_type"] == "other"
    sl.append_signature(tmp_path, {"date": r["date"], "job": r["job"],
                                   "delta_sha12": sl.delta_sha12(r["delta"]),
                                   "lesson_type": "qualifier-misapplied", "caught_by": "judge",
                                   "basis": "test"})
    r = sl.read_deltas_rows(tmp_path)[0]
    assert r["lesson_type"] == "qualifier-misapplied" and r["caught_by"] == "judge"
    assert sl.read_deltas_rows(tmp_path, signatures=False)[0]["lesson_type"] == "other"


def test_deltas_add_records_who_caught_it_in_the_sidecar(tmp_path):
    (tmp_path / "inputs").mkdir()
    rc = da.main(["JOBX", "--type", "count-not-content", "--delta", "[w] the count was trusted",
                  "--source", "s", "--red", "RED one", "--green", "GREEN two",
                  "--date", "2026-10-04", "--caught-by", "self-probe", "--root", str(tmp_path)])
    assert rc == 0
    rows = sl.read_deltas_rows(tmp_path)
    assert rows[0]["caught_by"] == "self-probe" and rows[0]["lesson_type"] == "count-not-content"
    with pytest.raises(SystemExit):
        da.main(["JOBX", "--type", "count-not-content", "--delta", "d", "--source", "s",
                 "--red", "RED a", "--green", "GREEN b", "--caught-by", "the-moon",
                 "--root", str(tmp_path)])
