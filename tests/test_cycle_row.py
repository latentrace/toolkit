"""the cycle row's clock and usage read from a session transcript
(tools/context_cost.py::timing, tools/loops/cycle_row.py::derive). Frozen synthetic transcripts
only; no live data."""
import importlib.util as _ilu
import json
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(relpath, name):
    spec = _ilu.spec_from_file_location(name, _ROOT / relpath)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cc = _load("tools/context_cost.py", "context_cost")
row_mod = _load("tools/loops/cycle_row.py", "cycle_row")
cr = _load("tools/loops/cycle_report.py", "cycle_report")


def test_the_close_out_reads_this_sessions_transcript_not_the_newest(tmp_path, monkeypatch):
    """a close-out took the newest transcript in the project folder, another
    session's, and logged its figures. find_transcript now reads the file CLAUDE_CODE_SESSION_ID names."""
    import os
    folder = tmp_path / "projects" / cc.repo_slug(row_mod.ROOT)
    folder.mkdir(parents=True)
    mine, other = folder / "s-mine.jsonl", folder / "s-other.jsonl"
    for i, p in enumerate((mine, other)):
        p.write_text("{}\n", encoding="utf-8")
        os.utime(p, (1000 + i, 1000 + i))           # the other session wrote last
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-mine")
    assert row_mod.find_transcript(cc) == mine


def _t(sec):
    return "2026-11-19T10:%02d:%02d.000Z" % (sec // 60, sec % 60)


def _assistant(sec, mid, blocks, tokens=1000):
    return {"type": "assistant", "timestamp": _t(sec), "sessionId": "sess-1",
            "message": {"id": mid, "model": "claude-opus-5-5", "content": blocks,
                        "usage": {"input_tokens": 10, "cache_read_input_tokens": tokens,
                                  "cache_creation_input_tokens": 0, "output_tokens": 5}}}


def _user(sec, content, **kw):
    r = {"type": "user", "timestamp": _t(sec), "sessionId": "sess-1", "message": {"content": content}}
    r.update(kw)
    return r


def _result(sec, tid):
    return _user(sec, [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}])


# A session: launched by a notification at 0s; the model calls a tool 0-30s (two calls in
# parallel, 10-30s and 15-25s); ends its turn at 40s; a person replies at 100s (60s wait); the
# model asks a question at 110s answered at 170s (60s wait); ends at 180s; a notification wakes
# it at 300s (120s idle, nobody typed); last row 310s.
TRANSCRIPT = [
    _user(0, "launch brief", origin={"kind": "task-notification"}),
    _assistant(10, "m1", [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}},
                          {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "x"}}]),
    _result(25, "t2"),
    _result(30, "t1"),
    _assistant(40, "m2", [{"type": "text", "text": "done for now"}], tokens=2000),
    _user(100, "please also do Y"),
    _assistant(110, "m3", [{"type": "tool_use", "id": "t3", "name": "AskUserQuestion", "input": {}}]),
    _result(170, "t3"),
    _assistant(180, "m4", [{"type": "text", "text": "ok"}], tokens=3000),
    _user(300, [{"type": "text", "text": "worker restarted"}], isMeta=True),
    _assistant(310, "m5", [{"type": "text", "text": "nothing to do"}], tokens=2500),
]


def test_timing_splits_the_wall_into_wait_tools_idle_and_model():
    t = cc.timing(TRANSCRIPT)
    assert t["start"] == "2026-11-19T10:00:00" and t["end"] == "2026-11-19T10:05:10"
    assert t["wall_seconds"] == 310
    assert t["wait_seconds"] == 120          # 40->100 before the typed message, 110->170 the question
    assert t["tool_seconds"] == 20           # union of 10-30 and 10-25, counted once
    assert t["idle_seconds"] == 120          # 180->300 before the notification nobody typed
    assert t["model_seconds"] == 50
    assert t["human_turns"] == 1 and t["session_id"] == "sess-1"


def test_derive_and_build_make_a_row_the_shard_writer_accepts(tmp_path):
    d = row_mod.derive(TRANSCRIPT, cc)
    assert d["requests"] == "5" and d["tokens"] == "3010" and d["model_id"] == "claude-opus-5-5"
    assert d["tier"] == "frontier" and d["wait_secs"] == "120" and d["date"] == "2026-11-19"
    row = row_mod.build(d, job="JOB-X", capability="loop-engineering", outcome="succeeded",
                        stage="delivered")
    assert cr.validate_rows([row]) == [] and cr.validate_cycle_economics([row]) == []
    p, written = cr.write_shard_row(row, root=tmp_path)
    assert written["run_id"] == "JOB-X.2026-11-19" and p.name == "JOB-X.csv"


def test_cycle_row_cli_reads_a_transcript_and_writes_the_shard(tmp_path, capsys):
    tr = tmp_path / "s.jsonl"
    tr.write_text("\n".join(json.dumps(r) for r in TRANSCRIPT) + "\n", encoding="utf-8")
    rc = row_mod.main(["--job", "JOB-Y", "--capability", "c", "--outcome", "partial",
                       "--transcript", str(tr), "--root", str(tmp_path)])
    assert rc == 0
    text = (tmp_path / "inputs" / "cycle_log" / "JOB-Y.csv").read_text(encoding="utf-8")
    assert "JOB-Y.2026-11-19" in text and "wait 120s" in capsys.readouterr().out


def test_tier_follows_the_model_family():
    assert row_mod.tier_for("claude-sonnet-5-5") == "mid"
    assert row_mod.tier_for("claude-haiku-5-5") == "cheap"
    assert row_mod.tier_for("claude-fable-5-2") == "frontier"
    assert row_mod.tier_for("") == ""


