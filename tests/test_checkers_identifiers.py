"""Canaries for wt.checkers.identifiers, the identifier-against-custodian lint.

no live data: the documents and receipts are written into tmp_path, and every identifier is invented.
"""
import csv
import io

import pytest

from wt.checkers import deliverable as dl
from wt.checkers import identifiers as ids

TEXT = (
    "# Annex\n\n"
    "| S64 | [Vantara US Healthcare LLC Political Action Committee, C00999886]"
    "(https://www.fec.gov/data/committee/C00999886/) | registered |\n"
    "SEC full-text search, Tamsin Broadcast Group (CIK 9910506) and its filings.\n"
    "GLEIF: the direct and ultimate children of Northmarch Alloys IPJSC (LEI 213800DEMO0000000153).\n"
    "Phrases searched within CIK 9917559 return nothing.\n"
    "GLEIF LEI record 549300DEMO0000000357 is held.\n"
)

RECEIPT_COLS = ["kind", "identifier", "custodian_name", "catalogue_row", "url", "as_of", "status", "note",
                "override", "decided_by", "reason"]
CUSTODIAN = {
    ("fec", "C00999886"): "VANTARA US HEALTHCARE LLC POLITICAL ACTION COMMITTEE",
    ("cik", "9910506"): "TAMSIN BROADCAST GROUP, INC. /DE/",
    ("lei", "213800DEMO0000000153"): "Northmarch Alloys IPJSC",
    ("cik", "9917559"): "Harbor Coin Corp.",
    ("lei", "549300DEMO0000000357"): "Harbor (Bid) B.V.",
}


