"""FEC contributor-anchored DISCOVERY driver, a worked example on the demo graph's fictional chair.

The inverse of run_fec.py: that walks existing DONATED_TO edges and backfills
provenance. A person with no DONATED_TO edges needs the other direction, so this
queries Schedule A BY CONTRIBUTOR (name x states x cycles), classifies each itemized
individual receipt against the anchor key below, and STAGES an evidence CSV. It writes
NOTHING to data/ -- minting is a later, gated step after adjudication. Set the anchor
to your own person before a live run: the one here is fiction.

Run in the network-enabled terminal lane (needs api.open.fec.gov egress):
    py -3.13 -m wt.sources.fec.run_fec_discovery --validate
    py -3.13 -m wt.sources.fec.run_fec_discovery --dry-run
    py -3.13 -m wt.sources.fec.run_fec_discovery

Outputs (audit/evidence, NOT canonical), under work/fec_discovery/:
    fec_contributions_evidence.csv   one row per deduped receipt
    raw_receipts.json(.sha256)       raw fetched set + its checksum
    FINDINGS.md                      schema-gate result, per-cycle counts, top recipients
    runlog.txt                       per-query page/row counts

The api_key is never logged. All file I/O is explicit UTF-8.
"""
import argparse
import csv
import hashlib
import json
import os
import re

from wt import paths
from wt.sources.fec.fec_parse import normalize_contribution

# --------------------------------------------------------------------------- #
# Anchor set, embedded -- the run reads these here. The demo graph's fictional chair.
# --------------------------------------------------------------------------- #
NAME_VARIANTS = ["Avery Lindqvist", "Avery J Lindqvist"]
STATES = ["ME", "MA"]
CYCLES = [2016, 2018, 2020, 2022, 2024, 2026]

SURNAME = "LINDQVIST"
FIRST_OK = {"AVERY"}
MIDDLE_OK = {"", "J"}
GEO_STATES = {"ME", "MA"}
GEO_CITIES = {"PORTLAND", "BOSTON"}
EXCLUDE_FIRST = {"TOMAS"}      # a namesake the desk has read and ruled out
SPOUSE_FIRST = "SUNNIVA"      # kept for review and flagged, never merged
EMPLOYER_TOKEN = "LINDQVIST MARINE"

THOUSANDS_STOP = 2000      # deduped receipts at/above this => common-name bleed STOP

EVIDENCE_COLS = ["sub_id", "contributor_name", "employer", "occupation", "city",
                 "state", "receipt_date", "amount", "committee_id",
                 "committee_name", "cycle", "image_pdf_url", "match_confidence",
                 "match_basis", "spouse_flag"]

# Keys normalize_contribution reads; the schema gate verifies these survive on
# live records (the README warns "adjust normalize_contribution if live field
# names differ" -- but fec_parse is frozen this batch, so a mismatch is a STOP).
EXPECTED_KEYS = ["contributor_name", "contribution_receipt_amount",
                 "contributor_aggregate_ytd", "contribution_receipt_date",
                 "sub_id", "image_number", "pdf_url"]
REQUIRED_KEYS = {"contributor_name", "contribution_receipt_amount",
                 "contribution_receipt_date", "sub_id"}

OUTDIR = str(paths.WORK / "fec_discovery")


