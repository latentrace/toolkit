"""FEC sweep over a worklist (2026-09-08): candidate committees
for `fec=committee` rows, classified Schedule-A receipts for `fec=contributor` rows.

Run from repo root (py -3.13 on a local machine):

    py -3.13 -m wt.sources.fec.run_fec_sweep --probe-only
    py -3.13 -m wt.sources.fec.run_fec_sweep --worklist inputs/<worklist>.csv \
        --anchors work/<job>/fec_anchors.csv --out-dir work/<job>

The discovery driver (run_fec_discovery) carries one person's key as a worked
example and its tests are the floor. This
module carries the PARAMETERIZED shape: an AnchorKey per worklist row (surname,
the first names the row's variants allow, the states and employer tokens read
from records), and a classifier that keeps the same guard structure: surname
mismatch -> no_match; a first name the row does not allow -> no_match (the
spouse / namesake guard: a spouse's receipt is not the row's); name +
employer token -> match; name + state -> review; name alone -> review, and a row
with no record-backed anchor is CAPPED at review. Receipts are evidence rows for
adjudication, never edges. A committee row records EVERY candidate the name
search returns and picks none.

Nationwide queries go through SweepClient.schedule_a_nationwide: the frozen
FecClient.schedule_a_by_contributor always sends contributor_state (None would go
out as the string "None"), so the subclass rebuilds the same keyset loop without
it. State queries use the frozen method under its own max_pages. The api_key is
never logged. ASCII-only stdout; all file I/O explicit UTF-8.
"""
import argparse
import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from wt import paths
from wt.sources.fec import run_fec_discovery as disc
from wt.sources.fec.fec_client import FecClient
from wt.sources.fec.fec_parse import normalize_contribution

CYCLES = [2016, 2018, 2020, 2022, 2024, 2026]
DEFAULT_MAX_PAGES = 5
SUFFIXES = {"JR", "SR", "II", "III", "IV"}

RESULT_COLS = ["row_type", "canon_id", "canon_name", "query_name", "query_state", "cycle",
               "contributor_name", "employer", "occupation", "city", "state", "receipt_date",
               "amount", "committee_id", "committee_name", "classification", "basis",
               "sub_id", "image_pdf_url", "designation", "treasurer", "committee_type",
               "capped", "anchor_source"]


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# The per-row key.
# --------------------------------------------------------------------------- #
@dataclass
class AnchorKey:
    surname: str
    first_ok: set
    states: List[str] = field(default_factory=list)
    employer_tokens: List[str] = field(default_factory=list)
    source: str = ""

    @property
    def anchored(self):
        return bool(self.states or self.employer_tokens)


def _tokens(name):
    return [t for t in re.findall(r"[A-Za-z]+", (name or "").upper())]


def surname_of(name):
    toks = [t for t in _tokens(name) if t not in SUFFIXES]
    return toks[-1] if toks else ""


def first_names_of(variants):
    """The first names a row allows: the leading token of each 'First Last' variant,
    single initials skipped ('J. Alex Doe' allows ALEX, not J)."""
    out = set()
    for v in variants:
        if "," in v:            # 'Last, First' form: the first name follows the comma
            v = v.split(",", 1)[1]
        toks = _tokens(v)
        if not toks:
            continue
        first = toks[0]
        if len(first) == 1 and len(toks) > 2:
            first = toks[1]
        if len(first) > 1:
            out.add(first)
    return out


def _split(cell):
    return [x.strip() for x in (cell or "").split(";") if x.strip()]


def key_from_row(name, variants, states, employer_tokens, source=""):
    return AnchorKey(surname=surname_of(name), first_ok=first_names_of([name] + list(variants)),
                     states=[s.upper() for s in states], employer_tokens=list(employer_tokens),
                     source=source)


def query_variants(name, variants, extra=()):
    """'First Last' forms only: OpenFEC's contributor_name search is token-based,
    so a 'Last, First' form is the same query with a comma. Order kept, dedup."""
    out = []
    for v in [name] + list(variants) + list(extra):
        v = (v or "").strip()
        if not v or "," in v or v in out:
            continue
        out.append(v)
    return out


