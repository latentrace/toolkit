"""The lead ledger (wt.leads.ledger): the rules an append-only event log of leads must hold,
the derived state and rates, and the live file's header. Synthetic rows only; the one live read
is the committed inputs CSV, which is a ledger and not canon (the frozen-fixture rule is about data/*.csv).
"""
import csv
from pathlib import Path

import pytest

from wt.leads import ledger as L

_ROOT = Path(__file__).resolve().parents[1]


def _row(**kw):
    r = {f: "" for f in L.FIELDS}
    r.update({"row_id": "1", "ts": "2026-10-03T20:00:00Z", "lead_id": "bidder-opposes-one-bill",
              "action": "surface", "actor": "agent-live", "review_state": "unreviewed",
              "screen": "secondary-only-ties", "run_id": "secondary-only-ties-20261003T200000Z",
              "story": "A bidder has paid a lobbyist every quarter to oppose one bill.",
              "claim": "Harrow Mills is the only filer stating opposition to H.R.0000 and its successors.",
              "probe": "SELECT ... FROM edges_core WHERE ...",
              "scout_number": "14 quarters (unverified; re-derive before citing)",
              "boring_explanation": "A competitor lobbying against a rival's market entry is ordinary."})
    r.update(kw)
    return r


def _surface_then(*later):
    rows = [_row()]
    for i, kw in enumerate(later, start=2):
        kw = dict(kw)
        kw.setdefault("row_id", str(i))
        kw.setdefault("ts", f"2026-10-03T20:0{i}:00Z")
        rows.append(_row(**kw))
    return rows


def _editor(**kw):
    base = {"actor": "editor", "review_state": "acknowledged", "reviewed_by": "jkr",
            "reviewed_at": "2026-10-03T21:00:00Z", "reason": "the editor's one line",
            "story": "", "claim": "", "probe": "", "boring_explanation": "", "scout_number": ""}
    base.update(kw)
    return base


def test_a_clean_surface_row_passes():
    assert L.validate(L.FIELDS, [_row()]) == []


def test_header_is_exact():
    assert L.validate(L.FIELDS[:-1], [_row()]) == [f"header: expected {L.FIELDS}, found {L.FIELDS[:-1]}"]


def test_each_vocabulary_is_closed():
    for field in ("action", "actor", "review_state"):
        problems = L.validate(L.FIELDS, [_row(**{field: "maybe"})])
        assert any(f"{field} 'maybe'" in p for p in problems), field


def test_a_surface_row_carries_the_four_gate_fields():
    for f in L.SURFACE_FIELDS:
        problems = L.validate(L.FIELDS, [_row(**{f: ""})])
        assert any(f"a surface row carries {f}" in p for p in problems), f


def test_an_agent_may_surface_or_suppress_and_nothing_else():
    ok = _surface_then(dict(action="suppress-boring", reason="the base rate explains it"))
    assert L.validate(L.FIELDS, ok) == []
    for action in ("promote", "pass-boring", "pass-covered", "duplicate-of", "artifact", "overturn"):
        rows = _surface_then(dict(action=action, reason="x", case="job-x", overturns="1" if action == "overturn" else ""))
        problems = L.validate(L.FIELDS, rows)
        assert any("the autonomy boundary clause 2" in p for p in problems), action


def test_an_editor_row_is_born_acknowledged_with_a_signature():
    rows = _surface_then(_editor(action="pass-boring"))
    assert L.validate(L.FIELDS, rows) == []
    rows = _surface_then(_editor(action="pass-boring", review_state="unreviewed", reviewed_by="", reviewed_at=""))
    assert any("born acknowledged" in p for p in L.validate(L.FIELDS, rows))
    rows = _surface_then(_editor(action="pass-boring", reviewed_by=""))
    assert any("carries reviewed_by" in p for p in L.validate(L.FIELDS, rows))


def test_a_decision_needs_a_reason_and_a_surfaced_lead():
    rows = _surface_then(_editor(action="pass-covered", reason=""))
    assert any("carries a reason" in p for p in L.validate(L.FIELDS, rows))
    rows = _surface_then(_editor(action="pass-covered", lead_id="never-surfaced"))
    assert any("no earlier row surfaced" in p for p in L.validate(L.FIELDS, rows))


def test_a_promote_names_its_case():
    rows = _surface_then(_editor(action="promote", case=""))
    assert any("a promote names its case" in p for p in L.validate(L.FIELDS, rows))
    rows = _surface_then(_editor(action="promote", case="SAMPLE-CASE"))
    assert L.validate(L.FIELDS, rows) == []


def test_overturn_points_at_an_earlier_row_on_the_same_lead():
    rows = _surface_then(dict(action="suppress-boring", reason="base rate"),
                         _editor(action="overturn", overturns="2", reason="the base rate was computed on the wrong denominator"))
    assert L.validate(L.FIELDS, rows) == []
    bad = _surface_then(dict(action="suppress-boring", reason="base rate"),
                        _editor(action="overturn", overturns="9", reason="x"))
    assert any("names the row_id of an earlier row" in p for p in L.validate(L.FIELDS, bad))
    other = _surface_then(dict(lead_id="another-lead", story="s", claim="c", probe="p", boring_explanation="b"),
                          _editor(action="overturn", overturns="2", reason="x"))
    assert any("different lead" in p for p in L.validate(L.FIELDS, other))
    stray = _surface_then(_editor(action="pass-boring", overturns="1"))
    assert any("overturns is set on a pass-boring row" in p for p in L.validate(L.FIELDS, stray))