# --------------------------------------------------------------------------- #
# Pure helpers (unit-tested offline).
# --------------------------------------------------------------------------- #
def _name_parts(rec):
    """(last, first, middle) uppercased, each tokenized to its leading alpha
    token. Prefers OpenFEC's structured fields, but tokenizes them rather than
    trusting them verbatim: OpenFEC sometimes jams the middle initial into
    contributor_first_name ('AVERY J.') with an empty middle field, which a
    verbatim compare would mis-read as first='AVERY J.' and drop a real
    receipt. Falls back to parsing contributor_name ('LAST, FIRST MIDDLE')."""
    last_raw = (rec.get("contributor_last_name") or "").upper()
    first_raw = (rec.get("contributor_first_name") or "").upper()
    middle_raw = (rec.get("contributor_middle_name") or "").upper()
    if last_raw.strip() or first_raw.strip():
        lt = re.findall(r"[A-Z]+", last_raw)
        ft = re.findall(r"[A-Z]+", first_raw)        # "AVERY J." -> [AVERY, J]
        mt = re.findall(r"[A-Z]+", middle_raw)
        last = lt[-1] if lt else ""
        first = ft[0] if ft else ""
        # explicit middle field wins; otherwise salvage a trailing token jammed
        # into the first-name field
        middle = mt[0] if mt else (ft[1] if len(ft) > 1 else "")
    else:
        name = (rec.get("contributor_name") or "").upper()
        if "," in name:
            lpart, rpart = name.split(",", 1)
            lt = re.findall(r"[A-Z]+", lpart)
            last = lt[-1] if lt else ""
            rt = re.findall(r"[A-Z]+", rpart)
            first = rt[0] if rt else ""
            middle = rt[1] if len(rt) > 1 else ""
        else:
            toks = re.findall(r"[A-Z]+", name)
            last = toks[-1] if toks else ""
            first = toks[0] if len(toks) > 1 else ""
            middle = toks[1] if len(toks) > 2 else ""
    return last, first, middle


def classify_receipt(rec):
    """Return (match_confidence, match_basis, spouse_flag) per the anchor key:
    SURNAME ^ first in FIRST_OK ^ middle in MIDDLE_OK
    AND (employer~EMPLOYER_TOKEN OR state in GEO_STATES ^ city in GEO_CITIES).
    A first name in EXCLUDE_FIRST -> no_match; the spouse -> review+flag (never merged);
    bare-name -> review."""
    last, first, middle = _name_parts(rec)
    employer = (rec.get("contributor_employer") or "").upper()
    city = (rec.get("contributor_city") or "").upper().strip()
    state = (rec.get("contributor_state") or "").upper().strip()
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

    emp_match = EMPLOYER_TOKEN in employer
    geo_region = state in GEO_STATES
    geo_city = city in GEO_CITIES
    if emp_match:
        return "match", "name+employer", spouse
    if geo_region and geo_city:
        return "match", "name+geo:%s/%s" % (state, city), spouse
    if geo_region:
        return "review", "name+state_only:%s/city=%s" % (state, city or "none"), spouse
    return "no_match", "name_ok_but_no_employer_no_geo", spouse


def receipt_to_row(rec, cycle=None):
    """Raw OpenFEC record -> one evidence CSV row. Amount/date/sub_id come through
    the tested normalize_contribution (ties the schema gate to real output); the
    richer contributor/committee fields come straight from the raw record."""
    n = normalize_contribution(rec)
    conf, basis, gflag = classify_receipt(rec)
    committee = rec.get("committee") or {}
    committee_name = committee.get("name") or rec.get("committee_name") or ""
    cyc = rec.get("two_year_transaction_period")
    cyc = cyc if cyc not in (None, "") else (cycle if cycle is not None else "")
    return {
        "sub_id": n["sub_id"],
        "contributor_name": str(rec.get("contributor_name") or ""),
        "employer": str(rec.get("contributor_employer") or ""),
        "occupation": str(rec.get("contributor_occupation") or ""),
        "city": str(rec.get("contributor_city") or ""),
        "state": str(rec.get("contributor_state") or ""),
        "receipt_date": n["date"],
        "amount": n["amount"],
        "committee_id": str(rec.get("committee_id") or ""),
        "committee_name": str(committee_name),
        "cycle": str(cyc),
        "image_pdf_url": str(rec.get("pdf_url") or rec.get("image_number") or ""),
        "match_confidence": conf,
        "match_basis": basis,
        "spouse_flag": gflag,
    }