# --------------------------------------------------------------------------- #
# The classifier (the discovery guard's shape, row-parameterized).
# --------------------------------------------------------------------------- #
def classify_receipt_by_key(rec, key):
    last, first, _middle = disc._name_parts(rec)
    if last != key.surname:
        return "no_match", "surname!=%s" % key.surname.lower()
    if first not in key.first_ok:
        return "no_match", "first_name_mismatch:%s (spouse/namesake guard)" % (first or "none")
    employer = (rec.get("contributor_employer") or "").upper()
    state = (rec.get("contributor_state") or "").upper().strip()
    hit = next((t for t in key.employer_tokens if t and t.upper() in employer), None)
    if hit:
        return "match", "name+employer~%s" % hit.lower()
    if state and state in key.states:
        return "review", "name+state_only:%s" % state
    if not key.anchored:
        return "review", "name_only:capped(no record-backed anchor)"
    return "review", "name_ok_no_anchor_agreement(employer=%s,state=%s)" % (
        employer[:30] or "none", state or "none")


# --------------------------------------------------------------------------- #
# The client: the frozen FecClient plus what the sweep needs.
# --------------------------------------------------------------------------- #
class SweepClient(FecClient):
    """The frozen FecClient plus what the sweep needs, and one thing the frozen
    client lacks: the api_key rides in every request URL, and a NON-retryable
    HTTP status (a 504, say) surfaces as requests' own HTTPError whose message
    embeds r.url verbatim, key and all (observed live 2026-09-08). Every call
    through this client therefore re-raises as a RuntimeError naming the PATH
    with the key scrubbed, the OCClient precedent."""

    def _scrub(self, text):
        return text.replace(self.key, "<api_key>") if self.key else text

    def _get(self, path, params, tries=4):
        try:
            return super()._get(path, params, tries=tries)
        except RuntimeError:
            raise                                       # already path-only (fec_client._get)
        except Exception as exc:                        # noqa: BLE001 - defence in depth
            raise RuntimeError("FEC GET failed: %s (%s: %s)" % (
                path, type(exc).__name__, self._scrub(str(exc)))) from None

    def schedule_a_nationwide(self, name, cycle, employer=None, per_page=100,
                              max_pages=DEFAULT_MAX_PAGES):
        """The frozen keyset loop WITHOUT contributor_state. Returns (rows, capped)."""
        params = {"contributor_name": name,
                  "two_year_transaction_period": cycle,
                  "is_individual": "true",
                  "per_page": per_page,
                  "sort": "-contribution_receipt_date"}
        if employer:
            params["contributor_employer"] = employer
        out = []
        last_index = last_date = None
        capped = False
        for page in range(1, max_pages + 1):
            p = dict(params)
            if last_index is not None:
                p["last_index"] = last_index
                p["last_contribution_receipt_date"] = last_date
            data = self._get("/schedules/schedule_a/", p)
            results = data.get("results", []) or []
            out.extend(results)
            idx = ((data.get("pagination") or {}).get("last_indexes") or {})
            nxt_index = idx.get("last_index")
            nxt_date = idx.get("last_contribution_receipt_date")
            if not results or len(results) < per_page or not nxt_index:
                break
            if page == max_pages:
                capped = True
                break
            last_index, last_date = nxt_index, nxt_date
        return out, capped

    def schedule_a_state(self, name, state, cycle, per_page=100, max_pages=DEFAULT_MAX_PAGES):
        """The frozen method under its own page cap. Returns (rows, capped)."""
        rows = self.schedule_a_by_contributor(name, state, cycle, per_page=per_page,
                                              max_pages=max_pages)
        return rows, len(rows) >= per_page * max_pages

    def committees_raw(self, name, per_page=20):
        """Every candidate the name search returns, as raw dicts (designation,
        treasurer, type survive; the frozen committees() keeps id and name only)."""
        data = self._get("/committees/", {"q": name, "per_page": per_page})
        return list(data.get("results", []) or [])


