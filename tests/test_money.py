"""Money-representation invariant: the wt.money helper + the gate check.

Two surfaces:
1. wt.money -- a pure, stdlib-only helper: integer-amount validation, the ISO 4217
   minor-unit table (NOT assumed to be 2), and a Money newtype that pairs an amount
   with a currency and bridges whole units -> minor units for any future computation.
2. wt.security.gate check #5 -- folds the invariant onto the canonical money columns
   so a float/decimal/separator amount, an amount with no currency, or a malformed
   currency turns the commit-boundary gate RED.

Frozen synthetic frames only; never reads live canonical. ASCII-only.
"""
import pandas as pd
import pytest

from wt import money
from wt.security import gate


# --- wt.money: integer-amount validation -----------------------------------

@pytest.mark.parametrize("s", ["0", "1", "1000000", "6600000000"])
def test_is_integer_amount_accepts_whole_unit_strings(s):
    assert money.is_integer_amount(s) is True


@pytest.mark.parametrize("s", [
    "", " ", "12.34", "12.0", "1,000", "1e6", "-5", "1 000", "USD", "0x10", "1.0e3",
])
def test_is_integer_amount_rejects_non_integer_strings(s):
    # floats, decimals, thousands separators, signs, scientific, blanks -> not a
    # whole-unit integer string (the handbook's never-a-bare-float discipline).
    assert money.is_integer_amount(s) is False


# --- wt.money: ISO 4217 minor-unit digits (don't assume 2) ------------------

def test_minor_unit_digits_common_two():
    for cur in ("USD", "EUR", "GBP"):
        assert money.minor_unit_digits(cur) == 2


def test_minor_unit_digits_zero_decimal_currencies():
    # JPY / KRW carry no minor unit -- assuming 2 would invent two digits of precision.
    assert money.minor_unit_digits("JPY") == 0
    assert money.minor_unit_digits("KRW") == 0


def test_minor_unit_digits_three_decimal_currencies():
    # The Gulf dinars use 3 -- the canonical counterexample to "always 2".
    assert money.minor_unit_digits("BHD") == 3
    assert money.minor_unit_digits("KWD") == 3


def test_minor_unit_digits_unknown_raises_not_assumes_two():
    with pytest.raises(money.UnknownCurrency):
        money.minor_unit_digits("ZZZ")


# --- wt.money: the Money newtype --------------------------------------------

def test_money_parse_and_to_minor_units_usd():
    m = money.Money.parse("1000000", "USD")
    assert m.amount == 1000000 and m.currency == "USD"
    assert m.to_minor_units() == 100000000  # whole USD * 10**2


def test_money_to_minor_units_respects_currency_precision():
    # 0-decimal currency: minor units == whole units (no fabricated cents).
    assert money.Money.parse("500", "JPY").to_minor_units() == 500
    # 3-decimal currency: whole units * 1000.
    assert money.Money.parse("5", "BHD").to_minor_units() == 5000


def test_money_str_is_never_a_bare_number():
    # serialization-edge rule: money never renders as a lone number.
    s = str(money.Money.parse("250", "USD"))
    assert "USD" in s and "250" in s


def test_money_parse_rejects_float_amount():
    with pytest.raises(ValueError):
        money.Money.parse("12.34", "USD")


def test_money_parse_rejects_malformed_currency():
    with pytest.raises(ValueError):
        money.Money.parse("100", "usd")  # must be ISO-4217-shaped (3 upper)


# --- gate check #5: money-representation invariant on canonical frames -------

def _write_csvs(d, deals_extra=None, edges_extra=None):
    """Five minimal valid CSVs; money columns overridable per test.

    Defaults are clean (integer amounts, paired USD) so the baseline is GREEN and a
    test turns exactly one cell bad to assert the check fires.
    """
    nodes = pd.DataFrame({"id": ["O1", "O2"], "schema": ["Organization", "Organization"],
                          "name": ["A", "B"], "status": ["", ""], "notes": ["", ""]})
    edges = pd.DataFrame({"edge_id": ["E1"], "source": ["O1"], "target": ["O2"],
                          "relationship_canonical": ["FUNDED"], "source_ids": ["S1"],
                          "notes": [""], "amountUsd": ["550000000"], "currency": ["USD"],
                          "sharesValue": ["1000"]})
    leaf = pd.DataFrame({"edge_id": ["E2"], "source": ["O1"], "target": ["O2"],
                         "relationship_canonical": ["HOLDS_ASSET"], "source_ids": [""], "notes": [""]})
    deals = pd.DataFrame({"id": ["D1"], "notes": [""], "value_usd_low": ["1000000000"],
                          "value_usd_high": ["1000000000"], "amountUsd": ["1000000000"],
                          "currency": ["USD"]})
    docs = pd.DataFrame({"id": ["S1"], "notes": [""]})
    if deals_extra:
        for k, v in deals_extra.items():
            deals[k] = [v]
    if edges_extra:
        for k, v in edges_extra.items():
            edges[k] = [v]
    for name, df in [("nodes_v2.csv", nodes), ("edges_v2.csv", edges),
                     ("edges_v2_leaf.csv", leaf), ("deals_v2.csv", deals),
                     ("documents_v2.csv", docs)]:
        df.to_csv(d / name, index=False)


def test_gate_green_on_clean_money(tmp_path):
    _write_csvs(tmp_path)
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is True, res.failures


def test_gate_red_on_float_deal_amount(tmp_path):
    _write_csvs(tmp_path, deals_extra={"amountUsd": "1000000.50"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("money" in f for f in res.failures)


def test_gate_red_on_thousands_separator(tmp_path):
    _write_csvs(tmp_path, deals_extra={"value_usd_low": "1,000,000"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False


def test_gate_red_on_amount_without_currency(tmp_path):
    # amountUsd present, currency blank -> pairing violation (money is never a number alone).
    _write_csvs(tmp_path, edges_extra={"currency": ""})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False
    assert any("money" in f for f in res.failures)


def test_gate_red_on_malformed_currency(tmp_path):
    _write_csvs(tmp_path, deals_extra={"currency": "dollars"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False


def test_gate_red_on_float_shares_value(tmp_path):
    _write_csvs(tmp_path, edges_extra={"sharesValue": "12.5"})
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is False


def test_gate_tolerates_absent_money_columns(tmp_path):
    # a mid-migration CSV lacking the money columns must not crash or false-RED
    # (the gate's defensive-_col contract).
    nodes = pd.DataFrame({"id": ["O1"], "schema": ["Organization"], "name": ["A"],
                          "status": [""], "notes": [""]})
    edges = pd.DataFrame({"edge_id": ["E1"], "source": ["O1"], "target": ["O1"],
                          "relationship_canonical": ["OWNS"], "source_ids": ["S1"], "notes": [""]})
    leaf = pd.DataFrame({"edge_id": ["E2"], "source": ["O1"], "target": ["O1"],
                         "relationship_canonical": ["HOLDS_ASSET"], "source_ids": [""], "notes": [""]})
    deals = pd.DataFrame({"id": ["D1"], "notes": [""]})
    docs = pd.DataFrame({"id": ["S1"], "notes": [""]})
    for name, df in [("nodes_v2.csv", nodes), ("edges_v2.csv", edges),
                     ("edges_v2_leaf.csv", leaf), ("deals_v2.csv", deals),
                     ("documents_v2.csv", docs)]:
        df.to_csv(tmp_path / name, index=False)
    res = gate.run_checks(gate.load(str(tmp_path)))
    assert res.green is True, res.failures