def schema_gate(records):
    """Verify the keys normalize_contribution reads survive on the live records."""
    observed = set()
    for r in records:
        observed |= set(r.keys())
    missing = REQUIRED_KEYS - observed
    return {"ok": not missing,
            "missing": sorted(missing),
            "observed": sorted(observed),
            "expected_present": [k for k in EXPECTED_KEYS if k in observed],
            "expected_absent": [k for k in EXPECTED_KEYS if k not in observed]}


def raw_sha256(records):
    """Order-independent sha256 of the raw fetched set (sorted by sub_id)."""
    payload = json.dumps(sorted(records, key=lambda r: str(r.get("sub_id", ""))),
                         sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def dedup_by_sub_id(records):
    seen = {}
    for r in records:
        sid = str(r.get("sub_id") or "")
        key = sid if sid else "_nosid_%d" % len(seen)
        if key not in seen:
            seen[key] = r
    return list(seen.values())


# --------------------------------------------------------------------------- #
# Fetch + orchestration.
# --------------------------------------------------------------------------- #
def discover(client, name_variants, states, cycles, log=print):
    """Fetch every name x state x cycle to exhaustion. Returns (raw, querylog)."""
    raw, querylog = [], []
    for name in name_variants:
        for st in states:
            for cy in cycles:
                recs = client.schedule_a_by_contributor(name, st, cy)
                querylog.append({"name": name, "state": st, "cycle": cy,
                                 "rows": len(recs)})
                raw.extend(recs)
                log("  query name=%r state=%s cycle=%s -> %d rows"
                    % (name, st, cy, len(recs)))
    return raw, querylog


def probe(client, log=print):
    """Known-answer live egress gate.

    The committee half resolves by DIRECT ID, not by q=: the README's burial hazard is
    that a common-word committee can sit hundreds of ranks down the name-search hits,
    outside the client's 20-result window. Direct-id is the README's "verify by id,
    names lie" form. The schedule_a half, a common surname in one state and cycle, is
    the HARD discovery-endpoint gate."""
    known = client.committee_by_id("C00401224")
    pac_ok = bool(known) and "ACTBLUE" in (known.name or "").upper()
    sched = client.schedule_a_by_contributor("Murphy", "CT", 2024)
    sched_ok = len(sched) > 0
    log("  probe committee_by_id(C00401224) -> %s (ACTBLUE: %s)"
        % (known.name if known else None, pac_ok))
    log("  probe schedule_a Murphy/CT/2024 -> %d rows (non-empty: %s)"
        % (len(sched), sched_ok))
    return {"ok": pac_ok and sched_ok, "pac_ok": pac_ok, "sched_ok": sched_ok,
            "sched_rows": len(sched)}


def _per_cycle_counts(rows):
    out = {}
    for r in rows:
        cyc = str(r["cycle"])
        d = out.setdefault(cyc, {"match": 0, "review": 0, "no_match": 0, "total": 0})
        d[r["match_confidence"]] = d.get(r["match_confidence"], 0) + 1
        d["total"] += 1
    return out


def _top_recipients(rows, limit=10):
    agg = {}
    for r in rows:
        if r["match_confidence"] not in ("match", "review"):
            continue
        key = (r["committee_id"], r["committee_name"])
        try:
            amt = float(r["amount"] or 0)
        except (TypeError, ValueError):
            amt = 0.0
        a = agg.setdefault(key, {"total": 0.0, "n": 0})
        a["total"] += amt
        a["n"] += 1
    ranked = sorted(agg.items(), key=lambda kv: kv[1]["total"], reverse=True)
    return [{"committee_id": k[0], "committee_name": k[1],
             "total": v["total"], "receipts": v["n"]} for k, v in ranked[:limit]]


def _write_evidence(outdir, rows):
    path = os.path.join(outdir, "fec_contributions_evidence.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=EVIDENCE_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def _write_raw(outdir, raw, sha):
    path = os.path.join(outdir, "raw_receipts.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(raw, fh, ensure_ascii=False, indent=0, sort_keys=True)
    with open(path + ".sha256", "w", encoding="utf-8") as fh:
        fh.write(sha + "  raw_receipts.json\n")
    return path


def _write_findings(outdir, summary):
    path = os.path.join(outdir, "FINDINGS.md")
    pc = summary["per_cycle"]
    lines = ["# FEC contributor-discovery",
             "",
             "Status: **%s** (retrieval only; canonical delta = 0)." % summary["status"],
             "As-of: live OpenFEC at run date. Driver: `wt.sources.fec.run_fec_discovery`.",
             "",
             "## Magnitude gate",
             "- Deduped receipts N = **%d** (assert N>0 and N<%d). %s"
             % (summary["n"], THOUSANDS_STOP,
                "PASS" if summary["status"] == "staged" else summary["status"]),
             "- Raw fetched (pre-dedup) = %d across %d queries."
             % (summary["raw_count"], summary["query_count"]),
             "- raw_receipts.json sha256 = `%s`" % summary["sha256"],
             "",
             "## Schema gate (vs fec_parse.normalize_contribution)",
             "- ok = **%s**; missing required = %s"
             % (summary["schema"]["ok"], summary["schema"]["missing"] or "none"),
             "- expected keys present: %s" % ", ".join(summary["schema"]["expected_present"]),
             "- expected keys ABSENT: %s"
             % (", ".join(summary["schema"]["expected_absent"]) or "none"),
             "",
             "## Per-cycle counts (match / review / no_match / total)",
             "| cycle | match | review | no_match | total |",
             "|---|---|---|---|---|"]
    for cyc in sorted(pc):
        d = pc[cyc]
        lines.append("| %s | %d | %d | %d | %d |"
                     % (cyc, d.get("match", 0), d.get("review", 0),
                        d.get("no_match", 0), d["total"]))
    lines += ["",
              "## Classification totals",
              "- match=%d  review=%d  no_match=%d  spouse_flagged=%d"
              % (summary["totals"]["match"], summary["totals"]["review"],
                 summary["totals"]["no_match"], summary["totals"]["spouse"]),
              "",
              "## Top recipients (match+review, by total $)",
              "| committee_id | committee | total $ | receipts |",
              "|---|---|---|---|"]
    for t in summary["top_recipients"]:
        lines.append("| %s | %s | %.2f | %d |"
                     % (t["committee_id"], t["committee_name"], t["total"], t["receipts"]))
    lines += ["", "_No canonical write. Minting is a later, gated step after adjudication._", ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return path


def _write_runlog(outdir, querylog, summary):
    path = os.path.join(outdir, "runlog.txt")
    lines = ["FEC discovery runlog", ""]
    for q in querylog:
        lines.append("name=%r state=%s cycle=%s rows=%d"
                     % (q["name"], q["state"], q["cycle"], q["rows"]))
    lines += ["", "raw=%d deduped=%d sha256=%s status=%s"
              % (summary["raw_count"], summary["n"], summary["sha256"], summary["status"])]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def run(client, outdir, name_variants=NAME_VARIANTS, states=STATES,
        cycles=CYCLES, thousands_stop=THOUSANDS_STOP, log=print):
    """Discover -> dedup -> gates -> classify -> stage. Returns a summary dict.
    Writes evidence/raw/FINDINGS only when the gates pass; a STOP writes only a
    FINDINGS note and returns. No canonical write, ever."""
    os.makedirs(outdir, exist_ok=True)
    raw, querylog = discover(client, name_variants, states, cycles, log=log)
    deduped = dedup_by_sub_id(raw)
    n = len(deduped)
    sha = raw_sha256(deduped)
    gate = schema_gate(deduped)

    base = {"n": n, "raw_count": len(raw), "query_count": len(querylog),
            "sha256": sha, "schema": gate,
            "per_cycle": {}, "totals": {"match": 0, "review": 0, "no_match": 0, "spouse": 0},
            "top_recipients": []}

    if n == 0:
        base["status"] = "STOP: N=0 receipts (false-zero -- egress/query bug; a zero is a hypothesis)"
        _write_findings(outdir, base)
        log("STOP: zero receipts -- false-zero gate. No evidence staged.")
        return base
    if n >= thousands_stop:
        base["status"] = "STOP: %d receipts (thousands -- common-name bleed; tighten the match before staging)" % n
        _write_findings(outdir, base)
        log("STOP: %d receipts -- thousands/common-name-bleed gate. No evidence staged." % n)
        return base
    if not gate["ok"]:
        base["status"] = "STOP: schema-gate mismatch (missing %s) -- re-plan, do not adapt silently" % gate["missing"]
        _write_findings(outdir, base)
        log("STOP: schema-gate mismatch missing=%s. No evidence staged." % gate["missing"])
        return base

    rows = [receipt_to_row(r) for r in deduped]
    per_cycle = _per_cycle_counts(rows)
    totals = {"match": 0, "review": 0, "no_match": 0, "spouse": 0}
    for r in rows:
        totals[r["match_confidence"]] += 1
        totals["spouse"] += int(r["spouse_flag"])
    top = _top_recipients(rows)

    base.update({"status": "staged", "per_cycle": per_cycle, "totals": totals,
                 "top_recipients": top})
    ev = _write_evidence(outdir, rows)
    _write_raw(outdir, deduped, sha)
    _write_findings(outdir, base)
    _write_runlog(outdir, querylog, base)
    log("staged %d rows -> %s (match=%d review=%d no_match=%d spouse=%d)"
        % (len(rows), ev, totals["match"], totals["review"],
           totals["no_match"], totals["spouse"]))
    return base


def _emit_commit_command():
    print("")
    print("Evidence staged under work/, which git ignores. Review it before anything mints.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.validate:
        from wt.sources.fec.fec_client import BASE, _load_dotenv
        _load_dotenv()
        tok = "set" if os.environ.get("FEC_API_KEY") else "MISSING -- set FEC_API_KEY (or add to .env)"
        print("FEC_API_KEY: %s" % tok)
        print("Known-answer probe (run live before bulk fetch):")
        print("  GET %s/committee/C00401224/ -> results[] names ACTBLUE" % BASE)
        print("  GET %s/schedules/schedule_a/?contributor_name=Murphy&contributor_state=CT"
              "&two_year_transaction_period=2024 -> results[] non-empty" % BASE)
        print("If response keys differ from normalize_contribution, the schema gate STOPs.")
    elif a.dry_run:
        # offline wiring check into a THROWAWAY dir (never a live checkpoint).
        class _DryClient:
            def committees(self, name):
                from wt.sources.fec.fec_resolver import Committee
                return [Committee("C00401224", "ACTBLUE")]

            def schedule_a_by_contributor(self, name, state, cycle,
                                          employer=None, per_page=100):
                return []
        dry_out = os.path.join(OUTDIR, "dryrun")
        s = run(_DryClient(), dry_out, log=print)
        print("dry-run status=%s (throwaway dir %s)" % (s["status"], dry_out))
    else:
        from wt.sources.fec.fec_client import FecClient
        client = FecClient()
        print("Live discovery on the anchor above. Known-answer probe first.")
        pr = probe(client, log=print)
        if not pr["ok"]:
            print("STOP: known-answer probe failed (pac_ok=%s sched_ok=%s). "
                  "Egress/key issue -- a person's call. No fetch." % (pr["pac_ok"], pr["sched_ok"]))
            raise SystemExit(2)
        print("Probe OK. Fetching name-variants x states x cycles to exhaustion...")
        summary = run(client, OUTDIR, log=print)
        print("")
        print("RESULT: status=%s  N=%d  sha256=%s" %
              (summary["status"], summary["n"], summary["sha256"]))
        if summary["status"] == "staged":
            _emit_commit_command()
        else:
            print("No evidence staged (see FINDINGS.md). STOP and report.")
            raise SystemExit(3)
