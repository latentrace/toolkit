"""CT SEEC (eCRIS) parsing helpers (pure).

The CT SEEC schema was DISCOVERED live
from the eCRIS Receipt Search "Export" CSV. The discovered 26-column header is:

    Committee, Contributor Name, City, State, District, Office Sought, Employer,
    Receipt Type, Committee Type, Transaction Date, File To State, Amount,
    Receipt Status, Occupation, Election Year, Contractor Executive Branch,
    Contractor Legislative Branch, Contractor, Lobbyist, Receipt ID, (blank),
    Data Source, Refiled Electronically, Committee Party Affiliation,
    Method of Payment, Contribution ID

Two schema facts that drive these helpers (and are documented in the README):
  - Contributor Name is FIRST [MIDDLE] LAST order (e.g. "Jane Q Doe"),
    NOT FEC's "LAST, FIRST MIDDLE" — name_parts handles both, eCRIS being the
    common case.
  - "File To State" is a DATE (the date filed to the state), NOT a state/local
    filer flag, and there is NO committee_id and NO per-receipt report_url in the
    export. The State-vs-municipal filer split is DERIVED from "Office Sought"
    (filer_type_of); the receipt cycle is DERIVED from "Transaction Date"
    (cycle_of), because "Election Year" is blank on ~half of rows (PAC/party).

build_colmap maps the canonical fields onto whatever header is observed, by
EXACT (case-insensitive) column-name match so 'State' never binds to
'File To State' and 'Committee' never binds to 'Committee Type'. This is the
"discover + record the schema, do not guess" gate: the colmap is reported, and
a missing REQUIRED field is a STOP upstream.
"""
import csv
import io
import re

# canonical field -> acceptable exact header name(s), lowercased. EXACT match
# only (avoids the State / File To State and Committee / Committee Type clashes).
CANON_FIELDS = {
    "receipt_id": ["receipt id"],
    "contributor_name": ["contributor name"],
    "city": ["city"],
    "state": ["state"],
    "employer": ["employer"],
    "occupation": ["occupation"],
    "receipt_date": ["transaction date"],
    "amount": ["amount"],
    "committee_name": ["committee"],
    "committee_type": ["committee type"],
    "office_sought": ["office sought"],
    "election_year": ["election year"],
}
REQUIRED_FIELDS = ("receipt_id", "contributor_name", "amount", "receipt_date")

_SUFFIXES = {"JR", "SR", "II", "III", "IV", "V", "SIR"}

# Office-Sought -> state-level keywords (everything else with a named office is
# treated as municipal/local; a blank office is a non-candidate PAC/party/IE).
_STATE_OFFICE_KEYWORDS = (
    "governor", "lieutenant governor", "secretary of the state", "treasurer",
    "comptroller", "attorney general", "state senator", "state representative",
    "senator", "representative", "general assembly",
)


def name_parts(name):
    """(LAST, FIRST, MIDDLE) uppercased.

    eCRIS Contributor Name is FIRST [MIDDLE...] LAST ("Jane Q Doe").
    A comma form ("Doe, Jane Q") is also tolerated (LAST, FIRST MIDDLE).
    Common generational suffixes are dropped before positional assignment.
    """
    s = (name or "").upper().strip()
    if not s:
        return "", "", ""
    if "," in s:
        left, right = s.split(",", 1)
        last_toks = re.findall(r"[A-Z]+", left)
        rest = [t for t in re.findall(r"[A-Z]+", right) if t not in _SUFFIXES]
        last = last_toks[-1] if last_toks else ""
        first = rest[0] if rest else ""
        middle = rest[1] if len(rest) > 1 else ""
        return last, first, middle
    toks = re.findall(r"[A-Z]+", s)
    toks = [t for t in toks if t not in _SUFFIXES] or toks
    if len(toks) == 1:
        return toks[0], "", ""
    last = toks[-1]
    first = toks[0]
    middle = toks[1] if len(toks) > 2 else ""
    return last, first, middle


def parse_amount(text):
    """eCRIS amounts arrive like '2,900.00' or '$5,000'. Empty -> 0.0."""
    t = (text or "").strip()
    if not t:
        return 0.0
    m = re.search(r"([\d,]+(?:\.\d+)?)", t)
    if not m:
        return 0.0
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return 0.0


def cycle_of(date_str):
    """Map a 'MM/DD/YYYY' transaction date to its even-year CT election cycle
    (odd year rolls forward: 2023 -> 2024). Returns '' if unparseable."""
    m = re.search(r"(\d{4})", date_str or "")
    if not m:
        return ""
    yr = int(m.group(1))
    return yr if yr % 2 == 0 else yr + 1


def filer_type_of(office_sought, committee_type):
    """state | municipal | non_candidate, derived from Office Sought.

    A named office with a state keyword -> 'state'; any other named office (Mayor,
    Judge of Probate, Selectman, Board of Ed, ...) -> 'municipal'; a blank office
    (PAC / party / independent-expenditure committee) -> 'non_candidate'."""
    office = (office_sought or "").strip().lower()
    if not office:
        return "non_candidate"
    if any(k in office for k in _STATE_OFFICE_KEYWORDS):
        return "state"
    return "municipal"


def build_colmap(header):
    """(colmap, missing_required). colmap maps canonical field -> the actual
    header string, by EXACT case-insensitive match. A required field with no
    exact column is reported in missing_required."""
    norm = {}
    for col in header:
        key = (col or "").strip().lower()
        if key and key not in norm:      # first wins; the blank junk column is skipped
            norm[key] = col
    colmap = {}
    for field, names in CANON_FIELDS.items():
        for nm in names:
            if nm in norm:
                colmap[field] = norm[nm]
                break
    missing = [f for f in REQUIRED_FIELDS if f not in colmap]
    return colmap, missing


def parse_export_csv(text):
    """(header, rows) from an eCRIS export CSV string. rows are dicts keyed by the
    header (zip, so the blank junk column collapses harmlessly). A header-only CSV
    (the eCRIS zero-result shape) yields rows == []."""
    rdr = csv.reader(io.StringIO(text))
    try:
        header = next(rdr)
    except StopIteration:
        return [], []
    rows = []
    for raw in rdr:
        if not any((c or "").strip() for c in raw):
            continue
        rows.append({h: (raw[i] if i < len(raw) else "") for i, h in enumerate(header)})
    return header, rows


def normalize_record(raw, colmap):
    """Raw export row (dict keyed by header) -> canonical record via colmap."""
    def g(field):
        col = colmap.get(field, "")
        return (raw.get(col, "") or "").strip()
    return {
        "receipt_id": g("receipt_id"),
        "contributor_name": g("contributor_name"),
        "city": g("city"),
        "state": g("state"),
        "employer": g("employer"),
        "occupation": g("occupation"),
        "receipt_date": g("receipt_date"),
        "amount": g("amount"),
        "committee_name": g("committee_name"),
        "committee_type": g("committee_type"),
        "office_sought": g("office_sought"),
        "election_year": g("election_year"),
    }
