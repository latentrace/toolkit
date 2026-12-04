"""tools/loops/render_stage.py -- the generic staging + gated-apply script as a repo
tool with a renderer (a hydration job's retro, 2026-09-09: the template lived in a
session scratchpad, so its two defects, the merged preview re-adding prerequisite rows
already in canon and the CHANGELOG append flipping the file to LF, had no test).

no live data: the rendered module is loaded by path under tmp_path with its prerequisite
reader monkeypatched; no canon read or write (the functions under test are pure or
tmp-scoped).
"""
import importlib.util as _ilu
import pathlib

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(relpath, name):
    spec = _ilu.spec_from_file_location(name, _ROOT / relpath)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs = _load("tools/loops/render_stage.py", "render_stage")


def _render(**over):
    kw = dict(job="TEST-RUN", jobdir="test_run", kickoff="Kickoff_TEST-RUN_2026-09-09.md",
              after=["work/prereq_run"], baktag="testrun", date="2026-09-09")
    kw.update(over)
    return rs.render(**kw)


def _load_rendered(tmp_path):
    d = tmp_path / "work" / "test_run"
    d.mkdir(parents=True)
    p = d / "stage.py"
    p.write_text(_render(), encoding="utf-8")
    return _load(str(p), "stage_rendered_%s" % tmp_path.name)


def test_rendered_script_compiles_with_no_placeholder_left():
    text = _render()
    compile(text, "stage.py", "exec")
    assert "__" + "JOB__" not in text and "__" + "AFTER__" not in text
    assert 'JOB = "TEST-RUN"' in text
    assert 'AFTER = ["work/prereq_run"]' in text
    assert '.bak.testrun' in text


def test_virtual_canon_skips_prerequisite_rows_already_in_canon(tmp_path, monkeypatch):
    m = _load_rendered(tmp_path)
    canon = {"nodes_v2.csv": [["id", "name"], ["O1", "a"], ["O2", "b"]],
             "documents_v2.csv": [["id", "title"], ["S1", "t"]]}
    monkeypatch.setattr(m, "after_adds", lambda: {"nodes_v2.csv": [["O2", "b"], ["O3", "c"]],
                                                   "documents_v2.csv": [["S2", "u"]]})
    v = m.virtual_canon(canon)
    assert [r[0] for r in v["nodes_v2.csv"]] == ["id", "O1", "O2", "O3"]
    assert [r[0] for r in v["documents_v2.csv"]] == ["id", "S1", "S2"]
    assert canon["nodes_v2.csv"] == [["id", "name"], ["O1", "a"], ["O2", "b"]]   # input untouched


def test_changelog_append_keeps_crlf_and_is_idempotent(tmp_path):
    m = _load_rendered(tmp_path)
    cl = tmp_path / "CHANGELOG.md"
    prior = b"# CHANGELOG\r\n\r\n## [2026-01-01] old\r\nbody\r\n"
    cl.write_bytes(prior)
    entry = "## [2026-09-09] TEST-RUN: hydrated\nDetails line."
    assert m.append_changelog_entry(cl, entry) is True
    b = cl.read_bytes()
    assert b.startswith(prior)
    assert b[len(prior):] == b"\r\n## [2026-09-09] TEST-RUN: hydrated\r\nDetails line.\r\n"
    assert m.append_changelog_entry(cl, entry) is False       # already present: no rewrite
    assert cl.read_bytes() == b


def test_cli_renders_into_the_work_dir(tmp_path):
    out = tmp_path / "work" / "new_run" / "stage.py"
    rs.main(["--job", "NEW-RUN", "--jobdir", "new_run", "--kickoff", "Kickoff_NEW-RUN_2026-09-09.md",
             "--after", "work/a,work/b", "--baktag", "newrun", "--root", str(tmp_path)])
    text = out.read_text(encoding="utf-8")
    assert 'AFTER = ["work/a", "work/b"]' in text
    with pytest.raises(SystemExit):
        rs.main(["--job", "NEW-RUN", "--jobdir", "new_run", "--kickoff", "k.md",
                 "--baktag", "newrun", "--root", str(tmp_path)])   # refuses to overwrite
