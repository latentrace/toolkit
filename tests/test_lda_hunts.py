"""Canaries for wt.sources.lda.lda_hunts: the deterministic hunts
behind six story shapes, run over the LDA driver's staged tables. The fixture under
tests/fixtures/lda_hunts/ is hand-made and fictional: every registrant, client and lobbyist is
invented, and each hunt has one planted positive and one planted near miss, so a hunt that finds
nothing on it is broken, never a result (the known-answer rule). the frozen-fixture rule: no canon, no network."""
import csv
import json
import pathlib

import pytest

from wt.sources.lda import lda_hunts as lh

FIX = pathlib.Path(__file__).parent / "fixtures" / "lda_hunts"


def _rows(name):
    with open(FIX / name, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def tables():
    return _rows("filings.csv"), _rows("activities.csv"), _rows("foreign_and_affiliated.csv")


def _by(rows, key="filing_uuid"):
    return {r[key]: r for r in rows}


def test_peer_anomalies_flag_both_sides_of_a_filers_own_baseline(tables):
    filings, _, _ = tables
    out = lh.peer_anomalies(filings)
    got = _by(out)
    assert got["F-A11"]["direction"] == "high" and float(got["F-A11"]["ratio_to_median"]) > 10
    assert got["F-A12"]["direction"] == "low" and float(got["F-A12"]["ratio_to_median"]) < 0.1
    # BETA's 90,000 is extreme against a tight group and still under a doubling: not a lead
    assert "F-B06" not in got
    # too few peers in the second quarter, so the amendment pair is never scored against itself
    assert "F-A13" not in got and "F-A14" not in got
    for r in out:
        assert r["filing_document_url"].endswith("/print/") and json.loads(r["query_json"])["measure"] == "income"


def test_the_fold_change_floor_can_be_lowered_and_the_tight_group_then_shows(tables):
    filings, _, _ = tables
    assert "F-B06" in _by(lh.peer_anomalies(filings, min_ratio=1.0))


def test_one_shot_whale_is_a_singleton_in_the_top_percentile(tables):
    filings, _, _ = tables
    out = lh.one_shot_whales(filings)
    names = {r["group_key"] for r in out}
    assert names == {"GAMMA HOLDINGS"}
    assert out[0]["filing_uuid"] == "F-G01" and out[0]["group_count"] == "1"
    # THETA CORP carries more money in total and is seen twice: a relationship, not a one-shot
    assert "THETA CORP" not in names and "DELTA SINGLE INC" not in names


def test_boilerplate_splits_the_mill_from_the_herd(tables):
    _, acts, _ = tables
    out = {r["description"]: r for r in lh.boilerplate(acts)}
    mill = out["Issues related to appropriations."]
    assert mill["kind"] == "mill" and mill["n_registrants"] == "1" and int(mill["n_clients"]) >= 3
    assert mill["top_registrant"] == "ALPHA STRATEGIES LLC"
    herd = out["General business issues."]
    assert herd["kind"] == "herd" and int(herd["n_registrants"]) >= 3
    assert "Monitoring tax legislation." not in out          # two copies sit under the floor


def test_slips_name_the_rare_field_the_long_description_and_the_amendment_pair(tables):
    filings, acts, _ = tables
    out = lh.slips(filings, acts)
    kinds = {(r["filing_uuid"], r["kind"]) for r in out}
    assert ("F-A07", "rare_field:foreign_entities") in kinds
    assert ("F-A09", "long_description") in kinds
    pair = [r for r in out if r["kind"] == "amendment_pair"]
    assert len(pair) == 1 and {pair[0]["filing_uuid"], pair[0]["paired_filing_uuid"]} == {"F-A13", "F-A14"}
    # BETA names a foreign owner on half its filings: that is its norm, not a slip
    assert not any(u.startswith("F-B") for u, _ in kinds)
    # every slip row says what the filer's norm was
    assert all(r["norm"] for r in out)


def test_revolving_door_matches_the_body_named_in_the_covered_position(tables):
    filings, acts, _ = tables
    out = lh.revolving_door(acts, filings)
    got = {(r["filing_uuid"], r["match_kind"]): r for r in out}
    assert got[("F-A03", "body_named")]["government_entity"] == "Senate - Committee on Armed Services"
    assert got[("F-G01", "body_named")]["government_entity"] == "Department of Defense (DOD)"
    assert ("F-B02", "chamber") in got
    assert not any(u == "F-A05" for u, _ in got)             # Energy against Defense: no match
    assert got[("F-A03", "body_named")]["filing_document_url"].endswith("F-A03/print/")


def test_foreign_principals_list_each_foreign_owner_with_the_fara_check_pending(tables):
    filings, _, foreign = tables
    out = lh.foreign_principals(filings, foreign)
    names = {r["foreign_entity"] for r in out}
    assert names == {"ZETA STATE HOLDING CO., LTD", "OMEGA HOLDINGS SA"}
    zeta = next(r for r in out if r["foreign_entity"].startswith("ZETA"))
    assert zeta["ownership_percentage"] == "41.55" and zeta["country"] == "CN" and zeta["filing_uuid"] == "F-A07"
    assert all(r["fara_check"] == "pending" for r in out)
    assert "ALPHA PARENT INC" not in names                   # an affiliated organization is not a foreign principal


def test_cli_writes_one_csv_per_hunt_with_the_citation_columns_and_a_digest(tmp_path):
    out = tmp_path / "hunts"
    rc = lh.main(["--filings", str(FIX / "filings.csv"), "--activities", str(FIX / "activities.csv"),
                  "--foreign", str(FIX / "foreign_and_affiliated.csv"), "--out", str(out),
                  "--expect", "peer_anomalies=F-A11", "--expect", "one_shot_whales=F-G01"])
    assert rc == 0
    for name in lh.HUNTS:
        rows = list(csv.DictReader(open(out / ("%s.csv" % name), encoding="utf-8", newline="")))
        assert rows, name
        for r in rows:
            assert r["filing_uuid"] and r["filing_document_url"] and json.loads(r["query_json"])
    digest = (out / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "peer_anomalies" in digest and "lead" in digest.lower()
    assert (out / "stage_manifest.sha256.json").exists()


def test_a_missed_known_answer_voids_the_run(tmp_path):
    rc = lh.main(["--filings", str(FIX / "filings.csv"), "--out", str(tmp_path / "h"),
                  "--hunt", "peer_anomalies", "--expect", "peer_anomalies=F-B06"])
    assert rc == 2
    assert "PROBE-MISS" in (tmp_path / "h" / "RUN_DIGEST.md").read_text(encoding="utf-8")


def test_a_hunt_without_its_table_is_named_as_not_run_rather_than_empty(tmp_path):
    rc = lh.main(["--filings", str(FIX / "filings.csv"), "--out", str(tmp_path / "h")])
    assert rc == 0
    digest = (tmp_path / "h" / "RUN_DIGEST.md").read_text(encoding="utf-8")
    assert "NOT RUN" in digest and "boilerplate" in digest
    assert not (tmp_path / "h" / "boilerplate.csv").exists()
