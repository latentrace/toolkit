"""SAMPLE-LOGS:
per-session sharded bookkeeping, merged at orient. Covers tools/loops/shard_logs.py
(loaded by path, the repo idiom for tools/loops) and the closeout.py stanza-shard
handoff acceptance. no live data: everything runs on tmp_path; no live canonical,
no live bookkeeping files.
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


sl = _load("tools/loops/shard_logs.py", "shard_logs")
co = _load("tools/closeout.py", "closeout")

ROW = {"date": "2026-07-13", "job": "JOB-A", "lesson_type": "commit-scope",
       "delta": "lesson text", "source": "FINDINGS"}


# ------------------------------------------------------------------- slug ----
def test_slug_sanitizes_and_refuses_empty():
    assert sl.slug("SAMPLE-LOGS") == "SAMPLE-LOGS"
    assert sl.slug("a b/c\\d:e") == "a-b-c-d-e"
    with pytest.raises(ValueError):
        sl.slug("///")


# ---------------------------------------------------------- deltas shards ----
def test_append_deltas_shard_creates_headered_file_and_appends(tmp_path):
    p = sl.append_deltas_shard("JOB-A", ROW, tmp_path)
    assert p == tmp_path / "inputs" / "deltas" / "JOB-A.csv"
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "date,job,lesson_type,delta,source,red_before,green_after"
    assert len(lines) == 2
    sl.append_deltas_shard("JOB-A", dict(ROW, delta="second"), tmp_path)
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and lines.count("date,job,lesson_type,delta,source,red_before,green_after") == 1


def test_read_deltas_rows_merges_legacy_then_shards(tmp_path):
    (tmp_path / "inputs").mkdir(parents=True)
    (tmp_path / "inputs" / "deltas_log.csv").write_text(
        "date,job,lesson_type,delta,source\n2026-07-01,LEGACY,other,old row,X\n",
        encoding="utf-8")
    sl.append_deltas_shard("JOB-B", dict(ROW, job="JOB-B"), tmp_path)
    sl.append_deltas_shard("JOB-A", ROW, tmp_path)
    rows = sl.read_deltas_rows(tmp_path)
    # legacy first, then shards sorted by filename (JOB-A before JOB-B)
    assert [r["job"] for r in rows] == ["LEGACY", "JOB-A", "JOB-B"]


def test_read_deltas_rows_no_files(tmp_path):
    assert sl.read_deltas_rows(tmp_path) == []


def test_compact_deltas_folds_and_removes_shards(tmp_path):
    (tmp_path / "inputs").mkdir(parents=True)
    legacy = tmp_path / "inputs" / "deltas_log.csv"
    legacy.write_text("date,job,lesson_type,delta,source\n2026-07-01,LEGACY,other,old,X\n",
                      encoding="utf-8")
    before = legacy.read_text(encoding="utf-8")
    sl.append_deltas_shard("JOB-A", ROW, tmp_path)
    folded, removed = sl.compact_deltas(tmp_path)
    assert (folded, removed) == (1, 1)
    text = legacy.read_text(encoding="utf-8")
    assert text.startswith(before)          # prior bytes preserved exactly
    assert "JOB-A" in text
    assert not (tmp_path / "inputs" / "deltas" / "JOB-A.csv").exists()
    assert sl.compact_deltas(tmp_path) == (0, 0)   # idempotent when drained


# --------------------------------------------------------- RUNNING shards ----
_BLOCK = ("| job | %s |\n| brief | b |\n| status | RUNNING |\n")


def test_render_running_merges_legacy_and_shards(tmp_path):
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "RUNNING.md").write_text(_BLOCK % "OLD-JOB", encoding="utf-8")
    d = tmp_path / "work" / "running"
    d.mkdir()
    (d / "NEW-JOB.md").write_text(_BLOCK % "NEW-JOB", encoding="utf-8")
    out = sl.render_running(tmp_path)
    assert "OLD-JOB" in out and "NEW-JOB" in out
    assert out.index("OLD-JOB") < out.index("NEW-JOB")   # legacy first, deterministic
    assert "running/NEW-JOB.md" in out              # shard provenance label


def test_render_running_empty_when_nothing_exists(tmp_path):
    assert sl.render_running(tmp_path) == ""


def test_flip_running_any_prefers_shard_then_legacy(tmp_path):
    (tmp_path / "work").mkdir()
    legacy = tmp_path / "work" / "RUNNING.md"
    legacy.write_text(_BLOCK % "JOB-X", encoding="utf-8")
    d = tmp_path / "work" / "running"
    d.mkdir()
    shard = d / "JOB-X.md"
    shard.write_text(_BLOCK % "JOB-X", encoding="utf-8")
    assert sl.flip_running_any("JOB-X", "DONE", tmp_path) == "shard"
    assert "| status | DONE |" in shard.read_text(encoding="utf-8")
    assert "| status | RUNNING |" in legacy.read_text(encoding="utf-8")  # untouched
    shard.unlink()
    assert sl.flip_running_any("JOB-X", "DONE", tmp_path) == "legacy"
    assert "| status | DONE |" in legacy.read_text(encoding="utf-8")
    legacy.unlink()
    assert sl.flip_running_any("JOB-X", "DONE", tmp_path) is None


# -------------------------------------------------- handoff stanza shards ----
def _stanza(tmp_path, date, job, body="## Terminal session, %s\n\ncontent\n"):
    p = sl.handoff_stanza_path(date, job, tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body % job, encoding="utf-8")
    return p


def test_merge_creates_dated_handoff_and_is_idempotent(tmp_path):
    _stanza(tmp_path, "2026-07-13", "JOB-A")
    merged = sl.merge_handoff_stanzas(tmp_path)
    assert merged == [("2026-07-13", "JOB-A.md")]
    handoff = tmp_path / "docs" / "session-handoffs" / "Session_Handoff_2026-07-13.md"
    text = handoff.read_text(encoding="utf-8")
    assert text.startswith("# Session Handoff — 2026-07-13")
    assert "Terminal session, JOB-A" in text
    before = handoff.read_bytes()
    assert sl.merge_handoff_stanzas(tmp_path) == []      # second run: no-op
    assert handoff.read_bytes() == before                # byte-stable


def test_merge_appends_to_existing_handoff_preserving_prefix(tmp_path):
    base = tmp_path / "docs" / "session-handoffs"
    base.mkdir(parents=True)
    handoff = base / "Session_Handoff_2026-07-13.md"
    handoff.write_text("# Session Handoff — 2026-07-13\n\n## 0. Exact next actions\n- x",
                       encoding="utf-8")               # note: no trailing newline
    prior = handoff.read_text(encoding="utf-8")
    _stanza(tmp_path, "2026-07-13", "JOB-B")
    sl.merge_handoff_stanzas(tmp_path)
    text = handoff.read_text(encoding="utf-8")
    assert text.startswith(prior)                        # heal-then-append, prefix intact
    assert "Terminal session, JOB-B" in text
    assert "\n- x\n" in text                             # healed newline, no gluing


def test_merge_multiple_shards_deterministic_order_and_date_filter(tmp_path):
    _stanza(tmp_path, "2026-07-13", "JOB-B")
    _stanza(tmp_path, "2026-07-13", "JOB-A")
    _stanza(tmp_path, "2026-07-12", "JOB-C")
    merged = sl.merge_handoff_stanzas(tmp_path, "2026-07-13")
    assert merged == [("2026-07-13", "JOB-A.md"), ("2026-07-13", "JOB-B.md")]
    assert not (tmp_path / "docs" / "session-handoffs"
                / "Session_Handoff_2026-07-12.md").exists()
    merged = sl.merge_handoff_stanzas(tmp_path)          # sweep the rest
    assert merged == [("2026-07-12", "JOB-C.md")]


def test_merge_into_view_dir_leaves_the_tracked_tree_untouched(tmp_path):
    # The cloud lane's orient: the merged day handoffs go to a
    # gitignored view, so a session never starts on a dirty tree. The view is seeded from
    # the committed day file and carries every shard it lacks; the tracked file keeps its
    # bytes and a date with no tracked file gets none.
    base = tmp_path / "docs" / "session-handoffs"
    base.mkdir(parents=True)
    tracked = base / "Session_Handoff_2026-07-13.md"
    tracked.write_text("# Session Handoff — 2026-07-13\n\n## 0. Exact next actions\n- x\n",
                       encoding="utf-8")
    before = tracked.read_bytes()
    _stanza(tmp_path, "2026-07-13", "JOB-A")
    _stanza(tmp_path, "2026-07-14", "JOB-B")
    view = tmp_path / "work" / "handoff_view"
    merged = sl.merge_handoff_stanzas(tmp_path, out_dir=view)
    assert merged == [("2026-07-13", "JOB-A.md"), ("2026-07-14", "JOB-B.md")]
    assert tracked.read_bytes() == before
    assert not (base / "Session_Handoff_2026-07-14.md").exists()
    # Bytes to bytes: write_text leaves CRLF on Windows, and read_text would fold the view's
    # CRLF to LF, so a str comparison failed there although the view held the exact bytes.
    view_bytes = (view / "Session_Handoff_2026-07-13.md").read_bytes()
    assert view_bytes.startswith(before)
    assert "Terminal session, JOB-A" in view_bytes.decode("utf-8")
    assert "Terminal session, JOB-B" in (view / "Session_Handoff_2026-07-14.md").read_text(
        encoding="utf-8")


def test_merge_into_view_dir_is_idempotent_and_follows_the_tracked_file(tmp_path):
    base = tmp_path / "docs" / "session-handoffs"
    base.mkdir(parents=True)
    tracked = base / "Session_Handoff_2026-07-13.md"
    tracked.write_text("# Session Handoff — 2026-07-13\n", encoding="utf-8")
    _stanza(tmp_path, "2026-07-13", "JOB-A")
    view = tmp_path / "work" / "handoff_view"
    sl.merge_handoff_stanzas(tmp_path, out_dir=view)
    out = view / "Session_Handoff_2026-07-13.md"
    first = out.read_bytes()
    assert sl.merge_handoff_stanzas(tmp_path, out_dir=view) == []   # no-op
    assert out.read_bytes() == first
    # a pull that grows the committed day file reaches the view on the next orient
    tracked.write_text("# Session Handoff — 2026-07-13\n\nnew committed line\n",
                       encoding="utf-8")
    assert sl.merge_handoff_stanzas(tmp_path, out_dir=view) == []   # shard already shown
    assert "new committed line" in out.read_text(encoding="utf-8")
    assert "Terminal session, JOB-A" in out.read_text(encoding="utf-8")


def test_merge_into_view_dir_writes_nothing_when_the_tracked_file_is_complete(tmp_path):
    _stanza(tmp_path, "2026-07-13", "JOB-A")
    sl.merge_handoff_stanzas(tmp_path)                    # the local checkout folded it
    view = tmp_path / "work" / "handoff_view"
    assert sl.merge_handoff_stanzas(tmp_path, out_dir=view) == []
    assert not view.exists()


# ------------------------------------------------- closeout handoff check ----
def test_handoff_in_scope_accepts_stanza_shard():
    assert co.handoff_in_scope(
        ["docs/session-handoffs/stanzas/2026-07-13/JOB-A.md"]) is True
    assert co.handoff_in_scope(
        ["docs\\session-handoffs\\stanzas\\2026-07-13\\JOB-A.md"]) is True
    assert co.handoff_in_scope(["tools/x.py"]) is False


# A shard edited after its fold (a stanza marked superseded by hand, in the shard and again in the
# handoff). The fold records a hash of what it folded, so the next
# merge can tell which side changed: a changed shard over an untouched fold replaces it; a fold edited in
# the handoff (the same-day re-close rewrites its "Exact next actions") is left as edited; both changed is
# a conflict, reported and not overwritten; a fold without a hash (older than this) is never refolded,
# because nothing says which side was edited. A refold that trusted the shard would drop hand edits
# made in the handoff.

def _handoff(tmp_path):
    return tmp_path / "docs" / "session-handoffs" / "Session_Handoff_2026-07-13.md"


def test_a_changed_shard_over_an_untouched_fold_is_refolded_once(tmp_path):
    p = _stanza(tmp_path, "2026-07-13", "JOB-A", body="## Terminal session, %s\n\nfirst version\n")
    _stanza(tmp_path, "2026-07-13", "JOB-B")
    sl.merge_handoff_stanzas(tmp_path)
    p.write_text("## Terminal session, JOB-A\n\nsecond version\n", encoding="utf-8")
    assert sl.merge_handoff_stanzas(tmp_path) == [("2026-07-13", "JOB-A.md")]
    text = _handoff(tmp_path).read_text(encoding="utf-8")
    assert "second version" in text and "first version" not in text
    assert text.count("Terminal session, JOB-A") == 1 and "Terminal session, JOB-B" in text
    before = _handoff(tmp_path).read_bytes()
    assert sl.merge_handoff_stanzas(tmp_path) == []
    assert _handoff(tmp_path).read_bytes() == before
    assert sl.fold_conflicts(tmp_path) == []


def test_a_fold_edited_in_the_handoff_is_kept_and_a_double_edit_is_a_conflict(tmp_path):
    p = _stanza(tmp_path, "2026-07-13", "JOB-A", body="## Terminal session, %s\n\n1. next: run it\n")
    sl.merge_handoff_stanzas(tmp_path)
    h = _handoff(tmp_path)
    h.write_text(h.read_text(encoding="utf-8").replace("1. next: run it", "1. DONE: ran it"), encoding="utf-8")
    assert sl.merge_handoff_stanzas(tmp_path) == []          # shard unchanged: the hand edit stands
    assert "DONE: ran it" in h.read_text(encoding="utf-8")
    p.write_text("## Terminal session, JOB-A\n\n1. next: run it twice\n", encoding="utf-8")
    assert sl.merge_handoff_stanzas(tmp_path) == []          # both changed: nothing overwritten
    assert "DONE: ran it" in h.read_text(encoding="utf-8")
    assert sl.fold_conflicts(tmp_path) == [("2026-07-13", "JOB-A.md")]


def test_a_fold_without_a_hash_is_never_refolded(tmp_path):
    base = tmp_path / "docs" / "session-handoffs"
    base.mkdir(parents=True)
    mk = sl._marker("2026-07-13", "JOB-A.md")
    _handoff(tmp_path).write_text("# Session Handoff — 2026-07-13\n\n%s\n\n## Terminal session, JOB-A\n\nold\n"
                                  % mk, encoding="utf-8")
    _stanza(tmp_path, "2026-07-13", "JOB-A", body="## Terminal session, %s\n\nnew\n")
    assert sl.merge_handoff_stanzas(tmp_path) == []
    assert "\nold\n" in _handoff(tmp_path).read_text(encoding="utf-8")


# ------------------------------------------------------------ cycle shards ----
# SAMPLE-SHARDS (2026-11-19): each job writes inputs/cycle_log/<job>.csv; the readers take the
# legacy log plus the shards. The close condition of the open loop: two parallel close-outs land
# with no merge conflict.
import subprocess  # noqa

cr = _load("tools/loops/cycle_report.py", "cycle_report")

LEGACY = ("run_id,job,capability,lane,date,start_ts,end_ts,touches,retries,stall_reason,outcome,stage,"
          "success_signal,failure_signal,note,brief_quality,rounds,tokens,model_id,tier,prompt_sha\n"
          "R001,OLD,c,keyboard,2026-11-01,,,,,,succeeded,,NONE,NONE,,,,,,,\n"
          "R002,OTHER,c,keyboard,2026-11-02,,,,,,succeeded,,NONE,NONE,,,,,,,\n")


def _row(job, **kw):
    r = {"job": job, "capability": "loop-engineering", "lane": "cloud", "date": "2026-11-19",
         "start_ts": "2026-11-19T07:00:00", "end_ts": "2026-11-19T08:00:00", "outcome": "succeeded",
         "success_signal": "NONE", "failure_signal": "NONE", "tokens": "200000",
         "model_id": "claude-opus-5-5", "tier": "frontier", "session_id": "s-" + job,
         "requests": "40", "model_secs": "1800", "tool_secs": "600", "wait_secs": "1200",
         "human_turns": "2", "read_tokens": "4000000"}
    r.update(kw)
    return r


def test_cycle_run_id_is_job_and_date_and_steps_past_a_taken_one():
    assert sl.cycle_run_id("SAMPLE-SHARDS", "2026-11-19") == "SAMPLE-SHARDS.2026-11-19"
    assert sl.cycle_run_id("A B", "2026-11-19", taken={"A-B.2026-11-19"}) == "A-B.2026-11-19.2"


def test_view_reads_a_repeated_legacy_record_once_and_qualifies_a_colliding_id(tmp_path):
    log = tmp_path / "inputs" / "cycle_log.csv"
    log.parent.mkdir(parents=True)
    log.write_text(LEGACY + LEGACY.split("\n", 1)[1]
                   + "R002,THIRD,c,keyboard,2026-11-03,,,,,,succeeded,,NONE,NONE,,,,,,,\n", encoding="utf-8")
    rep = {}
    rows = sl.read_cycle_rows(tmp_path, report=rep)
    assert [r["run_id"] for r in rows] == ["R001", "R002", "R002.THIRD"]
    assert rep["repeated_records_dropped"] == 2 and rep["ids_qualified"] == [("R002", "R002.THIRD")]
    assert cr.duplicate_run_ids(rows) == []
    assert log.read_text(encoding="utf-8").count("R002,OTHER") == 2      # the file keeps its values


def test_write_shard_row_derives_the_id_validates_and_replaces_its_own_row(tmp_path):
    p, row = cr.write_shard_row(_row("JOB-A"), root=tmp_path)
    assert p == tmp_path / "inputs" / "cycle_log" / "JOB-A.csv"
    assert row["run_id"] == "JOB-A.2026-11-19"
    cr.write_shard_row(_row("JOB-A", wait_secs="1500"), root=tmp_path)     # a re-run refreshes
    back = sl.read_cycle_rows(tmp_path)
    assert len(back) == 1 and back[0]["wait_secs"] == "1500"
    assert p.read_text(encoding="utf-8").splitlines()[0] == ",".join(cr.SHARD_HEADER)
    with pytest.raises(ValueError):
        cr.write_shard_row(_row("JOB-A", wait_secs="soon"), root=tmp_path)
    with pytest.raises(ValueError):
        cr.write_shard_row(_row(""), root=tmp_path)


def test_a_second_close_out_of_the_same_run_after_midnight_replaces_its_row(tmp_path):
    """a transcript's figures run from its first timestamp, so a close-out at
    23:42 UTC and another at 00:08 UTC are one run. The later row replaces the earlier one and keeps its run id
    and date; a row of the same session whose start differs (a new transcript window) is a run of its own."""
    first = _row("JOB-A", date="2026-11-29", start_ts="2026-11-29T23:18:13", end_ts="2026-11-29T23:42:39",
                 requests="118", read_tokens="25604557")
    p, _ = cr.write_shard_row(first, root=tmp_path)
    later = _row("JOB-A", date="2026-11-30", start_ts="2026-11-29T23:18:13", end_ts="2026-11-30T00:08:53",
                 requests="165", read_tokens="41785561")
    _p, written = cr.write_shard_row(later, root=tmp_path)
    back = sl.read_cycle_rows(tmp_path)
    assert len(back) == 1
    assert (back[0]["run_id"], back[0]["date"]) == ("JOB-A.2026-11-29", "2026-11-29")
    assert (back[0]["end_ts"], back[0]["requests"], back[0]["read_tokens"]) == (
        "2026-11-30T00:08:53", "165", "41785561")
    assert written["run_id"] == "JOB-A.2026-11-29"
    # the keyboard caller passes its own run id; the same run still lands on the one row
    cr.write_shard_row(dict(later, run_id="JOB-A.2026-11-30", requests="170"), root=tmp_path)
    back = sl.read_cycle_rows(tmp_path)
    assert [(r["run_id"], r["requests"]) for r in back] == [("JOB-A.2026-11-29", "170")]
    # a new window of the same session (shape) is kept beside it
    resumed = _row("JOB-A", date="2026-11-30", start_ts="2026-11-30T12:44:00", end_ts="2026-11-30T13:04:00")
    cr.write_shard_row(resumed, root=tmp_path)
    assert sorted(r["run_id"] for r in sl.read_cycle_rows(tmp_path)) == ["JOB-A.2026-11-29", "JOB-A.2026-11-30"]


def test_another_run_closing_out_the_same_job_the_same_day_takes_the_next_id(tmp_path):
    """the keyboard close-out passes `<job>.<date>` as its run id, so a
    second session closing out the same job that day replaced the first session's row. A row of another session
    now steps to `.2`, and that session's own re-run refreshes `.2`."""
    cr.write_shard_row(_row("JOB-A", session_id="s-one"), root=tmp_path)
    second = _row("JOB-A", session_id="s-two", run_id="JOB-A.2026-11-19", start_ts="2026-11-19T12:00:00",
                  end_ts="2026-11-19T12:30:00", requests="70")
    assert cr.shard_run_id(second, root=tmp_path) == "JOB-A.2026-11-19.2"
    _p, written = cr.write_shard_row(second, root=tmp_path)
    assert written["run_id"] == "JOB-A.2026-11-19.2"
    back = {r["run_id"]: r for r in sl.read_cycle_rows(tmp_path)}
    assert sorted(back) == ["JOB-A.2026-11-19", "JOB-A.2026-11-19.2"]
    assert (back["JOB-A.2026-11-19"]["session_id"], back["JOB-A.2026-11-19"]["requests"]) == ("s-one", "40")
    # the second run closing out again refreshes its own row and leaves the first alone
    assert cr.shard_run_id(dict(second, requests="75"), root=tmp_path) == "JOB-A.2026-11-19.2"
    cr.write_shard_row(dict(second, requests="75"), root=tmp_path)
    assert {r["run_id"]: r["requests"] for r in sl.read_cycle_rows(tmp_path)} == {
        "JOB-A.2026-11-19": "40", "JOB-A.2026-11-19.2": "75"}