def test_row_ids_increase_down_the_file():
    rows = _surface_then(_editor(action="pass-boring"))
    rows[1]["row_id"] = "1"
    assert any("duplicate row_id" in p or "must increase" in p for p in L.validate(L.FIELDS, rows))


def test_state_follows_the_latest_live_decision():
    rows = _surface_then(dict(action="suppress-covered", reason="Roll Call, 2023-02-14"),
                         _editor(action="overturn", overturns="2", reason="the article is about a different member"),
                         _editor(action="promote", case="JOB-1", row_id="4"))
    st = L.state(rows)
    lead = st["bidder-opposes-one-bill"]
    assert lead["disposition"] == "promote" and lead["case"] == "JOB-1" and lead["actor"] == "editor"
    awaiting = L.state([_row()])["bidder-opposes-one-bill"]
    assert awaiting["disposition"] is None


def test_rates_count_overturns_per_actor_and_action():
    rows = _surface_then(dict(action="suppress-covered", reason="Roll Call, 2023-02-14"),
                         _editor(action="overturn", overturns="2", reason="wrong member"))
    r = L.rates(rows)
    assert r[("agent-live", "suppress-covered")] == {"n": 1, "acknowledged": 0, "overturned": 1}
    # the editor's overturn read the lead, so the surface row before it is acknowledged
    assert r[("agent-live", "surface")] == {"n": 1, "acknowledged": 1, "overturned": 0}
    assert r[("editor", "overturn")]["acknowledged"] == 1
    # the suppression was overturned, so the lead is back on the desk awaiting triage
    assert "1 lead(s), 1 awaiting triage, 0 unreviewed agent action(s), 3 row(s)" == L.posture(rows)


def test_an_editor_row_acknowledges_the_agent_rows_before_it_on_the_same_lead():
    agent_only = _surface_then(dict(action="suppress-boring", reason="the 278-T reports the sale"))
    assert L.effective_review(agent_only) == {"1": "unreviewed", "2": "unreviewed"}
    assert "2 unreviewed agent action(s)" in L.posture(agent_only)
    agreed = agent_only + [_row(**_editor(action="pass-boring", row_id="3", ts="2026-10-03T22:00:00Z",
                                           reason="agreed: sold before any decision in the window"))]
    assert L.effective_review(agreed) == {"1": "acknowledged", "2": "acknowledged", "3": "acknowledged"}
    r = L.rates(agreed)
    assert r[("agent-live", "suppress-boring")] == {"n": 1, "acknowledged": 1, "overturned": 0}
    assert "0 unreviewed agent action(s)" in L.posture(agreed)
    # a later editor row on ANOTHER lead reviews nothing here
    other = agent_only + [_row(**_editor(action="pass-boring", row_id="3", lead_id="another-lead",
                                          story="s", claim="c", probe="p", boring_explanation="b"))]
    other[-1]["action"] = "surface"; other[-1]["actor"] = "agent-live"; other[-1]["review_state"] = "unreviewed"
    other[-1]["reviewed_by"] = other[-1]["reviewed_at"] = ""
    other.append(_row(**_editor(action="pass-boring", row_id="4", lead_id="another-lead", ts="2026-10-03T23:00:00Z")))
    assert L.validate(L.FIELDS, other) == []
    assert L.effective_review(other)["1"] == "unreviewed" and L.effective_review(other)["3"] == "acknowledged"


def test_append_refuses_a_breach_and_writes_nothing(tmp_path):
    p = tmp_path / "lead_ledger.csv"
    L.append(_row(), path=p)
    with pytest.raises(ValueError):
        L.append(_row(row_id="", action="promote", actor="agent-auto", reason="x", case="y"), path=p)
    rows = list(csv.DictReader(open(p, encoding="utf-8", newline="")))
    assert len(rows) == 1 and rows[0]["action"] == "surface"
    L.append(_editor(lead_id="bidder-opposes-one-bill", action="pass-boring", ts="2026-10-03T21:00:00Z"), path=p)
    rows = list(csv.DictReader(open(p, encoding="utf-8", newline="")))
    assert [r["row_id"] for r in rows] == ["1", "2"]


def test_cli_exit_codes(tmp_path, capsys):
    p = tmp_path / "lead_ledger.csv"
    L.append(_row(), path=p)
    assert L.main(["--path", str(p), "--state", "--rates"]) == 0
    out = capsys.readouterr().out
    assert "awaiting triage" in out and "agent-live surface: 1 row(s)" in out
    p.write_text(",".join(L.FIELDS) + "\n" + ",".join(["1", "2026-10-03", "x", "promote", "agent-auto",
                 "unreviewed"] + [""] * 13) + "\n", encoding="utf-8")
    assert L.main(["--path", str(p)]) == 1


