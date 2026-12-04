"""Tests for orient.handoff_view_dir / newest_handoff -- the cloud lane's clean-tree
orient. Observed that day: orient folded other sessions' stanza
shards into one tracked and four new Session_Handoff files at the start of a cloud
session, the harness's stop hook then refused every turn end on the dirty tree,
and neither committing other jobs' merges (scoped commits) nor discarding them
was the session's call. The cloud lane (CLAUDE_CODE_REMOTE=true) then merged into the
gitignored work/handoff_view/ and the pointer read the view.

An earlier job moved the local checkout to the view too. No day file has been
committed since 2026-09-22 (#112): jobs commit their stanza shards, and the Cowork lane that read
the folded tree is retired. The in-tree fold would leave untracked day files in the
tree, and a clean-tree pre-flight fails on them. The currency
readers (ops_check, punchlist) date the newest record from the stanza folders as well, since
no day file is tracked for later days. Root scripts -> load by path (repo idiom)."""
import importlib.util
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


orient = _load("orient", _ROOT / "orient.py")


def test_view_dir_in_every_lane(tmp_path):
    view = tmp_path / "work" / "handoff_view"
    assert orient.handoff_view_dir(tmp_path) == view
    assert orient.handoff_view_dir(tmp_path, {"CLAUDE_CODE_REMOTE": "true"}) == view
    assert orient.handoff_view_dir(tmp_path, {}) == view       # the local checkout: never in-tree


def _shard(root, d):
    p = root / "docs" / "session-handoffs" / "stanzas" / d / "JOB.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("## Keyboard session, JOB\n", encoding="utf-8")
    return p


def test_ops_check_currency_reads_the_stanza_folders(tmp_path):
    ops = _load("ops_check_view", _ROOT / "ops_check.py")
    _day(tmp_path / "docs" / "session-handoffs", "2026-09-22")
    _shard(tmp_path, "2026-10-05")
    d, _f = ops.newest_handoff(tmp_path)
    assert d.isoformat() == "2026-10-05"


def test_punchlist_window_starts_at_the_newest_stanza(tmp_path):
    pl = _load("punchlist_view", _ROOT / "tools" / "punchlist.py")
    _day(tmp_path / "docs" / "session-handoffs", "2026-09-22")
    _shard(tmp_path, "2026-10-04")
    (tmp_path / "docs" / "session-handoffs" / "stanzas" / "not-a-date").mkdir()
    assert pl._newest_handoff_date(tmp_path) == "2026-10-04"


def _day(folder, d, text="x\n"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / ("Session_Handoff_%s.md" % d)
    p.write_text(text, encoding="utf-8")
    return p


def test_newest_handoff_prefers_the_view_on_the_same_date(tmp_path):
    tracked, view = tmp_path / "docs" / "session-handoffs", tmp_path / "work" / "handoff_view"
    _day(tracked, "2026-09-22")
    _day(tracked, "2026-09-25")
    v25 = _day(view, "2026-09-25")
    d, f = orient.newest_handoff([tracked, view])
    assert (d.isoformat(), f) == ("2026-09-25", v25)


def test_newest_handoff_takes_a_view_only_date(tmp_path):
    tracked, view = tmp_path / "docs" / "session-handoffs", tmp_path / "work" / "handoff_view"
    _day(tracked, "2026-09-22")
    v26 = _day(view, "2026-09-26")
    d, f = orient.newest_handoff([tracked, view])
    assert (d.isoformat(), f) == ("2026-09-26", v26)


def test_newest_handoff_keeps_a_newer_tracked_date_and_skips_a_missing_view(tmp_path):
    tracked, view = tmp_path / "docs" / "session-handoffs", tmp_path / "work" / "handoff_view"
    t27 = _day(tracked, "2026-09-27")
    _day(view, "2026-09-26")
    assert orient.newest_handoff([tracked, view])[1] == t27
    assert orient.newest_handoff([tracked, tmp_path / "absent"])[1] == t27


def test_a_fresh_clone_merge_prints_a_count_and_the_newest_names():
    """a fresh clone folds every committed shard, and orient named each one:
    565 names, 18,793 characters, at the top of every remote session. The line gives the count and the
    newest few; the view folder holds the rest."""
    merged = [("2026-09-%02d" % (i % 28 + 1), "JOB-%03d.md" % i) for i in range(565)]
    line = orient.shard_merge_line(merged, "the view work/handoff_view/")
    assert line.startswith("  565 stanza shards merged into the view work/handoff_view/")
    assert len(line) < 400
    assert "2026-09-05/JOB-564.md" in line and "JOB-000.md" not in line
    assert "(+559 earlier)" in line


def test_a_small_merge_still_names_every_shard():
    merged = [("2026-11-16", "A.md"), ("2026-11-16", "B.md")]
    line = orient.shard_merge_line(merged, "the dated handoff")
    assert line == "  stanza shards merged into the dated handoff: 2026-11-16/A.md, 2026-11-16/B.md"
