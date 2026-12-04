"""Pins for GleifClient.by_lei (SWEEPS, 2026-09-08).

the frozen-fixture rule: injected fake session, no network. The client exposed by_legal_name,
fuzzy_then_retrieve and resolve only; the `filter[lei]` retrieval lived inside
fuzzy_then_retrieve. `by_lei` is the additive wrapper that returns the RAW
lei-records JSON so a caller can keep the registration-authority fields
(registeredAs / registeredAt) that parse_record drops -- the OpenCorporates
known-answer probe is anchored on exactly those. Existing methods untouched.
"""
from wt.sources.gleif import gleif_client
from wt.sources.gleif.gleif_client import BASE, GleifClient, parse_record

RECORD = {
    "type": "lei-records", "id": "DEMO00GRAPH000012155",
    "attributes": {
        "lei": "DEMO00GRAPH000012155",
        "entity": {"legalName": {"name": "Ashgrove Kiln Inc."},
                   "legalForm": {"id": "XTIQ"},
                   "jurisdiction": "US-CA", "category": "GENERAL",
                   "status": "ACTIVE",
                   "registeredAs": "C0806592",
                   "registeredAt": {"id": "RA000598"},
                   "legalAddress": {"addressLines": ["1 Kiln Yard"],
                                    "city": "Cupertino", "region": "US-CA",
                                    "country": "US", "postalCode": "95014"}},
        "registration": {"status": "ISSUED"},
    },
}


class FakeResponse:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
        self.headers = {}

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


def _client(payload):
    s = FakeSession(payload)
    return GleifClient(session=s, min_interval=0), s


def test_by_lei_retrieves_the_raw_records_on_the_lei_filter():
    c, s = _client({"data": [RECORD]})
    recs = c.by_lei(["DEMO00GRAPH000012155", "DEMO00GRAPH000012252"])
    url, kwargs = s.calls[0]
    assert url == BASE + "/lei-records"
    assert kwargs["params"]["filter[lei]"] == "DEMO00GRAPH000012155,DEMO00GRAPH000012252"
    assert recs == [RECORD], "raw JSON:API records, not the parsed candidate"
    assert recs[0]["attributes"]["entity"]["registeredAs"] == "C0806592"


def test_by_lei_records_still_parse_through_the_existing_parser():
    c, _ = _client({"data": [RECORD]})
    cand = parse_record(c.by_lei(["DEMO00GRAPH000012155"])[0])
    assert cand.lei == "DEMO00GRAPH000012155"
    assert cand.legal_name == "Ashgrove Kiln Inc."
    assert cand.jurisdiction == "US-CA"


def test_by_lei_with_no_leis_makes_no_request():
    c, s = _client({"data": [RECORD]})
    assert c.by_lei([]) == []
    assert c.by_lei(["", None]) == []
    assert s.calls == []


def test_existing_resolve_path_is_unchanged():
    """resolve still goes exact-filter first; by_lei adds nothing to it."""
    c, s = _client({"data": [RECORD]})
    res = c.resolve("Ashgrove Kiln Inc.")
    assert res.status == "matched" and res.lei == "DEMO00GRAPH000012155"
    assert s.calls[0][1]["params"].get("filter[entity.legalName]") == "Ashgrove Kiln Inc."
    assert gleif_client.GleifClient.by_lei is not None
