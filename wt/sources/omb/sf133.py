"""The SF133 Report on Budget Execution and Budgetary Resources, as OMB's monthly workbooks carry it,
read into one flat extract (Data Catalogue GOVM-12).

OMB posts one workbook per agency volume and month on its MAX portal. The sheet "TAFS detail" lists,
for every Treasury Appropriation Fund Symbol in the volume, the SF133 lines with their cumulative
value through each month of the fiscal year. Earlier work read those workbooks
by hand and left the shape this module keeps:

    workbook, account, tafs, line_no, d_s, line_desc, cum_Nov ... cum_Sep

``account`` is the OMB account header ("100-10-0000   An Example Account"), ``tafs``
the Treasury label ("11-0000 /X - An Example Account": agency 11, account 0000, the
period of availability, the title), ``line_no`` the SF133 line, ``d_s`` D for a detail line and S for
a subtotal, and the eleven monthly columns the cumulative amounts in dollars. The layout read here is
the one the earlier tool verified on two fiscal years' volumes: the account header in column
B, the TAFS label in columns C to F, the line number in H, D/S in I, the description in J and the
monthly values from K. A volume that deviates is reported, never read silently.

The workbook is Office Open XML, so ``iter_xlsx_rows`` reads it with the standard library (the zip's
sheet XML, shared strings, inline strings, numbers) and no openpyxl is needed anywhere.
``walk_tafs_detail`` is the pure row walk over cell tuples; ``extract_workbook`` joins the two.
``read_extract`` reads the flat CSV. ``fund_group`` classes an account
by its symbol range (general, revolving, special, deposit, trust), the conventional Treasury fund
groups; it is a flag for the reader's kill check, not a finding, and the ranges are to be confirmed
against the FAST Book before a label is quoted anywhere. Stdlib only; UTF-8; LF.
"""
from __future__ import annotations

import csv
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterable, Iterator, List

from wt.sources._base.xmlguard import Declaration, refuse_declarations

MONTHS = ("Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep")
MONTH_COLUMNS = ["cum_%s" % m for m in MONTHS]
EXTRACT_COLUMNS = ["workbook", "account", "tafs", "line_no", "d_s", "line_desc"] + MONTH_COLUMNS
REQUIRED = ("tafs", "line_no", "d_s")

ACCT_PAT = re.compile(r"^(\d{3})-(\d{2})-(\d{4})\s")
TAFS_PAT = re.compile(r"(\d{2,3})-(\d{4})")
TAFS_LABEL = re.compile(r"^(\d{2,3})-(\d{4})\s+(\S+)\s+-\s+(.*)$")
SHEET = "TAFS detail"


def fund_group(account_number: str) -> str:
    """The Treasury fund group an account symbol's range conventionally marks. A flag for the kill
    check (a revolving fund is built to run on collections); never a finding on its own."""
    try:
        n = int(str(account_number).strip()[-4:])
    except ValueError:
        return "other"
    if 0 <= n <= 3899:
        return "general"
    if 4000 <= n <= 4999:
        return "revolving"
    if 5000 <= n <= 5999:
        return "special"
    if 6000 <= n <= 6999:
        return "deposit"
    if 8000 <= n <= 8999:
        return "trust"
    return "other"


def parse_tafs(label: str):
    """(agency, account, period, title) from a TAFS label, or None when it is not one."""
    m = TAFS_LABEL.match(" ".join((label or "").split()))
    if not m:
        return None
    return m.group(1), m.group(2), m.group(3), m.group(4).strip()


def read_extract(path) -> List[dict]:
    """The flat extract as rows; refuses a file that does not carry the SF133 columns."""
    with open(path, encoding="utf-8", newline="") as fh:
        rd = csv.DictReader(fh)
        header = rd.fieldnames or []
        missing = [c for c in REQUIRED if c not in header]
        if missing or not any(c in header for c in MONTH_COLUMNS):
            raise ValueError("%s is not an SF133 extract: missing %s" % (
                Path(path).name, ", ".join(missing) or "the cum_<month> columns"))
        return list(rd)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(round(v, 2)) if v != int(v) else str(int(v)) if abs(v) < 1e15 else repr(v)
    return str(v).strip()