def test_a_retry_of_the_same_session_with_a_typed_clock_refreshes_its_row(tmp_path):
    """A typed --wall-minutes derives start_ts from "now", so a retry two minutes later carries
    a new start with the same session. That is the same run closing out again, not another run: the row is
    refreshed under its id, and no `.2` is added. Only a different session steps the id."""
    first = _row("JOB-A", session_id="s-one", run_id="JOB-A.2026-11-19", start_ts="2026-11-19T08:09:00",
                 end_ts="2026-11-19T08:29:00", requests="70")
    cr.write_shard_row(first, root=tmp_path)
    retry = dict(first, start_ts="2026-11-19T08:11:00", end_ts="2026-11-19T08:31:00", requests="72")
    assert cr.shard_run_id(retry, root=tmp_path) == "JOB-A.2026-11-19"
    cr.write_shard_row(retry, root=tmp_path)
    assert [(r["run_id"], r["requests"]) for r in sl.read_cycle_rows(tmp_path)] == [("JOB-A.2026-11-19", "72")]


def test_a_row_that_names_no_session_still_refreshes_by_its_id(tmp_path):
    """With no session id on either row the write cannot tell a re-run from another run, so it keeps the rule it
    had: the row with the same id is replaced."""
    cr.write_shard_row(_row("JOB-A", session_id=""), root=tmp_path)
    cr.write_shard_row(_row("JOB-A", session_id="", wait_secs="1500"), root=tmp_path)
    back = sl.read_cycle_rows(tmp_path)
    assert [(r["run_id"], r["wait_secs"]) for r in back] == [("JOB-A.2026-11-19", "1500")]