# --------------------------------------------------------------------------- #
# Discovery per row.
# --------------------------------------------------------------------------- #
def discover_row(client, variants, states, cycles, max_pages=DEFAULT_MAX_PAGES, log=print):
    """Every variant x (state or nationwide) x cycle; returns (raw, querylog)."""
    raw, querylog = [], []
    for name in variants:
        for st in (states or [None]):
            for cy in cycles:
                if st:
                    rows, capped = client.schedule_a_state(name, st, cy, max_pages=max_pages)
                else:
                    rows, capped = client.schedule_a_nationwide(name, cy, max_pages=max_pages)
                querylog.append({"name": name, "state": st or "", "cycle": cy,
                                 "rows": len(rows), "capped": capped})
                for r in rows:
                    r.setdefault("_query_name", name)
                    r.setdefault("_query_state", st or "")
                raw.extend(rows)
                log("  query name=%r state=%s cycle=%s -> %d rows%s"
                    % (name, st or "US", cy, len(rows), " (capped)" if capped else ""))
    return raw, querylog


def receipt_row(rec, key, row_meta):
    n = normalize_contribution(rec)
    conf, basis = classify_receipt_by_key(rec, key)
    committee = rec.get("committee") or {}
    cyc = rec.get("two_year_transaction_period")
    return {
        "row_type": "receipt",
        "canon_id": row_meta["canon_id"], "canon_name": row_meta["name"],
        "query_name": rec.get("_query_name", ""), "query_state": rec.get("_query_state", ""),
        "cycle": "" if cyc in (None, "") else str(cyc),
        "contributor_name": str(rec.get("contributor_name") or ""),
        "employer": str(rec.get("contributor_employer") or ""),
        "occupation": str(rec.get("contributor_occupation") or ""),
        "city": str(rec.get("contributor_city") or ""),
        "state": str(rec.get("contributor_state") or ""),
        "receipt_date": n["date"], "amount": n["amount"],
        "committee_id": str(rec.get("committee_id") or ""),
        "committee_name": str(committee.get("name") or rec.get("committee_name") or ""),
        "classification": conf, "basis": basis, "sub_id": n["sub_id"],
        "image_pdf_url": str(rec.get("pdf_url") or rec.get("image_number") or ""),
        "designation": "", "treasurer": "", "committee_type": "",
        "capped": row_meta.get("capped", ""), "anchor_source": key.source,
    }


def committee_rows(raw, row_meta):
    out = []
    for c in raw:
        out.append({
            "row_type": "committee",
            "canon_id": row_meta["canon_id"], "canon_name": row_meta["name"],
            "query_name": row_meta["query"], "query_state": "", "cycle": "",
            "contributor_name": "", "employer": "", "occupation": "", "city": "",
            "state": str(c.get("state") or ""), "receipt_date": "", "amount": "",
            "committee_id": str(c.get("committee_id") or ""),
            "committee_name": str(c.get("name") or ""),
            "classification": "candidate", "basis": "name search q=%r; recorded, never picked" % row_meta["query"],
            "sub_id": "", "image_pdf_url": "",
            "designation": str(c.get("designation_full") or c.get("designation") or ""),
            "treasurer": str(c.get("treasurer_name") or ""),
            "committee_type": str(c.get("committee_type_full") or c.get("committee_type") or ""),
            "capped": "", "anchor_source": "",
        })
    return out


def _error_row(cid, name, query, exc):
    row = {c: "" for c in RESULT_COLS}
    row.update({"row_type": "error", "canon_id": cid, "canon_name": name, "query_name": query,
                "classification": "error", "basis": str(exc)[:200]})
    return row


def anchor_rows(keys):
    out = []
    for cid, (meta, key) in keys.items():
        out.append({
            "row_type": "anchor", "canon_id": cid, "canon_name": meta["name"],
            "query_name": ";".join(meta["variants"]), "query_state": ";".join(key.states),
            "cycle": "", "contributor_name": "", "employer": ";".join(key.employer_tokens),
            "occupation": "", "city": "", "state": "", "receipt_date": "", "amount": "",
            "committee_id": "", "committee_name": "",
            "classification": "review-cap" if not key.anchored else "anchored",
            "basis": "surname=%s first_ok=%s" % (key.surname, "|".join(sorted(key.first_ok))),
            "sub_id": "", "image_pdf_url": "", "designation": "", "treasurer": "",
            "committee_type": "", "capped": "", "anchor_source": key.source,
        })
    return out


