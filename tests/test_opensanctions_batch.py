"""Pins for the batch OpenSanctions screen.

the frozen-fixture rule / the checker framework: no network, no key, no live canonical. Every response below
is injected JSON.

The budget pin is the point of this module. The existing checker issues one
POST per subject with a hard-coded Lindqvist query; screening the worklist that
way would cost one call per name. yente's /match endpoint takes a DICT of
queries in a single body, so the whole name list rides in ONE call. That is
what keeps a 13-name screen inside a quota nobody has read yet.

The other pin is the discipline one: a screen is a SCREEN. A name-only agreement
is never an identity, and nothing here returns a verdict the four-anchor rule
has not earned.
"""
import pytest

from wt.checkers.opensanctions_batch import (BatchScreen, ScreenRow,
                                             build_query)


# --------------------------------------------------------------------------- #
# The query builder extracted from opensanctions.py.
# --------------------------------------------------------------------------- #
def test_build_query_emits_only_the_anchors_it_was_given():
    q = build_query("Tate LaMarche", country="us")
    assert q["schema"] == "Person"
    assert q["properties"]["name"] == ["Tate LaMarche"]
    assert q["properties"]["country"] == ["us"]
    assert "birthDate" not in q["properties"]
    assert "position" not in q["properties"]


def test_build_query_reproduces_the_lindqvist_anchor_shape():
    """The frozen P90001 probe query must still be expressible by the builder --
    that is what makes the extraction a refactor and not a rewrite."""
    from wt.checkers.opensanctions import MATCH_QUERY
    q = build_query("Angela Dorothea Merkel", birth_date="1954",
                    country="de", position="Chancellor of Germany")
    assert q == MATCH_QUERY


def test_build_query_supports_organization_schema():
    q = build_query("Barrow Keane LLP", schema="Organization", country="us")
    assert q["schema"] == "Organization"


# --------------------------------------------------------------------------- #
# The budget: N names, ONE call.
# --------------------------------------------------------------------------- #
def _response(per_name):
    return {"responses": {k: {"results": v} for k, v in per_name.items()}}


PEP_HIT = {
    "id": "Q-sarah", "caption": "Sarah B. Beaumont", "schema": "Person",
    "score": 0.95, "match": True,
    "properties": {"topics": ["role.pep"], "name": ["Sarah B. Beaumont"],
                   "country": ["us"], "position": ["Secretary of Economic Development"]},
    "datasets": ["us_plum_book"],
}
WEAK_HIT = {
    "id": "Q-other", "caption": "John Doe", "schema": "Person",
    "score": 0.72, "match": False,
    "properties": {"topics": [], "name": ["John Doe"], "country": ["gb"]},
    "datasets": ["wikidata"],
}


def test_thirteen_names_cost_one_call():
    names = {"P%04d" % i: ("Name %d" % i, {}) for i in range(1, 14)}
    payload = _response({k: [] for k in names})
    s = BatchScreen(match_json=payload)
    rows = s.screen(names)
    assert len(rows) == 13
    assert s.calls_used == 0, "injected JSON must not spend budget"


def test_live_path_issues_exactly_one_post_for_the_whole_list(monkeypatch):
    sent = {}

    def fake_post(path, body, params):
        sent["path"] = path
        sent["body"] = body
        return _response({k: [] for k in body["queries"]})

    s = BatchScreen()
    monkeypatch.setattr(s, "_post_match", fake_post)
    monkeypatch.setattr(s, "_require_key", lambda: "fake")
    rows = s.screen({"P91004": ("Tate LaMarche", {"country": "us"}),
                     "P91005": ("Jon Ames Jr.", {"country": "us"})})
    assert sent["path"].startswith("/match/")
    assert set(sent["body"]["queries"]) == {"P91004", "P91005"}
    assert len(rows) == 2


def test_budget_refuses_a_list_that_would_exceed_it():
    s = BatchScreen(budget=1)
    s._calls = 1
    with pytest.raises(RuntimeError) as e:
        s.screen({"P91004": ("Tate LaMarche", {})})
    assert "budget" in str(e.value).lower()