def _git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check)


def test_two_branches_close_out_in_parallel_and_merge_with_no_conflict(tmp_path):
    repo = tmp_path / "repo"
    (repo / "inputs").mkdir(parents=True)
    (repo / "inputs" / "cycle_log.csv").write_text(LEGACY, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    for job in ("JOB-A", "JOB-B"):                  # both branch from the same main
        _git(repo, "checkout", "-q", "-b", "claude/" + job.lower(), "main")
        p, _ = cr.write_shard_row(_row(job), root=repo)
        _git(repo, "add", str(p))
        _git(repo, "commit", "-q", "-m", job)
    _git(repo, "checkout", "-q", "main")
    for job in ("JOB-A", "JOB-B"):
        merged = _git(repo, "merge", "--no-edit", "-q", "claude/" + job.lower(), check=False)
        assert merged.returncode == 0, merged.stdout + merged.stderr
    assert _git(repo, "diff", "--name-only", "--diff-filter=U").stdout == ""
    rows = sl.read_cycle_rows(repo)
    assert [r["run_id"] for r in rows] == ["R001", "R002", "JOB-A.2026-11-19", "JOB-B.2026-11-19"]
    assert cr.validate_rows(rows) == [] and cr.duplicate_run_ids(rows) == []
    assert (repo / "inputs" / "cycle_log.csv").read_text(encoding="utf-8") == LEGACY


def test_the_old_way_two_appends_to_the_one_log_conflict(tmp_path):
    """The failure the shards remove: both branches append the next R-number to the one file."""
    repo = tmp_path / "repo"
    log = repo / "inputs" / "cycle_log.csv"
    log.parent.mkdir(parents=True)
    log.write_text(LEGACY, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "canary@example.org")
    _git(repo, "config", "user.name", "canary")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    for job in ("JOB-A", "JOB-B"):
        _git(repo, "checkout", "-q", "-b", job, "main")
        cr.append_row(dict(_row(job), run_id="R003"), path=log)
        _git(repo, "commit", "-q", "-am", job)
    _git(repo, "checkout", "-q", "main")
    assert _git(repo, "merge", "-q", "JOB-A", check=False).returncode == 0
    assert _git(repo, "merge", "-q", "JOB-B", check=False).returncode != 0


def test_write_cycle_view_unions_the_columns(tmp_path):
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs" / "cycle_log.csv").write_text(LEGACY, encoding="utf-8")
    cr.write_shard_row(_row("JOB-A"), root=tmp_path)
    p, rows, rep = sl.write_cycle_view(tmp_path)
    head = p.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert head == cr.SHARD_HEADER and len(rows) == 3 and rep["shards"] == 1


# --- the signature sidecar keeps each record once -------------------
# .gitattributes merges inputs/deltas_signature.csv as a union, so a branch that already holds a row and
# merges a main holding the same row elsewhere ends with the record twice. The readers key it, so no count
# moved, but the file grew 14 exact repeats on main before anyone looked.

def test_dedupe_signatures_keeps_the_header_and_the_last_copy_of_each_record(tmp_path):
    p = tmp_path / "inputs" / "deltas_signature.csv"
    p.parent.mkdir(parents=True)
    head = ",".join(sl.SIGNATURE_HEADER)
    a = "2026-11-29,JOB-A,aaaaaaaaaaaa,,jkr,deltas_add --caught-by"
    b = "2026-11-29,JOB-B,bbbbbbbbbbbb,,self-probe,deltas_add --caught-by"
    b_retyped = "2026-11-29,JOB-B,bbbbbbbbbbbb,premise-unverified,self-probe,deltas_add --caught-by"
    p.write_text("\n".join([head, a, b, a, b_retyped, b, ""]), encoding="utf-8", newline="\n")
    before = sl.read_signatures(tmp_path)
    assert sl.dedupe_signatures(tmp_path) == 2
    assert p.read_text(encoding="utf-8").split("\n") == [head, a, b_retyped, b, ""]
    assert sl.read_signatures(tmp_path) == before       # the later same-key row still wins (keeping the
    #                                                     first copy would have let b_retyped win here)
    assert sl.dedupe_signatures(tmp_path) == 0           # idempotent
    assert sl.dedupe_signatures(tmp_path / "absent") == 0