# --------------------------------------------------------------------------- #
# Worklist + anchors -> keys.
# --------------------------------------------------------------------------- #
def load_rows(path):
    with io.open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def build_keys(worklist_rows, anchors_rows):
    """{canon_id: (meta, AnchorKey)} for contributor rows; anchors override the
    worklist's blank fec_states / fec_employer_tokens and add extra variants."""
    anchors = {a["canon_id"]: a for a in anchors_rows}
    keys = {}
    for r in worklist_rows:
        if (r.get("fec") or "").strip() != "contributor":
            continue
        a = anchors.get(r["canon_id"], {})
        variants = _split(r.get("fec_name_variants"))
        extra = _split(a.get("extra_variants"))
        states = _split(a.get("fec_states")) or _split(r.get("fec_states"))
        tokens = _split(a.get("fec_employer_tokens")) or _split(r.get("fec_employer_tokens"))
        key = key_from_row(r["name"], variants + extra, states, tokens,
                           source=a.get("source", "") or ("worklist" if (states or tokens) else "none"))
        meta = {"canon_id": r["canon_id"], "name": r["name"],
                "variants": query_variants(r["name"], variants, extra)}
        keys[r["canon_id"]] = (meta, key)
    return keys


def committee_targets(worklist_rows):
    return [{"canon_id": r["canon_id"], "name": r["name"],
             "query": (r.get("fec_employer_tokens") or r["name"]).strip()}
            for r in worklist_rows if (r.get("fec") or "").strip() == "committee"]


# --------------------------------------------------------------------------- #
# The run.
# --------------------------------------------------------------------------- #
def write_csv(path, rows):
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=RESULT_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _write_json(path, payload):
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(payload, indent=1, ensure_ascii=False, sort_keys=True))