def _write(tmp_path, text, receipt=None):
    md = tmp_path / "LatentTrace_Test_Annex_2026-10-30.md"
    md.write_text(text, encoding="utf-8")
    if receipt is not None:
        with io.open(md.with_name(md.stem + ".identifiers.csv"), "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=RECEIPT_COLS)
            w.writeheader()
            for row in receipt:
                w.writerow({c: row.get(c, "") for c in RECEIPT_COLS})
    return md


def _receipt(overrides=None, drop=()):
    rows = []
    for (kind, value), name in CUSTODIAN.items():
        if (kind, value) in drop:
            continue
        row = {"kind": kind, "identifier": value, "custodian_name": name, "catalogue_row": "X",
               "as_of": "2026-10-30", "status": "found"}
        row.update((overrides or {}).get((kind, value), {}))
        rows.append(row)
    return rows


def _kinds(violations):
    return [k for k, _ in violations]


def test_lei_check_digits():
    for good in ["HWUPKR0MPOU8FGXBT394", "213800DEMO0000000153", "549300DEMO0000000357"]:
        assert ids.lei_valid(good)
    assert not ids.lei_valid("213800DEMO0000000154")
    assert not ids.lei_valid("WRONG000000000000000")


def test_extraction_reads_four_kinds_skips_urls_and_reads_labels_only_in_shape():
    found = ids.extract(TEXT)
    got = [(i.kind, i.value, i.label) for i in found]
    assert got == [
        ("fec", "C00999886", "Vantara US Healthcare LLC Political Action Committee"),
        ("cik", "9910506", "Tamsin Broadcast Group"),
        ("lei", "213800DEMO0000000153", "Northmarch Alloys IPJSC"),
        ("cik", "9917559", ""),
        ("lei", "549300DEMO0000000357", ""),
    ]


def test_a_trailing_lowercase_word_is_skipped_and_the_capitalized_run_kept():
    found = ids.extract("A baseline. Regional Park Foundation 990 baseline (CIK 9952108). More.\n")
    assert [(i.value, i.label) for i in found] == [("9952108", "Regional Park Foundation 990")]


@pytest.mark.parametrize("line,label", [
    # shapes a looser pattern misreads
    ("Grantee list, Foo Bar Inc (S28), CIK 9904488.\n", "Foo Bar Inc"),
    ('Phrases "QxQ" in Tamsin Broadcast Group\'s filings (CIK 9910506) | SEC |\n', "Tamsin Broadcast Group"),
    ("OGRN 9027700000001 (LEI 213800DEMO0000000153)\n", ""),
])
def test_a_parenthetical_a_preposition_and_a_bare_number_are_not_names(line, label):
    assert [i.label for i in ids.extract(line)] == [label]


def test_labels_agree_by_token_containment_either_way():
    assert ids.labels_agree("Tamsin Broadcast Group", "TAMSIN BROADCAST GROUP, INC. /DE/")
    assert ids.labels_agree("Regional Park Foundation 990", "Regional Park Foundation")
    assert not ids.labels_agree("Northmarch Alloys IPJSC", "UNITED NORTHMARCH ALLOYS, INTERNATIONAL PUBLIC JOINT-STOCK COMPANY")
    assert not ids.labels_agree("", "Anything")


def test_a_labeled_lei_with_bad_check_digits_fails_without_a_receipt(tmp_path):
    text = TEXT.replace("213800DEMO0000000153", "213800DEMO0000000154")
    md = _write(tmp_path, text)
    assert _kinds(ids.check(text, md)) == ["lei_checksum"]


def test_a_document_without_a_receipt_passes_the_fail_lint_and_warns(tmp_path):
    md = _write(tmp_path, TEXT)
    assert ids.check(TEXT, md) == []
    warn = ids.unreceipted(TEXT, md)
    assert _kinds(warn) == ["identifiers_unreceipted"] and "5 identifier" in warn[0][1]


def test_a_clean_receipt_passes(tmp_path):
    md = _write(tmp_path, TEXT, _receipt())
    assert ids.check(TEXT, md) == [] and ids.unreceipted(TEXT, md) == []


def test_a_label_the_custodian_does_not_name_fails(tmp_path):
    rec = _receipt({("cik", "9910506"): {"custodian_name": "SELWYN MEDIA HOLDINGS LLC"}})
    md = _write(tmp_path, TEXT, rec)
    v = ids.check(TEXT, md)
    assert _kinds(v) == ["identifier_label_mismatch"]
    assert "Tamsin Broadcast Group" in v[0][1] and "SELWYN MEDIA HOLDINGS" in v[0][1]


def test_an_id_the_receipt_lacks_or_the_custodian_did_not_find_fails(tmp_path):
    rec = _receipt({("cik", "9910506"): {"status": "not_found", "custodian_name": ""}},
                   drop=[("fec", "C00999886")])
    md = _write(tmp_path, TEXT, rec)
    assert sorted(_kinds(ids.check(TEXT, md))) == ["identifier_not_found", "identifier_unresolved"]


def test_an_override_needs_who_and_why(tmp_path):
    full = "UNITED NORTHMARCH ALLOYS, INTERNATIONAL PUBLIC JOINT-STOCK COMPANY"
    bad = {("lei", "213800DEMO0000000153"): {"custodian_name": full, "override": "yes"}}
    md = _write(tmp_path, TEXT, _receipt(bad))
    assert sorted(_kinds(ids.check(TEXT, md))) == ["identifier_bad_override", "identifier_label_mismatch"]
    good = {("lei", "213800DEMO0000000153"): {"custodian_name": full, "override": "yes", "decided_by": "the maintainer",
                                               "reason": "GLEIF legal name of the issuer the page calls Northmarch Alloys IPJSC"}}
    md = _write(tmp_path, TEXT, _receipt(good))
    assert ids.check(TEXT, md) == []


def test_both_lints_ride_the_deliverable_registry_in_their_classes(tmp_path):
    md = _write(tmp_path, TEXT)
    results = {r.name: r for r in dl.lint(TEXT, base_dir=tmp_path, md_path=md)}
    assert "identifiers" not in dl.WARN_LINTS and "identifiers_unreceipted" in dl.WARN_LINTS
    assert results["identifiers"].ok
    assert [k for k, _ in results["identifiers_unreceipted"].violations] == ["identifiers_unreceipted"]
