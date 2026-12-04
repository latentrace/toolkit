"""CT SEEC (eCRIS) contributor-anchored DISCOVERY driver, a worked example on the demo
graph's fictional chair. The CT analogue of run_fec_discovery.py.

CT publishes NO SEEC dataset on data.ct.gov Socrata (confirmed by catalog probing
at the time), so this uses the eCRIS route: the Receipt
Search "Export" CSV (wt.sources.ct_seec.ct_seec_client.ECrisClient). It queries by
contributor surname (the substring search is the superset of the anchor name
variants) across the full 2016->2026 window with committee type = All (so BOTH
State and County/Local committees are returned), DISCOVERS + records the schema
from the live export header, classifies each receipt against the anchor
key, and STAGES an evidence CSV. It writes NOTHING to data/ -- minting is a later,
gated step after adjudication. Set the anchor to your own person before a live run:
the one here is fiction.

Run in the network-enabled terminal lane (needs seec.ct.gov egress):
    py -3.13 -m wt.sources.ct_seec.run_ct_seec_discovery --validate
    py -3.13 -m wt.sources.ct_seec.run_ct_seec_discovery --dry-run
    py -3.13 -m wt.sources.ct_seec.run_ct_seec_discovery

Outputs (audit/evidence, NOT canonical), under work/ct_seec_discovery/:
    ct_seec_contributions_evidence.csv   one row per receipt, classified
    ct_seec_raw_receipts.csv(.sha256)    raw fetched export + its checksum
    FINDINGS.md                          probe result, schema map, per-cycle/filer
                                         counts, the interpreted zero-or-not call
    ct_seec_runlog.txt                   per-query row counts

No credential is required (public eCRIS search); none is logged. All file I/O is
explicit UTF-8. A pipeline-proven N=0 (for the target) is a FINDING, not a STOP.
"""
import argparse
import csv
import hashlib
import os

from wt import paths
from wt.sources.ct_seec.ct_seec_parse import (
    name_parts, parse_amount, cycle_of, filer_type_of,
    build_colmap, parse_export_csv, normalize_record,
)

# --------------------------------------------------------------------------- #
# Anchor set, embedded. The demo graph's fictional chair. The eCRIS contributor search
# is a substring match, so the surname is the superset of the anchor name variants.
# --------------------------------------------------------------------------- #
NAME_VARIANTS = ["Lindqvist"]
CYCLES = [2016, 2018, 2020, 2022, 2024, 2026]
START_DATE = "01/01/2015"     # covers the 2016 cycle (2015-2016) onward
END_DATE = "12/31/2026"

SURNAME = "LINDQVIST"
FIRST_OK = {"AVERY"}
MIDDLE_OK = {"", "J"}
EXCLUDE_FIRST = {"TOMAS"}      # a namesake the desk has read and ruled out
SPOUSE_FIRST = "SUNNIVA"      # kept for review and flagged, never merged
EMPLOYER_TOKEN = "LINDQVIST MARINE"
HOME_CITY = "HARTFORD"
# The anchor's home county — basis labeling; state=CT
# already suffices for a geo match, this sharpens the recorded basis.
COUNTY_CITIES = {
    "HARTFORD", "WEST HARTFORD", "EAST HARTFORD", "GLASTONBURY", "FARMINGTON", "NEWINGTON",
}

THOUSANDS_STOP = 2000     # deduped receipts at/above this => common-name bleed STOP

# Known-answer probe control (a high-frequency CT surname; proves the export path
# returns CT data so a zero on the anchor is interpretable).
PROBE_TERM = "Murphy"
PROBE_START = "01/01/2023"
PROBE_END = "12/31/2024"

EVIDENCE_COLS = ["receipt_id", "contributor_name", "address_city_state_zip",
                 "employer", "occupation", "receipt_date", "amount",
                 "committee_name", "committee_id", "filer_type", "cycle",
                 "report_url", "office_sought", "committee_type",
                 "match_confidence", "match_basis", "spouse_flag"]

