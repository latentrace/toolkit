from wt.sources.usa.usa_parse import normalize_award, aggregate_awards

FIELDS_SAMPLE = [
    {"Award ID": "FA8807-21-C-0001", "Award Amount": "12500000.50",
     "Awarding Agency": "Department of Defense", "Start Date": "2021-03-01",
     "End Date": "2024-02-28", "Award Type": "DEFINITIVE CONTRACT"},
    {"Award ID": "W31P4Q-19-D-0007", "Award Amount": "3000000",
     "Awarding Agency": "Department of Defense", "Start Date": "2019-09-15",
     "End Date": "2022-09-14", "Award Type": "DELIVERY ORDER"},
]


def test_normalize_award_maps_labels():
    a = normalize_award(FIELDS_SAMPLE[0])
    assert a["piid"] == "FA8807-21-C-0001"
    assert a["amount"] == 12500000.50
    assert a["agency"] == "Department of Defense"
    assert a["start"] == "2021-03-01"


def test_aggregate_sums_counts_and_finds_top_and_fy_range():
    agg = aggregate_awards(FIELDS_SAMPLE)
    assert round(agg["total_obligation"], 2) == 15500000.50
    assert agg["award_count"] == 2
    assert agg["fy_min"] == 2019 and agg["fy_max"] == 2021
    assert agg["top_piid"] == "FA8807-21-C-0001"
    assert round(agg["top_amount"], 2) == 12500000.50


def test_aggregate_empty_is_zeroed_not_error():
    agg = aggregate_awards([])
    assert agg["award_count"] == 0 and agg["total_obligation"] == 0.0
    assert agg["top_piid"] == ""
