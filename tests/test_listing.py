"""Pins for wt.sources._base.listing -- a release's file listing, snapshotted when a job first reads
it and diffed on the next look (method card M2, a conference session's notes;
after the AP, which caught files removed from a release after posting). A file that
vanishes or is replaced under the same address is a data event, surfaced and never dropped; a
listing that collapses is a broken fetch, not a real zero.

the frozen-fixture rule: tmp_path only, no canon, no network.
"""
import csv

from wt.sources._base import listing as ls


def _row(name, sha, url=None, size=100, date="2026-09-01", type_="", container=""):
    return {"name": name, "url": url or f"https://example.gov/release/{name}", "bytes": str(size),
            "sha256": sha, "date": date, "type": type_, "container": container}


def test_diff_surfaces_added_removed_and_replaced():
    prior = [_row("a.pdf", "aa"), _row("b.pdf", "bb"), _row("c.pdf", "cc")]
    current = [_row("a.pdf", "aa"), _row("b.pdf", "b2"), _row("d.pdf", "dd")]
    d = ls.diff_listings(current, prior)
    assert [r["name"] for r in d["added"]] == ["d.pdf"]
    assert [r["name"] for r in d["removed"]] == ["c.pdf"]           # taken from the prior listing
    assert [(x["prior"]["sha256"], x["current"]["sha256"]) for x in d["replaced"]] == [("bb", "b2")]
    assert [r["name"] for r in d["unchanged"]] == ["a.pdf"]


def test_replaced_falls_back_to_size_when_a_hash_is_missing():
    prior = [_row("a.pdf", "", size=100)]
    current = [_row("a.pdf", "", size=120)]
    assert len(ls.diff_listings(current, prior)["replaced"]) == 1
    assert ls.diff_listings([_row("a.pdf", "", size=100)], prior)["replaced"] == []


def test_health_treats_a_collapse_as_a_broken_fetch():
    assert ls.health(10, 0)[0] == "first_run"
    assert ls.health(0, 10)[0] == "STOP"
    assert ls.health(4, 10)[0] == "STOP"
    assert ls.health(9, 10)[0] == "WARN"
    assert ls.health(11, 10)[0] == "OK"


def test_profile_counts_by_month_and_type_before_reading():
    rows = [_row("a.pdf", "1", date="2019-07-08"), _row("b.PDF", "2", date="2019-07-30"),
            _row("c.mp4", "3", date=""), _row("d", "4", date="2020-01-02", type_="image")]
    p = ls.profile(rows)
    assert p["by_month"] == {"2019-07": 2, "2020-01": 1, "(no date)": 1}
    assert p["by_type"] == {"pdf": 2, "mp4": 1, "image": 1}


def test_listing_round_trips_with_fixed_columns_utf8_and_lf(tmp_path):
    path = tmp_path / "listing_2026-09-29.csv"
    ls.write_listing(path, [_row("Ürkunde.pdf", "ab", container="https://example.gov/release")])
    raw = path.read_bytes()
    assert b"\r\n" not in raw
    with open(path, encoding="utf-8", newline="") as fh:
        assert next(csv.reader(fh)) == ls.LISTING_COLUMNS
    back = ls.read_listing(path)
    assert back[0]["name"] == "Ürkunde.pdf" and back[0]["container"] == "https://example.gov/release"


def test_report_leads_with_what_went_missing():
    prior = [_row("a.pdf", "aa"), _row("gone.pdf", "gg")]
    current = [_row("a.pdf", "a2"), _row("new.pdf", "nn")]
    d = ls.diff_listings(current, prior)
    text = ls.render_report(d, ls.health(len(current), len(prior)), ls.profile(current), "DOJ release")
    assert text.index("gone.pdf") < text.index("new.pdf")
    assert "Removed since the last listing" in text and "Replaced under the same address" in text
    assert "added=1, removed=1, replaced=1, unchanged=0" in text


def test_cli_exit_code_flags_a_data_event(tmp_path):
    p, c = tmp_path / "prior.csv", tmp_path / "current.csv"
    ls.write_listing(p, [_row("a.pdf", "aa"), _row("b.pdf", "bb")])
    ls.write_listing(c, [_row("a.pdf", "aa"), _row("b.pdf", "bb")])
    assert ls.main(["diff", str(p), str(c)]) == 0
    ls.write_listing(c, [_row("a.pdf", "aa"), _row("b.pdf", "b2"), _row("x.pdf", "xx")])
    assert ls.main(["diff", str(p), str(c)]) == 1                    # replaced: investigate
    ls.write_listing(c, [])
    assert ls.main(["diff", str(p), str(c), "--out", str(tmp_path / "r.md")]) == 3   # collapse: STOP
    assert "STOP" in (tmp_path / "r.md").read_text(encoding="utf-8")
