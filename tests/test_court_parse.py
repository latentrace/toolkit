from wt.sources.court.court_parse import normalize_docket, normalize_party, normalize_attorney


def test_normalize_docket_from_search_result():
    d = normalize_docket({"docket_id": 998, "caseName": "Merrowgate Marine, Inc. v. United States",
                          "court_id": "uscfc", "docketNumber": "1:20-cv-01580",
                          "dateFiled": "2020-10-29"})
    assert d["docket_id"] == "998" and d["court"] == "uscfc"
    assert d["docket_number"] == "1:20-cv-01580" and d["case_name"].startswith("Merrowgate")


def test_normalize_party_takes_type_and_name():
    p = normalize_party({"name": "Merrowgate Marine, Inc.",
                         "party_types": [{"name": "Plaintiff"}]})
    assert p["name"] == "Merrowgate Marine, Inc." and p["party_type"] == "Plaintiff"


def test_normalize_attorney_pulls_firm():
    a = normalize_attorney({"name": "Jane Q. Lawyer",
                            "organizations": [{"name": "Wraxall Thorne LLP"}]})
    assert a["name"] == "Jane Q. Lawyer" and a["firm"] == "Wraxall Thorne LLP"
