"""Build the frozen PLUM raw cache under tests/fixtures/plum/raw/ (not a test).

Synthetic. The payloads are shaped to the response of OPM's PLUM filter-records service: agencies,
each with components, each with position records, beside a rowCount. Every agency, component,
incumbent and identifier is invented, from the demonstration case's cast. Five positions are
split into a page of three and a page of two with rowCount 5, so the demo pages as a pull does,
and one seat is vacant. The probe sample answers the client's text filter with a vacant seat
under a fixture agency. Nothing here was read from the live service.

    python3 tests/fixtures/plum/_build.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "wt" / "sources").is_dir())
sys.path.insert(0, str(ROOT))

from wt.sources._base.rawcache import request_key, write_raw_cache  # noqa
from wt.sources.plum.plum_client import PlumClient  # noqa

RAW = HERE / "raw"
SAMPLES = HERE / "samples"
PROBE_TEXT = "SECRETARY OF STATE"     # the text filter the client's probe sends


def position(n, title, name, status="F", begin="2025-02-03T00:00:00", pay="EX", level="IV",
             appointment="PAS"):
    return {"id": 9700000 + n, "positionId": 900100 + n, "pbPubIncumbencyId": 9800000 + n if name else None,
            "individualId": 990000 + n if name else 0, "positionTitle": title,
            "nameOfIncumbent": name, "positionStatus": status, "typeOfAppointment": appointment,
            "payPlan": pay, "levelGradePay": level, "location": "Northmarch",
            "incumbentBeginDate": begin if name else None, "incumbentVacateDate": None,
            "expirationDate": None, "tenure": None, "isActing": "N", "isHistoricalIncumbency": "N",
            "isPerformingDutiesOf": "N", "hasManyIncumbenciesForPosition": False,
            "hasManyPositionsForIncumbency": False, "salary": None}


def agency(n, name, certified, positions, component=None):
    return {"agencyId": 90000 + n, "agencyName": name, "certificationDate": certified,
            "componentNames": [{"componentId": 91000 + n, "componentName": component or name,
                                "positions": positions}]}


def payload(agencies, row_count):
    return {"carryOverCount": 0, "results": agencies, "rowCount": row_count}


PAGE1 = payload([
    agency(1, "NORTHMARCH HARBOR COMMISSION", "2026-06-24T00:00:00", [
        position(1, "CHAIR", "AVERY LINDQVIST"),
        position(2, "COMMISSIONER", "WILHELMINA ALDERGROVE", level="V")]),
    agency(2, "NORTHMARCH REGIONAL AUTHORITY", "2026-06-17T00:00:00", [
        position(3, "EXECUTIVE DIRECTOR", "ODALYS PENHALIGON", level="III")]),
], 5)
PAGE2 = payload([
    agency(2, "NORTHMARCH REGIONAL AUTHORITY", "2026-06-17T00:00:00", [
        position(4, "DEPUTY DIRECTOR, CONCESSIONS", "", status="V", level="V", appointment="NA")],
        component="OFFICE OF CONCESSIONS"),
    agency(3, "NORTHMARCH DEPARTMENT OF TRANSPORT", "2026-06-10T00:00:00", [
        position(5, "SECRETARY OF TRANSPORT", "CALLUM DESROSIERS", level="I")]),
], 5)
PROBE = payload([
    agency(9, "FIXTURE DEPARTMENT", "2026-06-10T00:00:00", [
        position(9, PROBE_TEXT, "", status="V", level="I")]),
], 1)


def text(obj):
    return (json.dumps(obj, indent=1, sort_keys=True) + "\n").encode("utf-8")


def main():
    c = PlumClient()

    def key(body):
        return request_key(c.filter_url, "POST", json.dumps(body, sort_keys=True).encode("utf-8"))

    samples = {"page1.json": (c.filter_body(1, 3), PAGE1), "page2.json": (c.filter_body(2, 3), PAGE2),
               "probe.json": (c.filter_body(1, 50, PROBE_TEXT), PROBE)}
    SAMPLES.mkdir(parents=True, exist_ok=True)
    raw = {}
    for name, (body, obj) in samples.items():
        (SAMPLES / name).write_bytes(text(obj))
        raw[key(body)] = text(obj)
    index, _ = write_raw_cache(raw, RAW)
    (HERE / "bad_page.json").write_text(json.dumps({"results": [], "total": 3}), encoding="utf-8",
                                        newline="\n")
    print("wrote %d cached requests to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
