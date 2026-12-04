"""Tests for ops_check.catalogue_drift, the pure core of the data-catalogue orient lint. The skills choose a source from
docs/sources/Data_Catalogue.md, so the lint holds three things at orient: the CSV passes the
ranking rules, the Markdown is a fresh render of it, and every wt/sources driver package is
named by some row's evidence column (an unranked driver is an orphaned build). Root script ->
load by path (repo idiom)."""
import importlib.util
import pathlib

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


def test_clean_catalogue_yields_no_problems():
    assert oc.catalogue_drift([], False, {"govinfo", "faa"},
                              "wt/sources/govinfo; x\nwt/sources/faa") == []


def test_rule_breaches_are_prefixed_and_passed_through():
    out = oc.catalogue_drift(["LEGIS-01: P2 needs a queue position"], False, set(), "")
    assert out == ["rule: LEGIS-01: P2 needs a queue position"]


def test_stale_markdown_is_named_with_the_command_to_run():
    out = oc.catalogue_drift([], True, set(), "")
    assert len(out) == 1 and "tools/data_catalogue.py" in out[0]


def test_an_unranked_driver_is_flagged_by_package_name_in_sorted_order():
    out = oc.catalogue_drift([], False, {"zeta", "alpha", "faa"}, "wt/sources/faa")
    assert out == ["wt/sources/alpha has no catalogue row naming it in its evidence column",
                   "wt/sources/zeta has no catalogue row naming it in its evidence column"]