def test_the_live_ledger_validates():
    header, rows = L.load(_ROOT / "inputs" / "leads" / "lead_ledger.csv")
    assert L.validate(header, rows) == []


def test_cycle_report_prints_the_lead_desk_block(capsys, tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("cycle_report", _ROOT / "tools" / "loops" / "cycle_report.py")
    cr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cr)
    rows = _surface_then(dict(action="suppress-covered", reason="Roll Call, 2023-02-14"),
                         _editor(action="overturn", overturns="2", reason="wrong member"))
    cr.print_lead_block(L.rates(rows))
    out = capsys.readouterr().out
    assert "LEAD DESK" in out and "agent-live suppress-covered: 1 row(s), 0 acknowledged, 1 overturned" in out
    cr.print_lead_block({})
    assert "no rows yet" in capsys.readouterr().out
    assert cr.lead_ledger_rates(tmp_path / "no-ledger-yet.csv") == {}      # a missing file is no rows
    live = cr.lead_ledger_rates(_ROOT / "inputs" / "leads" / "lead_ledger.csv")
    assert all(isinstance(k, tuple) and set(c) == {"n", "acknowledged", "overturned"} for k, c in live.items())


# ---------------------------------------------------------------- the --add CLI (2026-10-04)

def _add(p, *args):
    return L.main(["--path", str(p), "--add", *args])


def test_cli_add_writes_a_surface_row_then_a_decision(tmp_path, capsys):
    p = tmp_path / "lead_ledger.csv"
    rc = _add(p, "surface", "--lead-id", "bidder-opposes-one-bill", "--screen", "secondary-only-ties",
              "--run-id", "secondary-only-ties-20261003T200000Z", "--story", "A casino paid a lobbyist.",
              "--claim", "Harrow Mills is the only filer opposing H.R.0000.", "--probe", "SELECT 1",
              "--scout-number", "14 quarters (unverified)", "--boring-explanation", "Competitors lobby.",
              "--ts", "2026-10-04T10:00:00Z")
    assert rc == 0
    out = capsys.readouterr().out
    assert "WROTE row 1" in out and "1 lead(s), 1 awaiting triage" in out
    rc = _add(p, "suppress-boring", "--lead-id", "bidder-opposes-one-bill",
              "--reason", "the base rate explains it", "--notes", "prior-coverage search 2026-10-04: none found")
    assert rc == 0
    rows = list(csv.DictReader(open(p, encoding="utf-8", newline="")))
    assert [r["row_id"] for r in rows] == ["1", "2"]
    assert rows[0]["actor"] == "agent-live" and rows[0]["review_state"] == "unreviewed" and rows[0]["ts"] == "2026-10-04T10:00:00Z"
    assert rows[1]["action"] == "suppress-boring" and rows[1]["reason"] == "the base rate explains it"
    assert rows[1]["ts"].endswith("Z") and rows[1]["reviewed_by"] == "" and rows[1]["notes"].startswith("prior-coverage")


def test_cli_add_refuses_a_breach_and_writes_nothing(tmp_path, capsys):
    p = tmp_path / "lead_ledger.csv"
    L.append(_row(), path=p)
    rc = _add(p, "promote", "--lead-id", "bidder-opposes-one-bill", "--reason", "x", "--case", "JOB-1")
    assert rc == 1
    assert "the autonomy boundary clause 2" in capsys.readouterr().out
    rows = list(csv.DictReader(open(p, encoding="utf-8", newline="")))
    assert len(rows) == 1
    rc = _add(p, "suppress-boring", "--lead-id", "bidder-opposes-one-bill")      # no reason
    assert rc == 1 and len(list(csv.DictReader(open(p, encoding="utf-8", newline="")))) == 1


def test_cli_add_editor_row_is_born_acknowledged_with_its_signer(tmp_path):
    p = tmp_path / "lead_ledger.csv"
    L.append(_row(), path=p)
    rc = _add(p, "promote", "--lead-id", "bidder-opposes-one-bill", "--reason", "open it",
              "--case", "JOB-1", "--actor", "editor", "--reviewed-by", "jkr")
    assert rc == 0
    row = list(csv.DictReader(open(p, encoding="utf-8", newline="")))[-1]
    assert row["review_state"] == "acknowledged" and row["reviewed_by"] == "jkr" and row["reviewed_at"].endswith("Z")
    rc = _add(p, "overturn", "--lead-id", "bidder-opposes-one-bill", "--overturns", "2",
              "--reason", "the case was opened on the wrong filer", "--actor", "editor", "--reviewed-by", "jkr")
    assert rc == 0
    # an editor row without its signer is refused before anything is written
    n = len(list(csv.DictReader(open(p, encoding="utf-8", newline=""))))
    rc = _add(p, "pass-boring", "--lead-id", "bidder-opposes-one-bill", "--reason", "x", "--actor", "editor")
    assert rc == 1 and len(list(csv.DictReader(open(p, encoding="utf-8", newline="")))) == n