# --------------------------------------------------------------------------- #
# Parsing: every name gets a row, including the zeros.
# --------------------------------------------------------------------------- #
def test_a_zero_result_name_still_produces_a_row():
    """A zero is a hypothesis, not an absence claim -- it must carry the scope
    line saying what was searched, so the summary can never silently drop it."""
    s = BatchScreen(match_json=_response({"P91010": []}))
    row = s.screen({"P91010": ("Marlon Teague", {"country": "us"})})[0]
    assert isinstance(row, ScreenRow)
    assert row.canon_id == "P91010"
    assert row.candidates == 0
    assert row.top_score == 0.0
    assert row.verdict == "no_screen_hit"
    assert "OpenSanctions default" in row.systems_searched
    assert "country=us" in row.anchors_sent


def test_a_pep_hit_is_flagged_but_never_decided():
    s = BatchScreen(match_json=_response({"P91021": [PEP_HIT]}))
    row = s.screen({"P91021": ("Sarah B. Beaumont",
                              {"country": "us",
                               "position": "Secretary of Economic Development"})})[0]
    assert row.pep_flag is True
    assert row.sanctions_flag is False
    assert row.top_score == 0.95
    assert row.entity_id == "Q-sarah"
    assert row.verdict == "screen_hit_pep"
    assert row.needs_anchor_review is True, "a screen never settles identity"


def test_a_name_only_agreement_is_labelled_name_only():
    """WEAK_HIT agrees on name and nothing else (country gb vs us) -- the
    four-anchor rule makes that a common-name collision, not a person."""
    s = BatchScreen(match_json=_response({"P91011": [WEAK_HIT]}))
    row = s.screen({"P91011": ("John Doe", {"country": "us"})})[0]
    assert row.verdict == "screen_hit_name_only"
    assert row.pep_flag is False
    assert row.anchor_agreement == ["name"]
    assert row.needs_anchor_review is True


def test_name_plus_country_is_still_name_only():
    """Observed live 2026-09-08: "Rob Rill" -> "ROBERT RILL" on a Maine Medicaid
    exclusion list, agreeing on name and country. Those datasets are entirely
    American, so country separates nobody -- counting it as corroboration would
    dress a bare name collision up as a hit."""
    us_hit = {
        "id": "us-medme-1", "caption": "ROBERT RILL", "schema": "Person",
        "score": 0.85, "match": False,
        "properties": {"topics": ["debarment"], "name": ["ROBERT RILL"],
                       "country": ["us"]},
        "datasets": ["us_me_med_exclusions"],
    }
    s = BatchScreen(match_json=_response({"P91007": [us_hit]}))
    row = s.screen({"P91007": ("Rob Rill", {"country": "us"})})[0]
    assert row.anchor_agreement == ["name", "country"]
    assert row.verdict == "screen_hit_name_only"


def test_a_discriminating_anchor_lifts_it_off_name_only():
    hit = {
        "id": "Q-real", "caption": "Someone Real", "schema": "Person",
        "score": 0.9, "match": True,
        "properties": {"topics": ["role.pep"], "name": ["Someone Real"],
                       "country": ["us"], "birthDate": ["1960-03-29"]},
        "datasets": ["wikidata"],
    }
    s = BatchScreen(match_json=_response({"P90001": [hit]}))
    row = s.screen({"P90001": ("Someone Real",
                             {"country": "us", "birth_date": "1960"})})[0]
    assert "birthDate" in row.anchor_agreement
    assert row.verdict == "screen_hit_pep"


def test_sanctions_topic_sets_the_sanctions_flag():
    hit = dict(PEP_HIT, id="Q-sanc",
               properties={"topics": ["sanction"], "name": ["Someone"],
                           "country": ["us"]})
    s = BatchScreen(match_json=_response({"O97381": [hit]}))
    row = s.screen({"O97381": ("Barrow Keane LLP", {"country": "us"})})[0]
    assert row.sanctions_flag is True
    assert row.verdict == "screen_hit_sanctions"