def run(client, worklist_rows, anchors_rows, out_dir, cycles=CYCLES,
        max_pages=DEFAULT_MAX_PAGES, only_ids=None, do_committees=True,
        do_contributors=True, log=print):
    out_dir = Path(out_dir)
    if not out_dir.is_absolute():
        out_dir = paths.ROOT / out_dir
    raw_dir = out_dir / "fec_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    results, runlog = [], []
    keys = build_keys(worklist_rows, anchors_rows)
    totals = {"receipts": 0, "match": 0, "review": 0, "no_match": 0, "committees": 0,
              "rows_capped": 0, "queries": 0}

    if do_committees:
        for t in committee_targets(worklist_rows):
            if only_ids and t["canon_id"] not in only_ids:
                continue
            try:
                raw = client.committees_raw(t["query"])
            except Exception as exc:                    # noqa: BLE001 - recorded, run continues
                results.append(_error_row(t["canon_id"], t["name"], t["query"], exc))
                runlog.append("committee %s ERROR %s" % (t["canon_id"], str(exc)[:160]))
                log("[fec] committee %-6s ERROR %s" % (t["canon_id"], str(exc)[:100]))
                totals["errors"] = totals.get("errors", 0) + 1
                continue
            totals["queries"] += 1
            _write_json(raw_dir / ("%s_committees.json" % t["canon_id"]), raw)
            rows = committee_rows(raw, t)
            results.extend(rows)
            totals["committees"] += len(rows)
            runlog.append("committee %s %r -> %d candidates" % (t["canon_id"], t["query"], len(rows)))
            log("[fec] committee %-6s %-30s -> %d candidate(s)" % (t["canon_id"], t["query"][:30], len(rows)))

    if do_contributors:
        for cid, (meta, key) in keys.items():
            if only_ids and cid not in only_ids:
                continue
            try:
                raw, querylog = discover_row(client, meta["variants"], key.states, cycles,
                                             max_pages=max_pages, log=lambda *_a, **_k: None)
            except Exception as exc:                    # noqa: BLE001 - recorded, run continues
                results.append(_error_row(cid, meta["name"], ";".join(meta["variants"]), exc))
                runlog.append("contributor %s ERROR %s" % (cid, str(exc)[:160]))
                log("[fec] contributor %-6s ERROR %s" % (cid, str(exc)[:100]))
                totals["errors"] = totals.get("errors", 0) + 1
                continue
            totals["queries"] += len(querylog)
            deduped = disc.dedup_by_sub_id(raw)
            capped = any(q["capped"] for q in querylog)
            if capped:
                totals["rows_capped"] += 1
            meta = dict(meta, capped="1" if capped else "")
            _write_json(raw_dir / ("%s_receipts.json" % cid), deduped)
            rows = [receipt_row(r, key, meta) for r in deduped]
            results.extend(rows)
            counts = {"match": 0, "review": 0, "no_match": 0}
            for r in rows:
                counts[r["classification"]] += 1
                totals[r["classification"]] += 1
            totals["receipts"] += len(rows)
            runlog.append("contributor %s %r variants=%s states=%s queries=%d raw=%d deduped=%d "
                          "match=%d review=%d no_match=%d capped=%s anchored=%s"
                          % (cid, meta["name"], meta["variants"], key.states or "US",
                             len(querylog), len(raw), len(deduped), counts["match"],
                             counts["review"], counts["no_match"], capped, key.anchored))
            log("[fec] contributor %-6s %-22s receipts=%-4d match=%-3d review=%-3d no_match=%-3d %s%s"
                % (cid, meta["name"][:22], len(rows), counts["match"], counts["review"],
                   counts["no_match"], "anchored" if key.anchored else "review-cap",
                   " CAPPED" if capped else ""))

    results.extend(anchor_rows(keys))
    write_csv(out_dir / "fec_results.csv", results)
    with io.open(out_dir / "fec_runlog.txt", "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(runlog) + "\n")
    return totals


def probe_once_retried(client, sleep=None, log=print):
    """The checker's two-part known answer, with ONE retry after a pause on a
    transport error (a timeout is not a wrong answer); a second failure
    is the STOP. Never a retry loop."""
    import time
    sleep = sleep or time.sleep
    last = ""
    for attempt in (1, 2):
        try:
            pr = disc.probe(client, log=log)
            if pr["ok"]:
                return pr
            last = "pac_ok=%s sched_ok=%s" % (pr["pac_ok"], pr["sched_ok"])
            return dict(pr, detail=last)
        except Exception as exc:                        # noqa: BLE001 - scrubbed by the client
            last = str(exc)[:200]
            log("  probe attempt %d transport error: %s" % (attempt, last))
            if attempt == 1:
                sleep(10)
    return {"ok": False, "pac_ok": False, "sched_ok": False, "sched_rows": 0, "detail": last}


def main(argv=None):
    ap = argparse.ArgumentParser(description="FEC sweep over a worklist (read-only)")
    ap.add_argument("--worklist")
    ap.add_argument("--anchors")
    ap.add_argument("--out-dir")
    ap.add_argument("--ids", help="comma subset of canon ids")
    ap.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES)
    ap.add_argument("--probe-only", action="store_true")
    ap.add_argument("--committees-only", action="store_true")
    ap.add_argument("--contributors-only", action="store_true")
    args = ap.parse_args(argv)

    client = SweepClient()
    pr = probe_once_retried(client)
    if not pr["ok"]:
        print("STOP: known-answer probe failed (%s). No fetch." % pr.get("detail", ""))
        return 2
    if args.probe_only:
        return 0
    worklist = load_rows(args.worklist)
    anchors = load_rows(args.anchors) if args.anchors else []
    only = set(x.strip() for x in args.ids.split(",")) if args.ids else None
    totals = run(client, worklist, anchors, args.out_dir, max_pages=args.max_pages,
                 only_ids=only, do_committees=not args.contributors_only,
                 do_contributors=not args.committees_only)
    print("[fec] totals: %s" % totals)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
