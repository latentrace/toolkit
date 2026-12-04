"""Build the frozen FAA registry fixture ZIP under tests/fixtures/faa/raw/ (not a test).

A four-aircraft MASTER.txt and a two-row ACFTREF.txt shaped from prior knowledge of the FAA's
releasable database layout (header row, values padded with spaces, a trailing comma on every
line, dates as YYYYMMDD, N-numbers without the N). Names are invented except the probe's known
answer (N11, the FAA's own aircraft), whose model is not asserted here. Nothing is carved from a
live file (registry.faa.gov was not reached from the authoring lane, 2026-09-30). Two shapes ARE
taken from the live file of 2026-09-30 (a browser download): MASTER.txt is UTF-8 with a
byte-order mark, and the FAA's own registered aircraft is N11, since N1 is a reserved number.

    python3 tests/fixtures/faa/_build.py
"""
import io
import pathlib
import sys
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from wt.sources._base.rawcache import write_raw_cache  # noqa
from wt.sources.faa.faa_client import REGISTRY_ZIP  # noqa

RAW = pathlib.Path(__file__).resolve().parent / "raw"

MASTER_HEADER = ("N-NUMBER,SERIAL NUMBER,MFR MDL CODE,ENG MFR MDL,YEAR MFR,TYPE REGISTRANT,NAME,"
                 "STREET,STREET2,CITY,STATE,ZIP CODE,REGION,COUNTY,COUNTRY,LAST ACTION DATE,"
                 "CERT ISSUE DATE,CERTIFICATION,TYPE AIRCRAFT,TYPE ENGINE,STATUS CODE,MODE S CODE,"
                 "FRACT OWNER,AIR WORTH DATE,OTHER NAMES(1),OTHER NAMES(2),OTHER NAMES(3),"
                 "OTHER NAMES(4),OTHER NAMES(5),EXPIRATION DATE,UNIQUE ID,KIT MFR, KIT MODEL,"
                 "MODE S CODE HEX,")


def _row(*vals):
    return ",".join(v.ljust(len(v) + 2) for v in vals) + ",\r\n"


MASTER = MASTER_HEADER + "\r\n" + "".join([
    _row("11", "6490", "3930001", "52024", "2008", "5", "FEDERAL AVIATION ADMINISTRATION",
         "800 INDEPENDENCE AVE SW", "", "WASHINGTON", "DC", "20591", "", "001", "US", "20250101",
         "20080601", "1T", "5", "5", "V", "50000001", "", "20080601", "", "", "", "", "",
         "20320630", "01234567", "", "", "A00001"),
    _row("123AB", "5001", "3930001", "52024", "2015", "7", "FIXTURE AVIATION LLC",
         "1 HANGAR RD", "", "WILMINGTON", "DE", "19801", "", "003", "US", "20240315",
         "20150801", "1T", "5", "5", "V", "50000002", "", "20150801", "", "", "", "", "",
         "20270331", "01234568", "", "", "A00002"),
    _row("456CD", "5002", "1151201", "41514", "2019", "3", "TVPX AIRCRAFT SOLUTIONS INC TRUSTEE",
         "PO BOX 1", "", "NORTH SALT LAKE", "UT", "84054", "", "011", "US", "20230101",
         "20190201", "1T", "4", "4", "V", "50000003", "", "20190201", "FIXTURE HOLDINGS LP",
         "", "", "", "", "20260131", "01234569", "", "", "A00003"),
    _row("789EF", "5003", "1151201", "41514", "1999", "1", "DOE JONATHAN",
         "9 LANE", "", "WACO", "TX", "76701", "", "309", "US", "20220505",
         "20000101", "1T", "4", "4", "V", "50000004", "", "20000101", "", "", "", "", "",
         "20250531", "01234570", "", "", "A00004"),
])
ACFTREF = ("CODE,MFR,MODEL,TYPE-ACFT,TYPE-ENG,AC-CAT,BUILD-CERT-IND,NO-ENG,NO-SEATS,AC-WEIGHT,"
           "SPEED,TC-DATA-SHEET,TC-DATA-HOLDER,\r\n"
           "3930001,GULFSTREAM AEROSPACE,GVI (G650ER),5,5,1,0,2,19,CLASS 3,0,A12NM,GULFSTREAM,\r\n"
           "1151201,CESSNA,172S,4,1,1,0,1,4,CLASS 1,0,3A12,TEXTRON,\r\n")


def build_zip(master=MASTER, acftref=ACFTREF, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if master is not None:
            zf.writestr("MASTER.txt", b"\xef\xbb\xbf" + master.encode("utf-8"))   # live BOM
        if acftref is not None:
            zf.writestr("ACFTREF.txt", acftref.encode("latin-1"))
        for name, text in (extra or {}).items():
            zf.writestr(name, text.encode("latin-1"))
    return buf.getvalue()


def main():
    index, _ = write_raw_cache({REGISTRY_ZIP: build_zip()}, RAW)
    (RAW.parent / "names_fixture.csv").write_text(
        "label,name\nO1,Fixture Aviation LLC\nO2,Fixture Holdings\nP1,Jonathan Doe\n"
        "O3,Unrelated Widgets Inc\n", encoding="utf-8", newline="")   # the same bytes on Windows
    print("wrote %d cached files to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