OUTDIR = str(paths.WORK / "ct_seec_discovery")


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested offline).
# --------------------------------------------------------------------------- #
def classify_receipt(rec):
    """(match_confidence, match_basis, spouse_flag) per the anchor key:
    SURNAME ^ first in FIRST_OK ^ middle in MIDDLE_OK
    AND (city in COUNTY_CITIES OR state=CT OR employer~EMPLOYER_TOKEN).
    A first name in EXCLUDE_FIRST -> no_match; the spouse -> review+flag; right-name-no-corroboration ->
    review (bare-name); wrong surname/first/middle -> no_match.

    `rec` is a NORMALIZED record (canonical keys: contributor_name, city, state,
    employer)."""
    last, first, middle = name_parts(rec.get("contributor_name"))
    employer = (rec.get("employer") or "").upper()
    city = (rec.get("city") or "").upper().strip()
    state = (rec.get("state") or "").upper().strip()
    spouse = 1 if (last == SURNAME and first == SPOUSE_FIRST) else 0

    if last != SURNAME:
        return "no_match", "surname_mismatch", spouse
    if first in EXCLUDE_FIRST:
        return "no_match", "excluded:namesake", spouse
    if first == SPOUSE_FIRST:
        return "review", "incidental_spouse", 1
    if not (first in FIRST_OK and middle in MIDDLE_OK):
        return "no_match", "name_mismatch:first=%s,middle=%s" % (
            first or "none", middle or "none"), spouse

    if EMPLOYER_TOKEN in employer:
        return "match", "name+employer", spouse
    if city == HOME_CITY or city in COUNTY_CITIES:
        return "match", "name+geo:city=%s" % city, spouse
    if state == "CT":
        return "match", "name+geo:state=CT/city=%s" % (city or "none"), spouse
    return "review", "name_ok_but_no_ct_geo_no_employer", spouse


def schema_gate(header):
    """Discover + record the column map from the observed export header. ok iff
    all REQUIRED canonical fields map to a real column."""
    colmap, missing = build_colmap(header)
    return {"ok": not missing, "missing": missing, "colmap": colmap,
            "observed": list(header)}


