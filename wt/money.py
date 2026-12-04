"""Money-representation helper. Pure, stdlib-only, ASCII-only.

Canon stores monetary values as integer-valued strings in WHOLE currency units
(`6600000000`), paired with an explicit `currency` column -- never a float and never
a bare number (see the exact-match rule for where the columns live, the money invariant for why this shape).
This module is the single place that:

  * validates a cell IS a whole-unit integer string (`is_integer_amount`),
  * knows each currency's minor-unit precision from ISO 4217, WITHOUT assuming 2
    (`minor_unit_digits` -- JPY is 0, the Gulf dinars are 3), and
  * pairs an amount with its currency in a `Money` newtype that bridges whole units
    -> minor units for any future computation (conversion, apportionment, interest),
    where the minor-unit integer is the safe arithmetic base.

It performs NO IO and imports nothing from wt; the gate (wt.security.gate) composes
its primitives onto the canonical frames. Keeping arithmetic out until a real need
arises is deliberate: there is no FX/rounding logic here because no non-USD or
computed amount yet enters canon (the money invariant minor-unit caveat -- future work).
"""
import re
from dataclasses import dataclass

# A whole-unit, non-negative integer string. No sign, decimal point, separator,
# whitespace, or scientific notation -- any of those means precision is being carried
# in a form the string column cannot round-trip safely.
_INT_RE = re.compile(r"^\d+$")

# ISO 4217 alpha-3 shape. Membership in MINOR_UNIT_DIGITS is a stronger claim; this is
# only the lexical guard the gate uses so a typo'd currency ("usd", "dollars") fails.
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

# ISO 4217 minor-unit exponents -- the number of decimal digits in the currency's
# smallest unit. Curated subset (the world is ~180 codes); extend as canon gains
# currencies. The point of the table is precisely that it is NOT uniformly 2:
#   0 -> currency has no minor unit (JPY, KRW, ...)
#   2 -> the common case (USD, EUR, GBP, ...)
#   3 -> the Gulf dinars (BHD, KWD, OMR, ...) and TND/JOD
# An unknown code raises rather than defaulting to 2 (the handbook's rule 2:
# "don't assume it's always 2, it's not").
MINOR_UNIT_DIGITS = {
    # 2-decimal (common)
    "USD": 2, "EUR": 2, "GBP": 2, "CHF": 2, "CAD": 2, "AUD": 2, "CNY": 2,
    "HKD": 2, "SGD": 2, "INR": 2, "ZAR": 2, "BRL": 2, "MXN": 2, "RUB": 2,
    "SAR": 2, "AED": 2, "ILS": 2, "TRY": 2, "SEK": 2, "NOK": 2, "DKK": 2,
    "PLN": 2, "NZD": 2,
    # 0-decimal (no minor unit)
    "JPY": 0, "KRW": 0, "CLP": 0, "ISK": 0, "HUF": 0, "VND": 0, "XOF": 0,
    "XAF": 0,
    # 3-decimal
    "BHD": 3, "KWD": 3, "OMR": 3, "JOD": 3, "TND": 3,
}


class UnknownCurrency(KeyError):
    """Raised for a currency code with no known ISO 4217 minor-unit precision.

    Deliberately NOT a silent default-to-2: minting two digits of precision for a
    0-decimal currency (or losing one for a 3-decimal) is exactly the data error the
    minor-unit rule guards against.
    """


def is_integer_amount(s):
    """True iff `s` is a non-negative whole-unit integer string (no float/sep/sign)."""
    return bool(_INT_RE.match(s)) if isinstance(s, str) else False


def minor_unit_digits(currency):
    """ISO 4217 minor-unit digit count for `currency`; raises UnknownCurrency if unknown."""
    try:
        return MINOR_UNIT_DIGITS[currency]
    except KeyError:
        raise UnknownCurrency(currency)


@dataclass(frozen=True)
class Money:
    """An amount (whole currency units) paired with its ISO 4217 currency.

    Pack-together newtype (the handbook's currency-handling rule 1): an amount never
    travels as a lone number. `amount` is the canonical whole-unit integer; minor
    units are derived on demand for arithmetic, never stored.
    """
    amount: int
    currency: str

    @classmethod
    def parse(cls, amount_str, currency):
        """Build a Money from canonical cell strings, validating both halves.

        Raises ValueError on a non-integer amount or a malformed currency -- the same
        two conditions the gate flags, so a Money that parses is a gate-clean cell.
        """
        a = str(amount_str).strip()
        if not is_integer_amount(a):
            raise ValueError("amount is not a whole-unit integer string: %r" % (amount_str,))
        cur = str(currency).strip()
        if not CURRENCY_RE.match(cur):
            raise ValueError("currency is not ISO-4217-shaped (3 upper): %r" % (currency,))
        return cls(int(a), cur)

    def to_minor_units(self):
        """Whole units -> the currency's smallest integer unit (the safe arithmetic base).

        USD 1000000 -> 100000000 (cents); JPY 500 -> 500 (no minor unit); BHD 5 -> 5000.
        Raises UnknownCurrency if the currency's precision is unknown.
        """
        return self.amount * (10 ** minor_unit_digits(self.currency))

    def __str__(self):
        # Never a bare number (the serialization-edge rule): always currency-qualified.
        return "%s %d" % (self.currency, self.amount)
