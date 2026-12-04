from tools.ftm.coverage_audit import column_coverage

def test_reports_dropped_populated_column():
    # a column that is populated in canon but NOT in the emitted-prop set
    rows = [{"classification": "pe_fund"}, {"classification": ""}]
    emitted = set()                      # projector emits nothing yet
    cov = column_coverage(rows, "classification", emitted_props=emitted,
                          ftm_target="LegalEntity:classification")
    assert cov["populated"] == 1
    assert cov["emitted"] is False
    assert cov["status"] == "DROPPED"

def test_reports_covered_column():
    rows = [{"leiCode": "X"}]
    cov = column_coverage(rows, "leiCode", emitted_props={"leiCode"},
                          ftm_target="LegalEntity:leiCode")
    assert cov["status"] == "COVERED"