def raw_sha256(texts):
    """Order-independent sha256 of the raw fetched export payload(s)."""
    payload = "\n".join(sorted(texts)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def dedup_by_receipt_id(rows):
    seen = {}
    for r in rows:
        rid = str(r.get("receipt_id") or "")
        key = rid if rid else "_norid_%d" % len(seen)
        if key not in seen:
            seen[key] = r
    return list(seen.values())


def receipt_to_row(norm):
    """Normalized record -> one evidence CSV row. committee_id and report_url are
    left blank: the eCRIS export carries neither (documented gaps)."""
    conf, basis, gflag = classify_receipt(norm)
    city = norm.get("city", "")
    state = norm.get("state", "")
    addr = ", ".join([p for p in (city, state) if p])
    return {
        "receipt_id": norm.get("receipt_id", ""),
        "contributor_name": norm.get("contributor_name", ""),
        "address_city_state_zip": addr,
        "employer": norm.get("employer", ""),
        "occupation": norm.get("occupation", ""),
        "receipt_date": norm.get("receipt_date", ""),
        "amount": parse_amount(norm.get("amount", "")),
        "committee_name": norm.get("committee_name", ""),
        "committee_id": "",
        "filer_type": filer_type_of(norm.get("office_sought", ""),
                                    norm.get("committee_type", "")),
        "cycle": cycle_of(norm.get("receipt_date", "")),
        "report_url": "",
        "office_sought": norm.get("office_sought", ""),
        "committee_type": norm.get("committee_type", ""),
        "match_confidence": conf,
        "match_basis": basis,
        "spouse_flag": gflag,
    }


# --------------------------------------------------------------------------- #
# Fetch + orchestration.
# --------------------------------------------------------------------------- #
def discover(client, name_variants, start, end, committee_type="All", log=print):
    """Fetch each contributor query's export to a CSV. Returns
    (raw_texts, raw_rows, querylog, header)."""
    raw_texts, raw_rows, querylog, header = [], [], [], []
    for name in name_variants:
        text = client.fetch_receipts(name, start, end, committee_type)
        raw_texts.append(text)
        h, rows = parse_export_csv(text)
        if h and not header:
            header = h
        querylog.append({"name": name, "rows": len(rows)})
        raw_rows.extend(rows)
        log("  query contributor=%r %s..%s type=%s -> %d rows"
            % (name, start, end, committee_type, len(rows)))
    return raw_texts, raw_rows, querylog, header


def probe(client, control_term=PROBE_TERM, start=PROBE_START, end=PROBE_END,
          log=print):
    """Known-answer live gate: a high-frequency CT surname must
    return non-empty receipts AND a mappable schema. Only then is a zero on the anchor
    interpretable as a genuine finding."""
    text = client.fetch_receipts(control_term, start, end, "All")
    header, rows = parse_export_csv(text)
    gate = schema_gate(header)
    ok = len(rows) > 0 and gate["ok"]
    log("  probe control=%r %s..%s -> %d rows; schema ok=%s missing=%s"
        % (control_term, start, end, len(rows), gate["ok"], gate["missing"] or "none"))
    return {"ok": ok, "rows": len(rows), "header": header, "schema": gate,
            "control_term": control_term, "start": start, "end": end}


def _per_cycle_counts(rows):
    out = {}
    for r in rows:
        cyc = str(r["cycle"])
        d = out.setdefault(cyc, {"match": 0, "review": 0, "no_match": 0, "total": 0})
        d[r["match_confidence"]] = d.get(r["match_confidence"], 0) + 1
        d["total"] += 1
    return out


def _per_filer_counts(rows):
    out = {}
    for r in rows:
        ft = r["filer_type"]
        d = out.setdefault(ft, {"match": 0, "review": 0, "no_match": 0, "total": 0})
        d[r["match_confidence"]] = d.get(r["match_confidence"], 0) + 1
        d["total"] += 1
    return out


def _top_recipients(rows, limit=10):
    agg = {}
    for r in rows:
        if r["match_confidence"] not in ("match", "review"):
            continue
        key = r["committee_name"]
        try:
            amt = float(r["amount"] or 0)
        except (TypeError, ValueError):
            amt = 0.0
        a = agg.setdefault(key, {"total": 0.0, "n": 0})
        a["total"] += amt
        a["n"] += 1
    ranked = sorted(agg.items(), key=lambda kv: kv[1]["total"], reverse=True)
    return [{"committee_name": k, "total": v["total"], "receipts": v["n"]}
            for k, v in ranked[:limit]]


def _interpret(totals, n, probe_ok):
    if totals["match"] == 0 and totals["review"] == 0:
        return ("Target N=0: no CT SEEC receipts attributable to the anchor "
                "across the window (%d same-surname receipts retrieved). "
                "%s -- a pipeline-proven zero." % (
                    n, "Probe PASSED" if probe_ok else "Probe status unknown"))
    return ("%d match + %d review receipts attributable to the target (of %d "
            "same-surname); adjudicate before any mint."
            % (totals["match"], totals["review"], n))


# --------------------------------------------------------------------------- #
# Writers.
# --------------------------------------------------------------------------- #
def _write_evidence(outdir, rows):
    path = os.path.join(outdir, "ct_seec_contributions_evidence.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=EVIDENCE_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def _write_raw(outdir, raw_texts, sha):
    path = os.path.join(outdir, "ct_seec_raw_receipts.csv")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(raw_texts[0] if raw_texts else "")
    with open(path + ".sha256", "w", encoding="utf-8") as fh:
        fh.write(sha + "  ct_seec_raw_receipts.csv\n")
    return path


def _write_findings(outdir, summary):
    path = os.path.join(outdir, "FINDINGS.md")
    s = summary
    gate = s["schema"]
    lines = ["# CT SEEC (eCRIS) contributor-discovery",
             "",
             "Status: **%s** (retrieval only; canonical delta = 0)." % s["status"],
             "As-of: live eCRIS at run date. Driver: `wt.sources.ct_seec.run_ct_seec_discovery`.",
             ""]
    if s.get("route_note"):
        lines += ["## Access route", s["route_note"], ""]
    if s.get("probe"):
        p = s["probe"]
        lines += ["## Known-answer probe (sec.4 verify-any-zero)",
                  "- control=`%s` %s..%s -> **%d rows** (non-empty: %s); schema mappable: %s."
                  % (p["control_term"], p["start"], p["end"], p["rows"],
                     p["rows"] > 0, p["schema"]["ok"]),
                  "- PASS means the export instrument returns CT data, so a "
                  "zero on the anchor is a genuine finding rather than a broken query.",
                  ""]
    lines += ["## Magnitude gate",
              "- Deduped same-surname receipts N = **%d** (assert 0 <= N < %d)."
              % (s["n"], THOUSANDS_STOP),
              "- Raw fetched (pre-dedup) = %d across %d query(ies)."
              % (s["raw_count"], s["query_count"]),
              "- ct_seec_raw_receipts.csv sha256 = `%s`" % s["sha256"],
              "",
              "## Schema map (DISCOVERED from the live export header -- not guessed)",
              "- gate ok = **%s**; missing required = %s"
              % (gate["ok"], gate["missing"] or "none"),
              "- observed columns (%d): %s" % (len(gate["observed"]),
                                               ", ".join(c for c in gate["observed"] if c) or "none"),
              "",
              "| canonical field | eCRIS column |",
              "|---|---|"]
    for f, col in sorted(gate["colmap"].items()):
        lines.append("| %s | %s |" % (f, col))
    lines += ["| committee_id | (absent in export) |",
              "| report_url | (absent in export) |",
              "| filer_type | derived from Office Sought |",
              "| cycle | derived from Transaction Date |",
              ""]
    pc = s["per_cycle"]
    lines += ["## Per-cycle counts (match / review / no_match / total)",
              "| cycle | match | review | no_match | total |",
              "|---|---|---|---|---|"]
    for cyc in sorted(pc):
        d = pc[cyc]
        lines.append("| %s | %d | %d | %d | %d |"
                     % (cyc, d.get("match", 0), d.get("review", 0),
                        d.get("no_match", 0), d["total"]))
    pf = s["per_filer"]
    lines += ["",
              "## Per-filer-type counts (State / County-Local coverage)",
              "| filer_type | match | review | no_match | total |",
              "|---|---|---|---|---|"]
    for ft in sorted(pf):
        d = pf[ft]
        lines.append("| %s | %d | %d | %d | %d |"
                     % (ft, d.get("match", 0), d.get("review", 0),
                        d.get("no_match", 0), d["total"]))
    lines += ["",
              "## Classification totals",
              "- match=%d  review=%d  no_match=%d  spouse_flagged=%d"
              % (s["totals"]["match"], s["totals"]["review"],
                 s["totals"]["no_match"], s["totals"]["spouse"]),
              "",
              "## Interpreted conclusion",
              "- " + s.get("interpreted", "(n/a)"),
              "",
              "## Top recipients (match+review, by total $)",
              "| committee | total $ | receipts |",
              "|---|---|---|"]
    for t in s["top_recipients"]:
        lines.append("| %s | %.2f | %d |" % (t["committee_name"], t["total"], t["receipts"]))
    lines += ["", "_No canonical write. Minting is a later, gated step after adjudication._", ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return path


def _write_runlog(outdir, querylog, summary):
    path = os.path.join(outdir, "ct_seec_runlog.txt")
    lines = ["CT SEEC (eCRIS) discovery runlog", ""]
    for q in querylog:
        lines.append("contributor=%r rows=%d" % (q["name"], q["rows"]))
    lines += ["", "raw=%d deduped=%d sha256=%s status=%s"
              % (summary["raw_count"], summary["n"], summary["sha256"], summary["status"])]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def run(client, outdir, name_variants=NAME_VARIANTS, start=START_DATE,
        end=END_DATE, committee_type="All", thousands_stop=THOUSANDS_STOP,
        probe=None, route_note="", log=print):
    """Discover -> schema gate -> dedup -> bleed gate -> classify -> stage.
    A genuine zero (N=0 with a passed probe) is a FINDING (status 'staged_zero'),
    not a STOP. No canonical write, ever."""
    os.makedirs(outdir, exist_ok=True)
    raw_texts, raw_rows, querylog, header = discover(
        client, name_variants, start, end, committee_type, log=log)
    sha = raw_sha256(raw_texts)
    gate = schema_gate(header)

    base = {"raw_count": len(raw_rows), "query_count": len(querylog),
            "sha256": sha, "schema": gate, "per_cycle": {}, "per_filer": {},
            "totals": {"match": 0, "review": 0, "no_match": 0, "spouse": 0},
            "top_recipients": [], "probe": probe, "route_note": route_note,
            "interpreted": ""}

    if not gate["ok"]:
        base["n"] = len(raw_rows)
        base["status"] = ("STOP: schema-gate mismatch (missing %s) -- discover+record, "
                          "do not guess a mapping" % gate["missing"])
        _write_findings(outdir, base)
        log("STOP: schema-gate mismatch missing=%s. No evidence staged." % gate["missing"])
        return base

    colmap = gate["colmap"]
    deduped = dedup_by_receipt_id([normalize_record(r, colmap) for r in raw_rows])
    n = len(deduped)
    base["n"] = n

    if n >= thousands_stop:
        base["status"] = ("STOP: %d receipts (thousands -- common-name bleed; tighten "
                          "the match before staging)" % n)
        _write_findings(outdir, base)
        log("STOP: %d receipts -- bleed gate. No evidence staged." % n)
        return base

    rows = [receipt_to_row(r) for r in deduped]
    per_cycle = _per_cycle_counts(rows)
    per_filer = _per_filer_counts(rows)
    totals = {"match": 0, "review": 0, "no_match": 0, "spouse": 0}
    for r in rows:
        totals[r["match_confidence"]] += 1
        totals["spouse"] += int(r["spouse_flag"])
    probe_ok = bool(probe and probe.get("ok"))
    base.update({"status": "staged_zero" if n == 0 else "staged",
                 "per_cycle": per_cycle, "per_filer": per_filer, "totals": totals,
                 "top_recipients": _top_recipients(rows),
                 "interpreted": _interpret(totals, n, probe_ok)})
    _write_evidence(outdir, rows)
    _write_raw(outdir, raw_texts, sha)
    _write_findings(outdir, base)
    _write_runlog(outdir, querylog, base)
    log("staged %d rows -> %s (match=%d review=%d no_match=%d spouse=%d) status=%s"
        % (len(rows), os.path.join(outdir, "ct_seec_contributions_evidence.csv"),
           totals["match"], totals["review"], totals["no_match"], totals["spouse"],
           base["status"]))
    return base


def _emit_commit_command():
    print("")
    print("Evidence staged under work/, which git ignores. Review it before anything mints.")


_ROUTE_NOTE = (
    "Primary route: data.ct.gov Socrata SEEC receipts dataset -- "
    "**ABSENT**. Exhaustive catalog probing (api.us.socrata.com/api/catalog/v1, "
    "domains=data.ct.gov, q in {SEEC, campaign finance, contributions, receipts, "
    "elections enforcement, committee, donor, PAC, candidate}) found NO CT SEEC "
    "campaign-finance dataset (other states publish theirs; CT does not). "
    "Route used here: eCRIS Receipt Search "
    "https://seec.ct.gov/eCrisReporting/SearchingContribution.aspx -> 'Export' CSV, "
    "via GET->POST(Search)->POST(Export), committee type=All (State + municipal in "
    "one pull). No credential required.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.validate:
        tok = "set (rate-limit only; UNUSED for eCRIS, never logged)" \
            if os.environ.get("CT_OPEN_DATA_APP_TOKEN") else "unset (not required)"
        print("CT_OPEN_DATA_APP_TOKEN: %s" % tok)
        print("Route: " + _ROUTE_NOTE)
        print("Known-answer probe (run live before the anchor's fetch):")
        print("  eCRIS Receipt Search contributor=%r %s..%s -> Export CSV must be non-empty"
              % (PROBE_TERM, PROBE_START, PROBE_END))
        print("If the export header cannot map the REQUIRED fields, the schema gate STOPs.")
    elif a.dry_run:
        # offline wiring check into a THROWAWAY dir (never a live checkpoint).
        from wt.sources.ct_seec.ct_seec_parse import CANON_FIELDS  # noqa: F401

        class _DryClient:
            _HDR = ("Committee,Contributor Name,City,State,District,Office Sought,"
                    "Employer,Receipt Type,Committee Type,Transaction Date,"
                    "File To State,Amount,Receipt Status,Occupation,Election Year,"
                    "Contractor Executive Branch,Contractor Legislative Branch,"
                    "Contractor,Lobbyist,Receipt ID,,Data Source,Refiled Electronically,"
                    "Committee Party Affiliation,Method of Payment,Contribution ID\r\n")

            def fetch_receipts(self, name, start, end, committee_type="All"):
                return self._HDR  # header-only => genuine-zero wiring path

        dry_out = os.path.join(OUTDIR, "dryrun")
        s = run(_DryClient(), dry_out, route_note=_ROUTE_NOTE, log=print)
        print("dry-run status=%s (throwaway dir %s)" % (s["status"], dry_out))
    else:
        from wt.sources.ct_seec.ct_seec_client import ECrisClient
        client = ECrisClient()
        print("Live CT SEEC discovery on the anchor above. Known-answer probe first.")
        pr = probe(client, log=print)
        if not pr["ok"]:
            print("STOP: known-answer probe failed (rows=%d schema_ok=%s). Egress/route "
                  "issue -- a person's call. No fetch." % (pr["rows"], pr["schema"]["ok"]))
            raise SystemExit(2)
        print("Probe OK. Fetching surname=%s %s..%s type=All (State+municipal)..."
              % (NAME_VARIANTS[0], START_DATE, END_DATE))
        summary = run(client, OUTDIR, probe=pr, route_note=_ROUTE_NOTE, log=print)
        print("")
        print("RESULT: status=%s  N=%d  match=%d review=%d no_match=%d  sha256=%s"
              % (summary["status"], summary["n"], summary["totals"]["match"],
                 summary["totals"]["review"], summary["totals"]["no_match"],
                 summary["sha256"]))
        if summary["status"] in ("staged", "staged_zero"):
            _emit_commit_command()
        else:
            print("No evidence staged (see FINDINGS.md). STOP and report.")
            raise SystemExit(3)