def test_a_pep_under_a_higher_scored_namesake_still_flags():
    """Flags computed from the top-scored hit only would drop a real PEP ranked
    below a namesake. The screen must flag over every candidate returned."""
    namesake = dict(WEAK_HIT, id="Q-namesake", score=0.9,
                    properties={"topics": [], "name": ["Sarah B. Beaumont"],
                                "country": ["us"]})
    real_pep = dict(PEP_HIT, score=0.8)
    s = BatchScreen(match_json=_response({"P91021": [namesake, real_pep]}))
    row = s.screen({"P91021": ("Sarah B. Beaumont", {"country": "us"})})[0]
    assert row.top_score == 0.9 and row.entity_id == "Q-namesake"
    assert row.pep_flag is True, "the PEP ranked second must still flag"


def test_a_transient_status_is_retried_once_within_budget(monkeypatch):
    """_post_match imports requests locally, so patch the library's own
    `post`; sleep is patched on the module so no real time passes."""
    import requests
    import wt.checkers.opensanctions_batch as m

    class R:
        def __init__(self, code, payload=None):
            self.status_code, self._p = code, payload

        def json(self):
            return self._p

    seq = [R(503), R(200, _response({"P91004": []}))]
    monkeypatch.setattr(requests, "post", lambda *_a, **_k: seq.pop(0))
    monkeypatch.setattr(m.time, "sleep", lambda _s: None)
    s = BatchScreen(api_key="k", budget=4)
    rows = s.screen({"P91004": ("Tate LaMarche", {})})
    assert len(rows) == 1 and s.calls_used == 2


def test_rows_carry_a_retrieval_timestamp_and_the_datasets():
    s = BatchScreen(match_json=_response({"P91021": [PEP_HIT]}))
    row = s.screen({"P91021": ("Sarah B. Beaumont", {"country": "us"})})[0]
    assert row.retrieved_at
    assert row.datasets == ["us_plum_book"]


def test_the_key_is_never_in_a_row_or_a_repr():
    s = BatchScreen(match_json=_response({"P91021": [PEP_HIT]}), api_key="SEKRIT")
    row = s.screen({"P91021": ("Sarah B. Beaumont", {})})[0]
    assert "SEKRIT" not in repr(s)
    assert "SEKRIT" not in repr(row)


def test_fetch_entity_counts_against_the_budget_and_stops_at_it(monkeypatch):
    """SWEEPS: a hit above REVIEW may be followed to /entities for its
    nested record, but that GET spends the same budget and is refused at it."""
    import requests
    import wt.checkers.opensanctions_batch as m

    seen = []

    class R:
        status_code = 200

        def json(self):
            return {"id": "Q-sarah", "properties": {"topics": ["role.pep"]}}

    def fake_get(url, headers=None, params=None, timeout=None):
        seen.append((url, params))
        return R()

    monkeypatch.setattr(requests, "get", fake_get)
    s = BatchScreen(api_key="SEKRIT-KEY", budget=2)
    s._calls = 1
    ej = s.fetch_entity("Q-sarah")
    assert ej["id"] == "Q-sarah" and s.calls_used == 2
    assert seen[0][0].endswith("/entities/Q-sarah")
    assert seen[0][1]["nested"] == "true"
    assert s.fetch_entity("Q-other") is None, "at the budget the follow-up is refused"
    assert len(seen) == 1
    assert "SEKRIT-KEY" not in repr(s)


def test_fetch_entity_is_inert_on_injected_json():
    s = BatchScreen(match_json=_response({"P91021": [PEP_HIT]}))
    assert s.fetch_entity("Q-sarah") is None and s.calls_used == 0


def test_default_budget_sits_inside_the_briefs_ceiling():
    """Quota 2,000/mo (2026-09-08); the brief caps a batch screen at
    min(quota/4, 60). The default must never drift past that ceiling."""
    from wt.checkers.opensanctions_batch import (BUDGET_CEILING, DEFAULT_BUDGET,
                                                 MONTHLY_QUOTA)
    assert MONTHLY_QUOTA == 2000
    assert BUDGET_CEILING == 60
    assert DEFAULT_BUDGET <= BUDGET_CEILING
