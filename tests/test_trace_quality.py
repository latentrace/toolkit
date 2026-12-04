"""Contract tests for wt.sources.adsb.trace_quality: the readsb per-point flags
and the quality block a cited trace carries. The fixture is synthetic: 19 points in two legs, one
planted twelve-minute gap, four multilaterated points, two stale points and one new-leg bit."""
import csv
import json
import pathlib

from wt.sources.adsb import trace_quality as tq

FIX = pathlib.Path(__file__).parent / "fixtures" / "trace_quality" / "trace_gap.csv"


def _points():
    with open(FIX, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_each_flag_bit_decodes_alone_and_combined():
    assert tq.decode_flags(0) == {"stale": False, "new_leg": False, "geometric_vrate": False, "geometric_alt": False}
    assert tq.decode_flags(1)["stale"] and not tq.decode_flags(1)["new_leg"]
    assert tq.decode_flags(2)["new_leg"]
    assert tq.decode_flags(4)["geometric_vrate"]
    assert tq.decode_flags(8)["geometric_alt"]
    assert tq.decode_flags(15) == {"stale": True, "new_leg": True, "geometric_vrate": True, "geometric_alt": True}
    assert tq.decode_flags("3") == tq.decode_flags(3)
    assert not any(tq.decode_flags(None).values()) and not any(tq.decode_flags("x").values())


def test_the_planted_trace_returns_its_known_numbers():
    q = tq.quality(_points())
    assert q["points"] == 19 and q["legs"] == 2 and q["leg_source"] == "aggregator bit"
    assert q["tracked_minutes"] == 28.0
    assert (q["gap_count"], q["gap_minutes_total"], q["longest_gap_minutes"]) == (1, 12.0, 12.0)
    assert q["coverage_pct"] == 57.1
    assert q["stale_pct"] == 10.5 and q["mlat_pct"] == 21.1
    assert q["unparsed"] == 0


def test_time_between_legs_is_not_a_gap():
    pts = _points()
    for p in pts:
        p["flags"] = "0"
    q = tq.quality(pts)
    assert q["legs"] == 1 and q["leg_source"] == "none in this trace"
    assert q["gap_count"] == 2 and q["longest_gap_minutes"] == 24.0


def test_the_gap_threshold_is_strict_and_settable():
    pts = [{"timestamp": t} for t in (0, 300, 660)]       # steps of 5 and 6 minutes
    q = tq.quality(pts)
    assert (q["gap_count"], q["longest_gap_minutes"]) == (1, 6.0)
    assert tq.quality(pts, gap_minutes=7)["gap_count"] == 0


def test_epoch_seconds_and_iso_read_the_same():
    iso = tq.quality([{"timestamp": "2026-09-07T07:00:00Z"}, {"timestamp": "2026-09-07T07:10:00+00:00"}])
    epoch = tq.quality([{"timestamp": "1788764400"}, {"timestamp": 1788765000}])
    assert iso["tracked_minutes"] == epoch["tracked_minutes"] == 10.0
    assert iso["gap_count"] == epoch["gap_count"] == 1


def test_an_empty_trace_has_an_empty_block_and_no_notes():
    assert tq.quality([]) == {}
    assert tq.notes({}) == []


def test_unreadable_timestamps_are_counted_not_guessed():
    q = tq.quality([{"timestamp": "2026-09-07T07:00:00Z"}, {"timestamp": "yesterday"}, {"timestamp": ""}])
    assert q["points"] == 1 and q["unparsed"] == 2


def test_the_notes_never_claim_a_landing():
    text = " ".join(tq.notes(tq.quality(_points()))).lower()
    assert "gap" in text and "multilaterated" in text and "stale" in text
    assert "land" not in text.replace("not a landing", "")


def test_the_cli_prints_the_block_as_json(capsys):
    assert tq.main([str(FIX), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["quality"]["gap_count"] == 1 and out["notes"]


def test_the_cli_takes_other_column_names(tmp_path, capsys):
    p = tmp_path / "t.csv"
    p.write_text("when,src\n2026-09-07T07:00:00Z,mlat\n2026-09-07T07:01:00Z,adsb\n", encoding="utf-8")
    assert tq.main([str(p), "--ts-col", "when", "--source-col", "src", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["quality"]["mlat_pct"] == 50.0


def test_the_cli_refuses_a_trace_with_no_readable_point(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("timestamp\n\n", encoding="utf-8")
    assert tq.main([str(p)]) == 2
