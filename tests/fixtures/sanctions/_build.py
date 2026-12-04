"""Build the frozen sanctions raw cache under tests/fixtures/sanctions/raw/ (not a test).

Synthetic files shaped from prior knowledge of OFAC's legacy comma-separated format (no header,
"-0-" for a null; sdn.csv 12 fields, add.csv 6, alt.csv 5) and of the Consolidated Screening
List header. Names are invented except the probe's known answer; nothing here is carved from a
live file (the hosts were not reached from the authoring lane, 2026-09-30). One shape IS
taken from the live files: every OFAC file ends with a DOS end-of-file byte (0x1A) after its
last CRLF (all six, legacy and Sanctions List Service, keyboard probe 2026-09-30), so each
OFAC fixture ends with EOF below. The cache keys are the client's default (SLS) URLs.

    python3 tests/fixtures/sanctions/_build.py
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))

from wt.sources._base.rawcache import write_raw_cache  # noqa
from wt.sources.sanctions.sanctions_client import SanctionsClient  # noqa

RAW = pathlib.Path(__file__).resolve().parent / "raw"
EOF = "\x1a"

SDN = (
    '10001,"ISLAMIC REVOLUTIONARY GUARD CORPS","-0- ","IRGC] [SDGT] [NPWMD","-0- ","-0- ","-0- ",'
    '"-0- ","-0- ","-0- ","-0- ","(a.k.a. IRGC) Fixture entry."\r\n'
    '10002,"FIXTURE TRADING COMPANY LLC","-0- ","UKRAINE-EO13662","-0- ","-0- ","-0- ","-0- ",'
    '"-0- ","-0- ","-0- ","-0- "\r\n'
    '10003,"DOE, Jonathan","individual","SDGT","Director","-0- ","-0- ","-0- ","-0- ","-0- ",'
    '"-0- ","DOB 01 Jan 1970; nationality Fixtureland."\r\n'
    '10004,"FIXTURE VESSEL","vessel","SDGT","-0- ","ABCD","Cargo","5000","4000","Fixtureland",'
    '"FIXTURE TRADING COMPANY LLC","-0- "\r\n' + EOF
)
ADD = (
    '10001,201,"Fixture Street 1","Tehran","Iran","-0- "\r\n'
    '10002,202,"-0- ","Moscow","Russia","-0- "\r\n' + EOF
)
ALT = (
    '10001,301,"a.k.a.","IRGC","-0- "\r\n'
    '10002,302,"a.k.a.","FIXTURE TRADING CO.","-0- "\r\n'
    '10003,303,"a.k.a.","DOE, Jon","weak"\r\n' + EOF
)
CONS = (
    '20001,"FIXTURE NON-SDN BANK","-0- ","NS-PLC","-0- ","-0- ","-0- ","-0- ","-0- ","-0- ","-0- ",'
    '"-0- "\r\n' + EOF
)
CONS_ADD = '20001,401,"Bank Street 9","Minsk","Belarus","-0- "\r\n' + EOF
CONS_ALT = '20001,501,"a.k.a.","FIXTURE BANK","-0- "\r\n' + EOF
CSL = (
    "_id,source,entity_number,type,programs,name,title,addresses,federal_register_notice,"
    "start_date,end_date,standard_order,license_requirement,license_policy,call_sign,vessel_type,"
    "gross_tonnage,gross_registered_tonnage,vessel_flag,vessel_owner,remarks,source_list_url,"
    "alt_names,citizenships,dates_of_birth,nationalities,places_of_birth,source_information_url,ids\n"
    "csl-1,Entity List (EL) - Bureau of Industry and Security,,Entity,,FIXTURE ELECTRONICS CO.,,"
    "\"Shenzhen, China\",90 FR 1,2025-01-02,,Y,For all items subject to the EAR,Presumption of denial,"
    ",,,,,,,https://www.bis.gov/entity-list,FIXTURE ELECTRONICS; FIXTURE ELEC,,,,,https://www.bis.gov/,\n"
    "csl-2,Specially Designated Nationals (SDN) - Treasury Department,10002,Entity,UKRAINE-EO13662,"
    "FIXTURE TRADING COMPANY LLC,,\"Moscow, Russia\",,,,,,,,,,,,,,https://www.treasury.gov/ofac,"
    "FIXTURE TRADING CO.,,,,,https://www.treasury.gov/,\n"
)


def main():
    c = SanctionsClient()
    raw = {
        c.ofac_url("sdn", 0): SDN.encode("latin-1"),
        c.ofac_url("sdn", 1): ADD.encode("latin-1"),
        c.ofac_url("sdn", 2): ALT.encode("latin-1"),
        c.ofac_url("cons", 0): CONS.encode("latin-1"),
        c.ofac_url("cons", 1): CONS_ADD.encode("latin-1"),
        c.ofac_url("cons", 2): CONS_ALT.encode("latin-1"),
        c.csl_url: CSL.encode("utf-8"),
    }
    index, _ = write_raw_cache(raw, RAW)
    (RAW.parent / "names_fixture.csv").write_text(
        "label,name\nO1,Fixture Trading Company\nP1,Jonathan Doe\nO2,Fixture Electronics\n"
        "O3,Unrelated Widgets Inc\nO4,Fixture Bank\n", encoding="utf-8", newline="")
    # newline="": the bytes as written here on every platform (Windows would add a CR per LF).
    (RAW.parent / "bad_sdn.csv").write_text('10001,"ONLY TWO FIELDS"\r\n', encoding="utf-8",
                                            newline="")
    print("wrote %d cached files to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