def walk_tafs_detail(cells: Iterable[tuple], workbook: str) -> List[dict]:
    """The rows of one "TAFS detail" sheet, given its cells as tuples (openpyxl's values_only rows).
    Carries the current account header and TAFS label down to each line row; a row with no numeric
    line number in column H is a header or a note and emits nothing."""
    rows, acct, tafs = [], "", ""
    for row in cells:
        row = tuple(row) + (None,) * max(0, 21 - len(row))
        c1 = row[1]
        if isinstance(c1, str) and ACCT_PAT.match(c1.strip()):
            acct = " ".join(c1.split())
        for cell in row[2:6]:
            if isinstance(cell, str) and TAFS_PAT.search(cell) and " - " in cell:
                tafs = " ".join(cell.split())
        ln = row[7]
        if ln is None or not str(ln).strip().isdigit():
            continue
        vals = [v if isinstance(v, (int, float)) else None for v in row[10:21]]
        rec = {"workbook": workbook, "account": acct, "tafs": tafs, "line_no": str(ln).strip(),
               "d_s": _cell(row[8]), "line_desc": _cell(row[9])}
        for col, v in zip(MONTH_COLUMNS, vals):
            rec[col] = _cell(v)
        rows.append(rec)
    return rows


_M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def _col_index(ref: str) -> int:
    """A1-style column letters to a zero-based index (A 0, B 1, AA 26)."""
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + (ord(ch.upper()) - 64)
        else:
            break
    return n - 1


def _number(text):
    try:
        f = float(text)
    except (TypeError, ValueError):
        return text
    return int(f) if f == int(f) and "e" not in text.lower() and "." not in text else f


_CHUNK = 1 << 20


# The declaration refusal is wt.sources._base.xmlguard, which the SEC enforcement and UK FCL
# parsers share. Office Open XML parts never carry a DTD, and a downloaded
# workbook is fetched content.
_Declaration = Declaration
_refuse_declarations = refuse_declarations


def _checked(z: zipfile.ZipFile, name: str) -> bytes:
    """A whole part's bytes, after the declaration refusal."""
    data = z.read(name)
    _refuse_declarations([data], "%s: part %s" % (z.filename, name))
    return data


def _checked_stream(z: zipfile.ZipFile, name: str):
    """A part opened for streaming, after a first streamed pass that refuses declarations."""
    with z.open(name) as fh:
        _refuse_declarations(iter(lambda: fh.read(_CHUNK), b""), "%s: part %s" % (z.filename, name))
    return z.open(name)


def xlsx_sheet_names(path) -> List[str]:
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(_checked(z, "xl/workbook.xml"))
        return [s.get("name") for s in wb.iter("{%s}sheet" % _M)]


def iter_xlsx_rows(path, sheet_name: str) -> Iterator[tuple]:
    """The rows of one sheet of an Office Open XML workbook as tuples indexed by column, read with
    the standard library (zipfile and the XML parser): shared strings, inline strings and numbers;
    a missing cell is None. No openpyxl, so the lane and the keyboard read a volume the same way."""
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(_checked(z, "xl/workbook.xml"))
        sheets = {s.get("name"): s.get("{%s}id" % _R) for s in wb.iter("{%s}sheet" % _M)}
        if sheet_name not in sheets:
            raise ValueError("%s has no %r sheet (sheets: %s); the layout differs and nothing was read"
                             % (Path(path).name, sheet_name, ", ".join(sheets)))
        rels = ET.fromstring(_checked(z, "xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels.iter("{%s}Relationship" % _PKG)
                      if r.get("Id") == sheets[sheet_name])
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        shared: List[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(_checked(z, "xl/sharedStrings.xml")).iter("{%s}si" % _M):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _M)))
        row_tag, cell_tag, v_tag, t_tag = ("{%s}%s" % (_M, n) for n in ("row", "c", "v", "t"))
        with _checked_stream(z, target) as fh:
            for _, el in ET.iterparse(fh, events=("end",)):
                if el.tag != row_tag:
                    continue
                cells = {}
                for c in el.iter(cell_tag):
                    col = _col_index(c.get("r") or "")
                    kind = c.get("t")
                    v = c.find(v_tag)
                    if kind == "s" and v is not None and v.text is not None:
                        val = shared[int(v.text)]
                    elif kind == "inlineStr":
                        val = "".join(t.text or "" for t in c.iter(t_tag))
                    elif kind in ("str", "b", "e"):
                        val = v.text if v is not None else None
                    elif v is not None and v.text is not None:
                        val = _number(v.text)
                    else:
                        val = None
                    if col >= 0:
                        cells[col] = val
                width = max(cells) + 1 if cells else 0
                yield tuple(cells.get(i) for i in range(width))
                el.clear()


def extract_workbook(path, workbook: str = "") -> List[dict]:
    """Every "TAFS detail" line of one SF133 workbook, in the extract shape, read with the standard
    library; a workbook without the sheet raises and nothing is read."""
    path = Path(path)
    return walk_tafs_detail(iter_xlsx_rows(path, SHEET), workbook or path.stem)


def write_extract(path, rows: List[dict]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=EXTRACT_COLUMNS, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path
