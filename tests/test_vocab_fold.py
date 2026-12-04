"""tools/vocab_fold.py: the gated canon pass that folds a deprecated vocabulary label onto the label
the vocabulary says to USE (inputs/vocab/README.md, `fold_into`; built 2026-10-03,
on the maintainer's "resolve these" for the vocabulary card's last step). The USE target comes from the
vocabulary, never the command line; only the column and `notes` change; the receipt it writes is one
`tools/commit_canon.py --receipt` accepts. A five-file canon under tmp_path; no live data."""
import importlib.util
import json
import pathlib
import sys

import pytest

from wt.security import commit_guard
from wt.security import safe_apply as sa

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def vf():
    spec = importlib.util.spec_from_file_location("vocab_fold", ROOT / "tools" / "vocab_fold.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["vocab_fold"] = mod
    spec.loader.exec_module(mod)
    return mod


DOCS = [["id", "name", "doc_type", "tier", "notes"],
        ["S1", "EA 8-K", "SEC_filing", "ground_truth", "$55B; $210/share"],
        ["S2", "Acme 8-K", "SEC_filing", "ground_truth", ""],
        ["S3", "A news story", "news_article", "corroborated", "kept"]]


@pytest.fixture
def canon(tmp_path):
    d = tmp_path / "data"
    sa.write_rows(d / "documents_v2.csv", DOCS)
    sa.write_rows(d / "nodes_v2.csv", [["id", "schema", "name", "status", "notes"],
                                       ["O1", "Organization", "A", "", ""], ["O2", "Organization", "B", "", ""]])
    edge_hdr = ["edge_id", "source", "target", "relationship_canonical", "source_ids", "notes"]
    sa.write_rows(d / "edges_v2.csv", [edge_hdr, ["E1", "O1", "O2", "HOLDS", "S1", "old note"]])
    sa.write_rows(d / "edges_v2_leaf.csv", [edge_hdr, ["E2", "O1", "O2", "OWNS", "", ""]])
    sa.write_rows(d / "deals_v2.csv", [["id", "notes"], ["D1", ""]])
    return d


def _run(vf, canon, *extra):
    return vf.main(["--data-dir", str(canon), "--work-dir", str(canon.parent / "work"),
                    "--date", "2026-10-03", "--job", "VF-TEST", *extra])


def test_the_use_label_comes_from_the_vocabulary(vf):
    assert vf.use_label("doc_type", "SEC_filing") == "sec_filing"          # an alternative label
    assert vf.use_label("relationship_canonical", "HOLDS") == "HOLDS_ASSET"  # a deprecated concept
    with pytest.raises(SystemExit, match="current doc_type label"):
        vf.use_label("doc_type", "sec_filing")
    with pytest.raises(SystemExit, match="not a doc_type label"):
        vf.use_label("doc_type", "napkin_sketch")


def test_only_the_column_and_an_appended_note_change(vf):
    tag = "[VOCAB_FOLD 2026-10-03: doc_type SEC_filing -> sec_filing; src=inputs/vocab/doc_type.csv; job=J]"
    new, changed = vf.plan(DOCS, "doc_type", "SEC_filing", "sec_filing", tag)
    assert changed == ["S1", "S2"]
    assert new[1] == ["S1", "EA 8-K", "sec_filing", "ground_truth", "$55B; $210/share " + tag]
    assert new[2][4] == tag and new[3] == DOCS[3]
    assert vf.gates(DOCS, new, "doc_type", "SEC_filing", "sec_filing") == []


def test_the_gates_catch_a_stray_change(vf):
    new, _ = vf.plan(DOCS, "doc_type", "SEC_filing", "sec_filing", "[T]")
    new[1][3] = "corroborated"
    new[1][4] = "rewritten"                               # S1 had a note; an empty one is any prefix
    errs = vf.gates(DOCS, new, "doc_type", "SEC_filing", "sec_filing")
    assert errs == ["S1: column tier changed", "S1: notes not kept as a prefix"]
    assert vf.gates(DOCS, new[:-1], "doc_type", "SEC_filing", "sec_filing") == [
        "header, row count or id order changed"]


def test_dry_run_stages_and_writes_no_canon(vf, canon):
    before = (canon / "documents_v2.csv").read_bytes()
    assert _run(vf, canon, "--scheme", "doc_type", "--value", "SEC_filing") == 0
    assert (canon / "documents_v2.csv").read_bytes() == before
    m = json.loads((canon.parent / "work/" "vocab_fold/VF-TEST/MANIFEST.json").read_text(encoding="utf-8"))
    assert m["use"] == "sec_filing" and m["files"]["documents_v2.csv"]["changed"] == ["S1", "S2"]


def test_apply_writes_bak_canon_and_a_receipt_commit_canon_accepts(vf, canon):
    before = (canon / "documents_v2.csv").read_bytes()
    _run(vf, canon, "--scheme", "doc_type", "--value", "SEC_filing")
    assert _run(vf, canon, "--scheme", "doc_type", "--value", "SEC_filing", "--apply") == 0
    rows = sa.read_rows(canon / "documents_v2.csv")
    assert [r[2] for r in rows[1:]] == ["sec_filing", "sec_filing", "news_article"]
    assert (canon / "documents_v2.csv.bak.vocab_fold_vf-test").read_bytes() == before
    assert b"\r\n" in (canon / "documents_v2.csv").read_bytes()
    receipt = json.loads((canon.parent / "work/" "vocab_fold/VF-TEST/receipt.json").read_text(encoding="utf-8"))
    ok, why = commit_guard.receipt_ok(receipt, ["data/documents_v2.csv"],
                                      lambda p: vf._sha(canon / pathlib.Path(p).name))
    assert ok, why


def test_apply_refuses_when_canon_moved_or_nothing_was_staged(vf, canon):
    with pytest.raises(SystemExit, match="no manifest"):
        _run(vf, canon, "--scheme", "doc_type", "--value", "SEC_filing", "--apply")
    _run(vf, canon, "--scheme", "doc_type", "--value", "SEC_filing")
    rows = sa.read_rows(canon / "documents_v2.csv")
    rows[3][4] = "edited after staging"
    sa.write_rows(canon / "documents_v2.csv", rows)
    with pytest.raises(SystemExit, match="moved since staging"):
        _run(vf, canon, "--scheme", "doc_type", "--value", "SEC_filing", "--apply")


def test_a_verb_fold_covers_both_edge_files(vf, canon):
    assert _run(vf, canon, "--scheme", "relationship_canonical", "--value", "HOLDS") == 0
    assert _run(vf, canon, "--scheme", "relationship_canonical", "--value", "HOLDS", "--apply") == 0
    core = sa.read_rows(canon / "edges_v2.csv")
    assert core[1][3] == "HOLDS_ASSET" and core[1][5].startswith("old note [VOCAB_FOLD")
    receipt = json.loads((canon.parent / "work/" "vocab_fold/VF-TEST/receipt.json").read_text(encoding="utf-8"))
    assert set(receipt["files"]) == {"edges_v2.csv", "edges_v2_leaf.csv"}
    assert receipt["files"]["edges_v2_leaf.csv"]["changed"] == []


def test_the_dossier_maps_key_on_preferred_labels():
    """A fold rewrites canon to the preferred label, so a code map keyed on an alternative label
    would silently demote the folded document (Primary to Secondary, and out of the methodology's
    record families). Both maps key on active preferred labels only."""
    from wt import vocab
    from wt.dossier import classify, render
    idx = vocab.load_indexes()["doc_type"]
    for name, keys in (("PRIMARY_DOC_TYPES", classify.PRIMARY_DOC_TYPES), ("_DOC_FAMILY", render._DOC_FAMILY)):
        for k in keys:
            assert k in idx.preferred and idx.preferred[k]["status"] == "active", (name, k)
    assert classify.is_primary_doc("sec_filing") and render._DOC_FAMILY["sec_filing"] == "SEC and EDGAR filings"


# =========================================================================== #
# a staged fold into a generic verb, or into a money verb with no money,
# needs a stated reason. A staged edge row folds when its relationship_canonical is RELATED_TO, or
# when its verb's vocabulary ftm_edge is Payment while original_verb, role and notes name no money
# and amountUsd is blank. A fold passes when notes carry [FOLD: <reason>], and the reason prints as
# a line; a fold with no reason is RED at gate check #7, which reads staged rows only, so a row
# already in canon (same edge_id, verb and amount at the baseline) is never re-checked.
# ops_check.check_vocab gains one orient line: the core edges the projector routes to UnknownLink,
# read through wt.ftm_export.project.route, and the RELATED_TO share of those. Invented rows under
# tests/fixtures/vocab_fold/; tiny frames under tmp_path. no live data.
# =========================================================================== #
import csv  # noqa

import pandas as pd  # noqa

from wt import vocab  # noqa
from wt.security import gate  # noqa

FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "vocab_fold"


def _rows():
    with open(FIX / "staged_edges.csv", encoding="utf-8", newline="") as fh:
        return {r["edge_id"]: r for r in csv.DictReader(fh)}


def _baseline():
    with open(FIX / "baseline_edges.csv", encoding="utf-8", newline="") as fh:
        return {r["edge_id"]: (r["relationship_canonical"], r["amountUsd"]) for r in csv.DictReader(fh)}


@pytest.fixture(scope="module")
def idx():
    return vocab.load_indexes()


def _check(ids, idx, baseline=None):
    rows = _rows()
    return vocab.check_folds([rows[i] for i in ids], idx, baseline=baseline)


# --------------------------------------------------------------------------- #
# wt.vocab
# --------------------------------------------------------------------------- #
def test_the_fixture_money_verb_is_still_payment_edged(idx):
    # the money clause needs a verb whose vocabulary edge is Payment; FUNDED left Payment in an earlier job
    assert idx["relationship_canonical"].preferred["CONTRIBUTED_TO"]["ftm_edge"].strip() == "Payment"
    assert idx["relationship_canonical"].preferred["FUNDED"]["ftm_edge"].strip() != "Payment"


def test_a_hosting_under_a_payment_verb_with_no_amount_is_red(idx):
    findings, _lines = _check(["EF1"], idx)
    assert [(f.kind, f.row_id) for f in findings] == [("fold_unreasoned", "EF1")]
    assert "Payment" in findings[0].detail and "[FOLD:" in findings[0].detail


def test_a_kinship_under_related_to_is_red(idx):
    findings, _lines = _check(["EF2"], idx)
    assert [(f.kind, f.row_id) for f in findings] == [("fold_unreasoned", "EF2")]
    assert "RELATED_TO" in findings[0].detail


def test_the_same_two_with_a_reason_pass_with_a_line_each(idx):
    findings, lines = _check(["EF3", "EF4"], idx)
    assert findings == []
    assert len(lines) == 2
    assert "EF3" in lines[0] and "in-kind gift of hospitality" in lines[0]
    assert "EF4" in lines[1] and "FAMILY_OF waits on SAMPLE-REPOINT" in lines[1]


def test_a_donation_with_its_amount_passes_clean(idx):
    findings, lines = _check(["EF5"], idx)
    assert findings == [] and lines == []


def test_a_payment_verb_whose_words_name_money_passes_clean(idx):
    findings, lines = _check(["EF6"], idx)       # DONATED_TO, role "donor", no figure
    assert findings == [] and lines == []


def test_an_empty_reason_is_no_reason(idx):
    findings, _lines = _check(["EF8"], idx)
    assert [f.row_id for f in findings] == ["EF8"]


def test_a_row_already_in_canon_is_never_rechecked(idx):
    findings, _lines = _check(["EF7"], idx, baseline=_baseline())
    assert findings == []
    findings, _lines = _check(["EF7"], idx)        # with no baseline the same row is a fold
    assert [f.row_id for f in findings] == ["EF7"]


def test_a_row_whose_verb_changed_from_the_baseline_is_staged(idx):
    rows = _rows()
    row = dict(rows["EF7"], relationship_canonical="RELATED_TO")
    findings, _ = vocab.check_folds([row], idx, baseline={"EF7": ("OWNS", "")})
    assert [f.row_id for f in findings] == ["EF7"]


@pytest.mark.parametrize("text,money", [
    ("paid_consulting_fee", True), ("donor", True), ("grant", True), ("salary", True),
    ("loaned", True), ("$2,500 wire", True), ("invested_in", True), ("honorarium", True),
    ("hosted_two_nights", False), ("host_gift", False), ("sister_in_law", False),
    ("party", False), ("coffee", False), ("feed", False), ("[TAG: URL=https://x.org/fund/1]", False),
])
def test_the_money_words(text, money):
    assert vocab.names_money(text) is money


# --------------------------------------------------------------------------- #
# wt.security.gate check #7
# --------------------------------------------------------------------------- #
def _write(d, edge_ids):
    rows = _rows()
    edges = pd.DataFrame([rows[i] for i in edge_ids])
    nodes = pd.DataFrame({"id": ["P99001", "P99002", "P99003", "O99001", "O99002"],
                          "schema": ["Person"] * 3 + ["Organization"] * 2,
                          "name": ["A", "B", "C", "D", "E"], "status": [""] * 5, "notes": [""] * 5})
    leaf = pd.DataFrame({"edge_id": ["EL1"], "source": ["O99001"], "target": ["O99002"],
                         "relationship_canonical": ["HOLDS_ASSET"], "source_ids": [""], "notes": [""]})
    deals = pd.DataFrame({"id": ["D1"], "notes": [""]})
    docs = pd.DataFrame({"id": ["S99001", "S99002"], "notes": ["", ""]})
    for name, df in [("nodes_v2.csv", nodes), ("edges_v2.csv", edges), ("edges_v2_leaf.csv", leaf),
                     ("deals_v2.csv", deals), ("documents_v2.csv", docs)]:
        df.to_csv(d / name, index=False)


def test_the_gate_is_red_on_an_unreasoned_fold(tmp_path):
    _write(tmp_path, ["EF1", "EF2", "EF5"])
    res = gate.run_checks(gate.load(str(tmp_path)), baseline={})
    assert not res.green
    fold = [f for f in res.failures if "fold" in f]
    assert len(fold) == 1 and "EF1" in fold[0] and "EF2" in fold[0]


def test_the_gate_prints_each_reason_as_a_line(tmp_path):
    _write(tmp_path, ["EF3", "EF4", "EF5"])
    res = gate.run_checks(gate.load(str(tmp_path)), baseline={})
    assert res.green, res.failures
    assert any("EF3" in ln and "in-kind gift" in ln for ln in res.lines)
    assert any("EF4" in ln and "SAMPLE-REPOINT" in ln for ln in res.lines)
    assert any(ln.startswith("[fold") and "staged=3" in ln for ln in res.lines)


def test_the_gate_skips_rows_the_baseline_holds(tmp_path):
    _write(tmp_path, ["EF7", "EF5"])
    res = gate.run_checks(gate.load(str(tmp_path)), baseline=_baseline())
    assert res.green, res.failures


def test_the_gate_reads_its_baseline_from_head_by_default(tmp_path, monkeypatch):
    calls = []

    def fake():
        calls.append(1)
        return {"EF2": ("RELATED_TO", "")}

    monkeypatch.setattr(gate, "head_baseline", fake)
    _write(tmp_path, ["EF2"])
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert calls and res.green, res.failures


def test_no_baseline_is_a_line_not_a_pass_over_every_row(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "head_baseline", lambda: None)
    monkeypatch.setattr(gate, "live_baseline", lambda: None)
    _write(tmp_path, ["EF2"])
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert any(ln.startswith("[fold") and "no baseline" in ln for ln in res.lines)


# --------------------------------------------------------------------------- #
# the orient line
# --------------------------------------------------------------------------- #
def test_the_orient_line_counts_unknownlink_routes_and_the_related_to_share(tmp_path, capsys):
    import ops_check as oc
    _write(tmp_path, ["EF2", "EF4", "EF5", "EF7"])
    share = oc.unknownlink_share(gate.load(str(tmp_path)))
    # RELATED_TO x3 route to UnknownLink; DONATED_TO Person -> Organization routes to Payment
    assert share == {"core": 4, "unknownlink": 3, "related_to": 3}
    oc.check_vocab(data_dir=tmp_path)
    out = capsys.readouterr().out
    assert "3 of 4 core edges" in out and "UnknownLink" in out and "RELATED_TO 3 (100%)" in out


def test_a_test_canon_is_not_a_stage_of_head_and_is_not_checked(tmp_path, monkeypatch):
    # a tmp canon whose ids HEAD holds under other verbs would read as all-staged; the leg says so instead
    monkeypatch.setattr(gate, "head_baseline",
                        lambda: {"edges_v2.csv": {"E%d" % i: ("OWNS", "") for i in range(10)},
                                 "edges_v2_leaf.csv": {}})
    _write(tmp_path, ["EF2"])
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green, res.failures
    assert any("not a stage of the committed canon" in ln and "0 of 10" in ln for ln in res.lines)


# =========================================================================== #
# where git cannot read HEAD, the fold leg reads the live canon's
# edge files at wt.paths.DATA as its baseline, and its line names the baseline it used. The
# stage-of-canon share test applies to that baseline as it does to HEAD. Only when neither can be
# read does the leg print the no-baseline line. Invented rows under tests/fixtures/vocab_fold/;
# the live directory is a tmp_path stand-in, never the canonical files.
# =========================================================================== #
def _live_dir(d, edge_ids):
    """A stand-in for wt.paths.DATA whose core edges are `edge_ids` from the fixture."""
    d.mkdir(parents=True, exist_ok=True)
    _write(d, edge_ids)
    return d


def test_live_baseline_reads_the_edge_files_at_the_data_dir(tmp_path):
    live = _live_dir(tmp_path / "live", ["EF2", "EF7"])
    base = gate.live_baseline(live)
    assert set(base) == {"edges_v2.csv", "edges_v2_leaf.csv"}
    assert base["edges_v2.csv"] == {"EF2": ("RELATED_TO", ""), "EF7": ("RELATED_TO", "")}
    assert base["edges_v2_leaf.csv"] == {"EL1": ("HOLDS_ASSET", "")}


def test_live_baseline_is_none_when_the_files_cannot_be_read(tmp_path):
    assert gate.live_baseline(tmp_path / "absent") is None


def test_live_baseline_defaults_to_wt_paths_data(tmp_path, monkeypatch):
    live = _live_dir(tmp_path / "live", ["EF7"])
    monkeypatch.setattr(gate.paths, "DATA", live)
    assert gate.live_baseline()["edges_v2.csv"] == {"EF7": ("RELATED_TO", "")}


def test_with_no_git_a_stage_is_checked_against_live_canon(tmp_path, monkeypatch):
    # the stage is live canon (EF7, EF5) plus one unreasoned fold (EF1): only EF1 is staged, and it is RED
    live = _live_dir(tmp_path / "live", ["EF7", "EF5"])
    monkeypatch.setattr(gate, "head_baseline", lambda: None)
    monkeypatch.setattr(gate.paths, "DATA", live)
    stage = tmp_path / "stage"
    stage.mkdir()
    _write(stage, ["EF7", "EF5", "EF1"])
    res = gate.run_checks(gate.load(str(stage)))
    assert not res.green
    fold = [f for f in res.failures if "fold" in f]
    assert len(fold) == 1 and "EF1" in fold[0] and "EF7" not in fold[0]
    assert any(ln.startswith("[fold edges core]") and "staged=1" in ln for ln in res.lines)


def test_the_fold_line_names_the_live_baseline(tmp_path, monkeypatch):
    live = _live_dir(tmp_path / "live", ["EF7", "EF5"])
    monkeypatch.setattr(gate, "head_baseline", lambda: None)
    monkeypatch.setattr(gate.paths, "DATA", live)
    stage = tmp_path / "stage"
    stage.mkdir()
    _write(stage, ["EF7", "EF5", "EF3"])
    res = gate.run_checks(gate.load(str(stage)))
    assert res.green, res.failures
    assert any(ln.startswith("[fold]") and "baseline=live canon" in ln for ln in res.lines)


def test_the_fold_line_names_the_head_baseline(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "head_baseline",
                        lambda: {"edges_v2.csv": {"EF2": ("RELATED_TO", "")}, "edges_v2_leaf.csv": {}})
    _write(tmp_path, ["EF2"])
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green, res.failures
    assert any(ln.startswith("[fold]") and "baseline=git HEAD" in ln for ln in res.lines)


def test_head_is_preferred_and_live_is_not_read_when_head_is(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(gate, "head_baseline",
                        lambda: {"edges_v2.csv": {"EF2": ("RELATED_TO", "")}, "edges_v2_leaf.csv": {}})
    monkeypatch.setattr(gate, "live_baseline", lambda: calls.append(1))
    _write(tmp_path, ["EF2"])
    gate.run_checks(gate.load(str(tmp_path)))
    assert calls == []


def test_gating_live_canon_against_itself_stages_nothing(tmp_path, monkeypatch):
    # the commit boundary's case with no git: the files compare to themselves and read staged=0
    live = _live_dir(tmp_path / "live", ["EF1", "EF2", "EF7"])
    monkeypatch.setattr(gate, "head_baseline", lambda: None)
    monkeypatch.setattr(gate.paths, "DATA", live)
    res = gate.run_checks(gate.load(str(live)))
    assert res.green, res.failures
    assert any(ln.startswith("[fold edges core]") and "staged=0" in ln for ln in res.lines)


def test_a_test_canon_is_not_a_stage_of_live_canon_and_is_not_checked(tmp_path, monkeypatch):
    live = tmp_path / "live"
    live.mkdir()
    pd.DataFrame({"edge_id": ["E%d" % i for i in range(10)], "relationship_canonical": ["OWNS"] * 10,
                  "amountUsd": [""] * 10}).to_csv(live / "edges_v2.csv", index=False)
    pd.DataFrame({"edge_id": [], "relationship_canonical": [], "amountUsd": []}).to_csv(
        live / "edges_v2_leaf.csv", index=False)
    monkeypatch.setattr(gate, "head_baseline", lambda: None)
    monkeypatch.setattr(gate.paths, "DATA", live)
    _write(tmp_path, ["EF2"])
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green, res.failures
    assert any("not a stage of the live canon" in ln and "0 of 10" in ln for ln in res.lines)
