"""Canaries for the per-job state JSON (tools/loops/job_state.py).

All IO rides tmp_path roots -- throwaway paths, never a live checkpoint, never live
canonical. The properties proven here are the convention's load-bearing
claims: init refuses to clobber a live checkpoint; a patch merges in place and can
NEVER silently drop an unmentioned key (the SKILL.state paper's dominant open-weight
failure mode, 68% premature overwrite/deletion); null deletes; nested dicts merge
recursively; a top-level key outside the job's declared schema fails closed; writes
are atomic and valid JSON after every patch.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import job_state as js  # noqa

FIELDS = ("cursor", "tested_hypotheses", "open_anomalies")


def test_init_creates_null_schema(tmp_path):
    p = js.init_state("JOB-A", FIELDS, root=tmp_path)
    assert p == tmp_path / "work" / "job_state" / "JOB-A.json"
    env = json.loads(p.read_text(encoding="utf-8"))
    assert env["job"] == "JOB-A"
    assert env["step"] == 0
    assert env["schema"] == sorted(FIELDS)
    assert env["state"] == {f: None for f in FIELDS}
    assert env["updated_utc"]


def test_init_refuses_live_checkpoint(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    with pytest.raises(FileExistsError):
        js.init_state("JOB-A", FIELDS, root=tmp_path)


def test_init_refuses_empty_schema(tmp_path):
    with pytest.raises(ValueError):
        js.init_state("JOB-A", (), root=tmp_path)


def test_load_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        js.load_state("NOPE", root=tmp_path)


def test_patch_merges_without_dropping_unmentioned_keys(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    js.patch_state("JOB-A", {"cursor": 10}, root=tmp_path)
    env = js.patch_state("JOB-A", {"tested_hypotheses": ["h1"]}, root=tmp_path)
    assert env["state"]["cursor"] == 10  # untouched key survives every patch
    assert env["state"]["tested_hypotheses"] == ["h1"]
    assert env["step"] == 2


def test_patch_null_deletes(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    js.patch_state("JOB-A", {"cursor": 10}, root=tmp_path)
    env = js.patch_state("JOB-A", {"cursor": None}, root=tmp_path)
    assert "cursor" not in env["state"]


def test_patch_nested_dict_merges_recursively(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    js.patch_state("JOB-A", {"open_anomalies": {"a": 1, "b": 2}}, root=tmp_path)
    env = js.patch_state("JOB-A", {"open_anomalies": {"b": None, "c": 3}}, root=tmp_path)
    assert env["state"]["open_anomalies"] == {"a": 1, "c": 3}


def test_patch_unknown_top_level_key_fails_closed(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    with pytest.raises(KeyError):
        js.patch_state("JOB-A", {"curzor": 1}, root=tmp_path)


def test_patch_non_dict_fails_closed(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    with pytest.raises(TypeError):
        js.patch_state("JOB-A", ["not", "a", "dict"], root=tmp_path)


def test_patch_unserializable_value_fails_closed_and_leaves_state_intact(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    js.patch_state("JOB-A", {"cursor": 10}, root=tmp_path)
    with pytest.raises(TypeError):
        js.patch_state("JOB-A", {"tested_hypotheses": object()}, root=tmp_path)
    env = js.load_state("JOB-A", root=tmp_path)
    assert env["state"]["cursor"] == 10 and env["step"] == 1


def test_file_is_valid_json_after_every_patch(tmp_path):
    js.init_state("JOB-A", FIELDS, root=tmp_path)
    for i in range(5):
        js.patch_state("JOB-A", {"cursor": i}, root=tmp_path)
        json.loads(js.state_path("JOB-A", root=tmp_path).read_text(encoding="utf-8"))


def test_job_id_slug_shared_with_shard_logs(tmp_path):
    p = js.init_state("job/with spaces", FIELDS, root=tmp_path)
    assert p.name == "job-with-spaces.json"


def test_cli_init_patch_show(tmp_path, capsys):
    js.main(["--root", str(tmp_path), "--job", "JOB-C", "init",
             "cursor", "tested_hypotheses"])
    js.main(["--root", str(tmp_path), "--job", "JOB-C", "patch",
             json.dumps({"cursor": 7})])
    js.main(["--root", str(tmp_path), "--job", "JOB-C", "show"])
    env = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert env["state"]["cursor"] == 7 and env["step"] == 1