def test_closeout_fills_the_derived_half_and_keeps_what_was_typed():
    co = _load("tools/closeout.py", "closeout")
    base = co.build_cycle_row(run_id="J.2026-11-19", job="J", capability="c", outcome="succeeded",
                              tokens="999", model_id="typed-model", tier="mid", date="2026-11-19")
    out = co.with_transcript(base, transcript_rows=TRANSCRIPT)
    assert out["tokens"] == "999" and out["model_id"] == "typed-model" and out["tier"] == "mid"
    assert out["start_ts"] == "2026-11-19T10:00:00" and out["wait_secs"] == "120"
    assert co.cycle_report.validate_cycle_economics([out]) == []


def test_remote_closeout_cycle_step_wants_a_committed_derived_row(tmp_path):
    import subprocess
    rc_mod = _load("tools/remote_closeout.py", "remote_closeout")

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "canary@example.org")
    git("config", "user.name", "canary")
    (tmp_path / "README").write_text("x\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    stanza = "docs/session-handoffs/stanzas/2026-11-19/JOB-Z.md"
    assert rc_mod.cycle_step(tmp_path, "docs/session-handoffs/stanzas/2026-11-18/JOB-Z.md")[1].startswith(
        "CYCLE: not read")
    bad, line = rc_mod.cycle_step(tmp_path, stanza)
    assert bad and line.startswith("CYCLE: RED")
    typed = row_mod.build({"date": "2026-11-19", "start_ts": "2026-11-19T10:00", "end_ts": "2026-11-19T11:00",
                           "tokens": "1", "model_id": "m", "tier": "mid"},
                          job="JOB-Z", capability="c", outcome="succeeded")
    cr.write_shard_row(typed, root=tmp_path)
    git("add", "-A")
    git("commit", "-q", "-m", "typed row")
    assert "typed, not derived" in rc_mod.cycle_step(tmp_path, stanza)[1]
    derived = row_mod.build(row_mod.derive(TRANSCRIPT, cc), job="JOB-Z", capability="c", outcome="succeeded")
    cr.write_shard_row(derived, root=tmp_path)
    git("add", "-A")
    git("commit", "-q", "-m", "derived row")
    bad, line = rc_mod.cycle_step(tmp_path, stanza)
    assert not bad and line.startswith("CYCLE: GREEN") and "wait on a person 120s" in line


def test_a_message_typed_while_a_tool_runs_is_tool_time_not_wait():
    rows = [
        _user(0, "launch", origin={"kind": "task-notification"}),
        _assistant(10, "m1", [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "x"}}]),
        _user(50, "also do Y"),                    # typed while t1 runs
        _result(100, "t1"),
        _assistant(110, "m2", [{"type": "text", "text": "done"}]),
    ]
    t = cc.timing(rows)
    assert t["wait_seconds"] == 0 and t["tool_seconds"] == 90 and t["human_turns"] == 1


def test_remote_closeout_cycle_step_wants_the_row_of_the_stanzas_own_day(tmp_path):
    import subprocess
    rc_mod = _load("tools/remote_closeout.py", "remote_closeout")

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "canary@example.org")
    git("config", "user.name", "canary")
    derived = row_mod.build(row_mod.derive(TRANSCRIPT, cc), job="JOB-Z", capability="c", outcome="succeeded")
    cr.write_shard_row(derived, root=tmp_path)                 # dated 2026-11-19
    git("add", "-A")
    git("commit", "-q", "-m", "row of the 19th")
    assert rc_mod.cycle_step(tmp_path, "docs/session-handoffs/stanzas/2026-11-19/JOB-Z.md")[1].startswith("CYCLE: GREEN")
    bad, line = rc_mod.cycle_step(tmp_path, "docs/session-handoffs/stanzas/2026-11-20/JOB-Z.md")
    assert bad and "dated 2026-11-20" in bad[0]


def test_remote_closeout_cycle_step_reads_the_one_row_of_a_run_that_crossed_midnight(tmp_path):
    """a run that closed out before and after midnight UTC keeps one row, dated
    the first day. A stanza dated either day of its span finds it; a day outside the span does not."""
    import subprocess
    rc_mod = _load("tools/remote_closeout.py", "remote_closeout")

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "canary@example.org")
    git("config", "user.name", "canary")
    derived = row_mod.build(row_mod.derive(TRANSCRIPT, cc), job="JOB-Z", capability="c", outcome="succeeded")
    first = dict(derived, date="2026-11-29", start_ts="2026-11-29T23:18:13", end_ts="2026-11-29T23:42:39")
    cr.write_shard_row(first, root=tmp_path)
    cr.write_shard_row(dict(first, date="2026-11-30", end_ts="2026-11-30T00:08:53"), root=tmp_path)
    shard = (tmp_path / "inputs" / "cycle_log" / "JOB-Z.csv").read_text(encoding="utf-8").splitlines()
    assert len(shard) == 2, shard                                   # the header and one row
    git("add", "-A")
    git("commit", "-q", "-m", "one run, two close-outs")
    for day in ("2026-11-29", "2026-11-30"):
        bad, line = rc_mod.cycle_step(tmp_path, "docs/session-handoffs/stanzas/%s/JOB-Z.md" % day)
        assert not bad and line.startswith("CYCLE: GREEN"), (day, bad, line)
    bad, line = rc_mod.cycle_step(tmp_path, "docs/session-handoffs/stanzas/2026-12-01/JOB-Z.md")
    assert bad and "dated 2026-12-01" in bad[0]
