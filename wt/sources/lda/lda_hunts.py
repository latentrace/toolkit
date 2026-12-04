"""Deterministic hunts over the LDA driver's staged tables.

Six story shapes from the pattern library (docs/Investigation_Records_Map.md), each a query over
filings.csv, activities.csv and foreign_and_affiliated.csv as wt.sources.lda.run_lda stages them.
Hypothesis generation as code: the tool proposes the lead and the reader runs the kill check.
Nothing here reads canon, fetches, or matches a name to a node. Every output row is a lead that
carries the filing_uuid, the custodian URL and the query that produced it (query_json), so the row
is its own citation and the hunt is reproducible. A figure in a peer or whale row is query-cited;
the filing is the record.

    python3 -m wt.sources.lda.lda_hunts --filings work/lda/<job>/filings.csv \
        [--activities work/lda/<job>/activities.csv] \
        [--foreign work/lda/<job>/foreign_and_affiliated.csv] \
        --out work/lda_hunts/<job> [--hunt NAME ...] [--expect HUNT=FILING_UUID ...]

``--expect`` plants a known answer: a hunt that does not return the named filing voids the run
(exit 2, PROBE-MISS in the digest), because a zero on a cheap sweep is never a result. A hunt
whose table was not given is reported NOT RUN, never as empty. Peer baselines need a filer's
full filing set, so the population a run covers is the population the digest names.

Hunts: peer_anomalies, one_shot_whales, boilerplate, slips, revolving_door, foreign_principals.
The peer statistic is a modified z-score on the median and the median absolute deviation of the
log of the measure within a filer's own (registrant, filing_type) group; 1.4826 and 1.2533 are
the usual consistency constants for the MAD and the mean absolute deviation. The design was read
from muck's anomalies module (upascal/muck at 3e4b7e4) and written again here over our columns;
no code was copied. Stdlib only; UTF-8; LF.
"""
import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import re
import statistics
import sys
from collections import Counter, OrderedDict, defaultdict
from datetime import date
from pathlib import Path

PRINT_URL = "https://lda.senate.gov/filings/public/filing/%s/print/"
_MAD_TO_SIGMA = 1.4826
_MEANAD_TO_SIGMA = 1.2533
_LOW_CONF_N = 10

# Words that name a kind of body rather than one body. What is left after removing them is what
# a covered position has to carry for the match to count as the body itself being named.
STOP = frozenset("""u s us united states of the and for on in at to a an office offices department
dept committee subcommittee senate house representatives congress congressional agency
administration bureau national federal executive president secretary assistant deputy chief
staff member members affairs legislative""".split())
CHAMBERS = {"senate": ("senate", "sen", "senator"),
            "house of representatives": ("house", "rep", "representative", "representatives",
                                         "congressman", "congresswoman")}
RARE_FIELDS = ("foreign_entities", "affiliated_organizations", "covered_positions",
               "conviction_disclosures")

COLUMNS = {
    "peer_anomalies": ["filing_uuid", "group_key", "segment", "measure", "measure_value", "group_n",
                       "group_median", "score", "ratio_to_median", "direction", "low_confidence",
                       "client_name", "filing_year", "filing_period", "filing_document_url", "why",
                       "query_json"],
    "one_shot_whales": ["filing_uuid", "group_key", "group_count", "group_sum", "sum_percentile_rank",
                        "measure", "measure_value", "registrant_name", "filing_year", "filing_period",
                        "filing_document_url", "why", "query_json"],
    "boilerplate": ["description", "kind", "n_filings", "n_registrants", "n_clients", "top_registrant",
                    "top_registrant_share", "filing_uuid", "filing_document_url", "example_filing_uuids",
                    "query_json"],
    "slips": ["registrant_name", "filing_uuid", "paired_filing_uuid", "kind", "detail", "norm",
              "client_name", "filing_document_url", "query_json"],
    "revolving_door": ["filing_uuid", "registrant_name", "client_name", "lobbyist", "covered_position",
                       "government_entity", "match_kind", "filing_document_url", "query_json"],
    "foreign_principals": ["filing_uuid", "client_name", "foreign_entity", "ownership_percentage",
                           "contribution", "country", "ppb_country", "registrant_name", "issue_codes",
                           "government_entities", "fara_check", "fara_check_how", "filing_document_url",
                           "query_json"],
}


# ---------------------------------------------------------------------------- helpers

def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _q(**params):
    return json.dumps(params, sort_keys=True)


def _url(row):
    return (row.get("filing_document_url") or "").strip() or PRINT_URL % row.get("filing_uuid", "")


def _urls(filings):
    return {f["filing_uuid"]: _url(f) for f in (filings or []) if f.get("filing_uuid")}


def _tokens(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _percentile(sorted_vals, pct):
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return float(sorted_vals[int(k)])
    return sorted_vals[lo] * (hi - k) + sorted_vals[hi] * (k - lo)


def _fold(ratio):
    return float("inf") if ratio <= 0 else max(ratio, 1.0 / ratio)


# ---------------------------------------------------------------------------- the hunts

def peer_anomalies(filings, measure="income", by="registrant_name", segment="filing_type",
                   threshold=3.5, min_peers=5, per_group_cap=3, min_ratio=2.0, k=50):
    """Filings whose ``measure`` sits far from the filer's own baseline, both sides.

    Groups by (``by``, ``segment``) so a quarterly figure is never pooled with a year-to-date one.
    Scores in log space (money is multiplicative: a tenfold jump and a tenth-sized report both
    show), flags |z| >= ``threshold`` and drops a row whose fold change from the group median is
    under ``min_ratio`` (statistically extreme, materially ordinary). ``per_group_cap`` keeps one
    filer from filling the list; rows rank by fold change.
    """
    query = _q(hunt="peer_anomalies", measure=measure, by=by, segment=segment, threshold=threshold,
               min_peers=min_peers, per_group_cap=per_group_cap, min_ratio=min_ratio, k=k)
    groups = defaultdict(list)
    for f in filings:
        v = _num(f.get(measure))
        key = (f.get(by) or "").strip()
        if v is None or v <= 0 or not key:
            continue
        groups[(key, (f.get(segment) or "").strip() if segment else "")].append((f, v))
    out = []
    for (name, seg), recs in groups.items():
        n = len(recs)
        if n < min_peers:
            continue
        ys = [math.log(v) for _, v in recs]
        med = statistics.median(ys)
        devs = [abs(y - med) for y in ys]
        mad = statistics.median(devs)
        if mad > 0:
            scale = mad * _MAD_TO_SIGMA
        else:
            mean_ad = statistics.fmean(devs)
            if mean_ad == 0:
                continue
            scale = mean_ad * _MEANAD_TO_SIGMA
        median_raw = statistics.median(v for _, v in recs)
        for (f, v), y in zip(recs, ys):
            z = (y - med) / scale
            if abs(z) < threshold:
                continue
            ratio = v / median_raw if median_raw else float("inf")
            if _fold(ratio) < min_ratio:
                continue
            direction = "high" if z > 0 else "low"
            out.append({
                "filing_uuid": f.get("filing_uuid", ""), "group_key": name, "segment": seg,
                "measure": measure, "measure_value": "%g" % v, "group_n": str(n),
                "group_median": "%g" % median_raw, "score": "%.2f" % z,
                "ratio_to_median": "%.3f" % ratio, "direction": direction,
                "low_confidence": "yes" if n < _LOW_CONF_N else "",
                "client_name": f.get("client_name", ""), "filing_year": f.get("filing_year", ""),
                "filing_period": f.get("filing_period", ""), "filing_document_url": _url(f),
                "why": "%s %g is %.1fx the %s peer median %g (z %+.1f, n %d%s)" % (
                    measure, v, ratio, by, median_raw, z, n, (", %s %s" % (segment, seg)) if seg else ""),
                "query_json": query, "_fold": _fold(ratio), "_gk": (name, seg)})
    out.sort(key=lambda r: r["_fold"], reverse=True)
    kept, seen = [], Counter()
    for r in out:
        if per_group_cap and seen[r["_gk"]] >= per_group_cap:
            continue
        seen[r["_gk"]] += 1
        kept.append(r)
    for r in kept:
        r.pop("_fold"), r.pop("_gk")
    return kept[:k]


def one_shot_whales(filings, by="client_name", measure="income", max_count=1, rarity_pct=95.0, k=50):
    """A ``by`` group seen at most ``max_count`` times whose summed ``measure`` lands in the top
    percentile of all group sums: one fight rather than a relationship."""
    query = _q(hunt="one_shot_whales", by=by, measure=measure, max_count=max_count,
               rarity_pct=rarity_pct, k=k)
    groups = defaultdict(list)
    for f in filings:
        v = _num(f.get(measure))
        key = (f.get(by) or "").strip()
        if v is None or not key:
            continue
        groups[key].append((f, v))
    if not groups:
        return []
    sums = {name: sum(v for _, v in recs) for name, recs in groups.items()}
    ordered = sorted(sums.values())
    thresh = _percentile(ordered, rarity_pct)
    out = []
    for name, recs in groups.items():
        total = sums[name]
        if len(recs) > max_count or total < thresh:
            continue
        rank = 100.0 * bisect.bisect_left(ordered, total) / len(ordered)
        for f, v in recs:
            out.append({
                "filing_uuid": f.get("filing_uuid", ""), "group_key": name, "group_count": str(len(recs)),
                "group_sum": "%g" % total, "sum_percentile_rank": "%.1f" % rank, "measure": measure,
                "measure_value": "%g" % v, "registrant_name": f.get("registrant_name", ""),
                "filing_year": f.get("filing_year", ""), "filing_period": f.get("filing_period", ""),
                "filing_document_url": _url(f),
                "why": "%s %r appears %d time(s) with total %s %g, above %.0f%% of %s totals" % (
                    by, name, len(recs), measure, total, rank, by),
                "query_json": query})
    out.sort(key=lambda r: float(r["group_sum"]), reverse=True)
    return out[:k]


def boilerplate(activities, min_copies=3, mill_share=0.8, filings=None):
    """Activity descriptions repeated word for word across filings. One registrant carrying
    ``mill_share`` or more of the copies across three or more clients is a template mill; three or
    more registrants on the same phrase is the herd; the rest is a repeat."""
    query = _q(hunt="boilerplate", min_copies=min_copies, mill_share=mill_share)
    urls = _urls(filings)
    groups = defaultdict(list)
    forms = defaultdict(Counter)
    seen = set()
    for a in activities:
        desc = " ".join((a.get("description") or "").split())
        if not desc:
            continue
        key = desc.lower().rstrip(".").strip()
        uuid = a.get("filing_uuid", "")
        if (key, uuid, a.get("registrant_name", ""), a.get("client_name", "")) in seen:
            continue    # one row per lobbyist on an activity; the description counts once per filing
        seen.add((key, uuid, a.get("registrant_name", ""), a.get("client_name", "")))
        groups[key].append(a)
        forms[key][desc] += 1
    out = []
    for key, rows in groups.items():
        filings_set = {r.get("filing_uuid", "") for r in rows}
        if len(filings_set) < min_copies:
            continue
        regs = Counter()
        for uuid in filings_set:
            reg = next(r.get("registrant_name", "") for r in rows if r.get("filing_uuid") == uuid)
            regs[reg] += 1
        clients = {r.get("client_name", "") for r in rows}
        top, top_n = regs.most_common(1)[0]
        share = top_n / len(filings_set)
        if share >= mill_share and len(clients) >= 3:
            kind = "mill"
        elif len(regs) >= 3:
            kind = "herd"
        else:
            kind = "repeat"
        examples = sorted(filings_set)
        first = examples[0]
        out.append({
            "description": forms[key].most_common(1)[0][0], "kind": kind,
            "n_filings": str(len(filings_set)), "n_registrants": str(len(regs)),
            "n_clients": str(len(clients)), "top_registrant": top, "top_registrant_share": "%.2f" % share,
            "filing_uuid": first, "filing_document_url": urls.get(first) or PRINT_URL % first,
            "example_filing_uuids": "; ".join(examples[:5]), "query_json": query})
    out.sort(key=lambda r: (-int(r["n_filings"]), r["description"]))
    return out


def _base_type(ftype):
    """The filing type an amendment amends: Q2A amends Q2; RA, MA and YA amend RR, MM and YY."""
    t = (ftype or "").strip().upper()
    if len(t) < 2 or not t.endswith("A"):
        return None
    base = t[:-1]
    return base * 2 if base in ("R", "M", "Y") else base


def slips(filings, activities, min_filings=10, rare_share=0.1, length_factor=3.0, min_long_chars=300):
    """A high-volume filer's departures from its own template: a field it almost always leaves
    blank filled in (``rare_field:<field>``), an activity description far longer than its median
    (``long_description``), and an amendment set beside the filing it amends (``amendment_pair``).
    The ``norm`` column states the filer's own baseline the row departs from."""
    query = _q(hunt="slips", min_filings=min_filings, rare_share=rare_share, length_factor=length_factor,
               min_long_chars=min_long_chars)
    by_reg = defaultdict(list)
    for f in filings:
        by_reg[(f.get("registrant_id") or f.get("registrant_name") or "").strip()].append(f)
    acts_by_reg = defaultdict(list)
    for a in activities or []:
        acts_by_reg[(a.get("registrant_id") or a.get("registrant_name") or "").strip()].append(a)
    out = []
    for reg_key, rows in by_reg.items():
        n = len(rows)
        if n < min_filings or not reg_key:
            continue
        reg_name = rows[0].get("registrant_name", "")
        base = {"registrant_name": reg_name, "paired_filing_uuid": "", "query_json": query}
        for field in RARE_FIELDS:
            if field not in rows[0]:
                continue
            filled = [f for f in rows if (f.get(field) or "").strip()]
            if filled and len(filled) / n <= rare_share:
                for f in filled:
                    out.append(dict(base, filing_uuid=f.get("filing_uuid", ""), kind="rare_field:" + field,
                                    detail=(f.get(field) or "")[:200],
                                    norm="%s empty on %d of %d filings" % (field, n - len(filled), n),
                                    client_name=f.get("client_name", ""), filing_document_url=_url(f)))
        acts = acts_by_reg.get(reg_key) or []
        lengths = [len(" ".join((a.get("description") or "").split())) for a in acts]
        lengths = [x for x in lengths if x]
        if lengths:
            med = statistics.median(lengths)
            floor = max(min_long_chars, length_factor * med)
            urls = _urls(rows)
            seen = set()
            for a in acts:
                desc = " ".join((a.get("description") or "").split())
                uuid = a.get("filing_uuid", "")
                if len(desc) >= floor and (uuid, desc) not in seen:
                    seen.add((uuid, desc))
                    out.append(dict(base, filing_uuid=uuid, kind="long_description",
                                    detail="%d chars: %s" % (len(desc), desc[:160]),
                                    norm="median description %d chars over %d activity rows" % (med, len(lengths)),
                                    client_name=a.get("client_name", ""),
                                    filing_document_url=urls.get(uuid) or PRINT_URL % uuid))
        groups = defaultdict(list)
        for f in rows:
            groups[(f.get("client_id") or f.get("client_name"), f.get("filing_year"), f.get("filing_period"))].append(f)
        for members in groups.values():
            for amend in members:
                b = _base_type(amend.get("filing_type"))
                if not b:
                    continue
                orig = next((m for m in members if (m.get("filing_type") or "").strip().upper() == b), None)
                if orig is None:
                    continue
                changes = ["%s %s -> %s" % (c, orig.get(c, ""), amend.get(c, ""))
                           for c in ("income", "expenses", "n_activities") if orig.get(c, "") != amend.get(c, "")]
                out.append(dict(base, filing_uuid=amend.get("filing_uuid", ""),
                                paired_filing_uuid=orig.get("filing_uuid", ""), kind="amendment_pair",
                                detail="; ".join(changes) or "no change in income, expenses or activity count",
                                norm="%s amends %s for the same client and period" % (
                                    amend.get("filing_type", ""), orig.get("filing_type", "")),
                                client_name=amend.get("client_name", ""), filing_document_url=_url(amend)))
    return out


def _entity_match(entity, covered_position):
    """body_named when the covered position carries the body's own distinguishing words (or the
    whole name, for a body made only of generic words); chamber when a chamber-level entity is met
    by a chamber word in the position; None otherwise."""
    name = re.sub(r"\([^)]*\)", " ", entity or "").replace("-", " ")
    ent_tokens = _tokens(name)
    cp_tokens = _tokens(covered_position)
    cp_set = set(cp_tokens)
    phrase = " ".join(ent_tokens)
    if phrase in CHAMBERS:
        return "chamber" if any(t in cp_set for t in CHAMBERS[phrase]) else None
    distinctive = [t for t in ent_tokens if t not in STOP]
    if distinctive:
        return "body_named" if all(t in cp_set for t in distinctive) else None
    if phrase and phrase in " ".join(cp_tokens):
        return "body_named"
    return None


def revolving_door(activities, filings=None):
    """Activity rows whose covered position names a body the same filing lobbied."""
    query = _q(hunt="revolving_door")
    urls = _urls(filings)
    out, seen = [], set()
    for a in activities:
        cp = (a.get("covered_position") or "").strip()
        ents = [e.strip() for e in (a.get("government_entities") or "").split(";") if e.strip()]
        if not cp or not ents:
            continue
        who = ("%s %s" % (a.get("lobbyist_first_name", ""), a.get("lobbyist_last_name", ""))).strip()
        for ent in ents:
            kind = _entity_match(ent, cp)
            if kind is None:
                continue
            key = (a.get("filing_uuid", ""), who, ent, kind)
            if key in seen:
                continue
            seen.add(key)
            uuid = a.get("filing_uuid", "")
            out.append({"filing_uuid": uuid, "registrant_name": a.get("registrant_name", ""),
                        "client_name": a.get("client_name", ""), "lobbyist": who, "covered_position": cp,
                        "government_entity": ent, "match_kind": kind,
                        "filing_document_url": urls.get(uuid) or PRINT_URL % uuid, "query_json": query})
    out.sort(key=lambda r: (r["match_kind"] != "body_named", r["filing_uuid"], r["government_entity"]))
    return out


FARA_HOW = ("run_fara: look the registrant up as a FARA registrant and the foreign entity up as a "
            "foreign principal; a hit is a record, a zero carries the search's matching rule")


def foreign_principals(filings, foreign=None):
    """One row per foreign entity disclosed on a filing (ownership or contribution), with the
    FARA check left pending for the driver that can run it. Affiliated organizations are not
    foreign principals and are left out."""
    query = _q(hunt="foreign_principals")
    by_uuid = {f.get("filing_uuid", ""): f for f in filings}
    out = []
    if foreign is not None:
        for r in foreign:
            if (r.get("kind") or "") != "foreign_entity":
                continue
            f = by_uuid.get(r.get("filing_uuid", ""), {})
            out.append({"filing_uuid": r.get("filing_uuid", ""), "client_name": r.get("client_name", ""),
                        "foreign_entity": r.get("name", ""), "ownership_percentage": r.get("ownership_percentage", ""),
                        "contribution": r.get("contribution", ""), "country": r.get("country", ""),
                        "ppb_country": r.get("ppb_country", ""), "registrant_name": f.get("registrant_name", ""),
                        "issue_codes": f.get("issue_codes", ""), "government_entities": f.get("government_entities", ""),
                        "fara_check": "pending", "fara_check_how": FARA_HOW,
                        "filing_document_url": _url(f) if f else PRINT_URL % r.get("filing_uuid", ""),
                        "query_json": query})
    else:
        for f in filings:
            for name in [x.strip() for x in (f.get("foreign_entities") or "").split(";") if x.strip()]:
                out.append({"filing_uuid": f.get("filing_uuid", ""), "client_name": f.get("client_name", ""),
                            "foreign_entity": name, "ownership_percentage": "", "contribution": "",
                            "country": "", "ppb_country": "", "registrant_name": f.get("registrant_name", ""),
                            "issue_codes": f.get("issue_codes", ""), "government_entities": f.get("government_entities", ""),
                            "fara_check": "pending", "fara_check_how": FARA_HOW,
                            "filing_document_url": _url(f), "query_json": query})
    out.sort(key=lambda r: (r["filing_uuid"], r["foreign_entity"]))
    return out


# name -> (function, the tables it needs, the optional table it uses)
HUNTS = OrderedDict([
    ("peer_anomalies", (lambda t: peer_anomalies(t["filings"]), ("filings",))),
    ("one_shot_whales", (lambda t: one_shot_whales(t["filings"]), ("filings",))),
    ("boilerplate", (lambda t: boilerplate(t["activities"], filings=t.get("filings")), ("activities",))),
    ("slips", (lambda t: slips(t["filings"], t["activities"]), ("filings", "activities"))),
    ("revolving_door", (lambda t: revolving_door(t["activities"], t.get("filings")), ("activities",))),
    ("foreign_principals", (lambda t: foreign_principals(t["filings"], t.get("foreign")), ("filings",))),
])


# ---------------------------------------------------------------------------- the run

def _read(path):
    if not path:
        return None
    with io.open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _write(path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def run(tables, out, hunts=None, expect=None, today=None):
    """Run the named hunts over ``tables`` (a dict of filings/activities/foreign row lists), write
    one CSV per hunt plus RUN_DIGEST.md and a sha256 manifest under ``out``. Returns
    (counts, misses): counts maps hunt -> rows or None for NOT RUN; misses lists the planted
    expectations no hunt satisfied."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    names = list(hunts or HUNTS)
    counts, results = OrderedDict(), {}
    for name in names:
        fn, needs = HUNTS[name]
        if any(tables.get(t) is None for t in needs):
            counts[name] = None
            continue
        rows = fn(tables)
        results[name] = rows
        counts[name] = len(rows)
        _write(out / ("%s.csv" % name), rows, COLUMNS[name])
    misses = []
    for hunt, uuid in (expect or []):
        found = any(r.get("filing_uuid") == uuid or r.get("paired_filing_uuid") == uuid
                    for r in results.get(hunt) or [])
        if not found:
            misses.append((hunt, uuid))
    lines = ["# LDA hunts, %s" % (today or date.today().isoformat()), "",
             "Every row is a LEAD: a filing to read with its kill check (the pattern library, "
             "docs/Investigation_Records_Map.md) before anything is written down. A peer or whale figure "
             "is query-cited (query_json); the filing at filing_document_url is the record. Nothing here "
             "touched canon or matched a name to a node.", "",
             "Population: %d filings, %s activity rows, %s foreign or affiliated rows. Peer baselines cover "
             "this population only." % (len(tables.get("filings") or []),
                                         "no" if tables.get("activities") is None else len(tables["activities"]),
                                         "no" if tables.get("foreign") is None else len(tables["foreign"])), ""]
    for name in names:
        fn, needs = HUNTS[name]
        if counts[name] is None:
            lines.append("- %s: NOT RUN (needs %s)" % (name, ", ".join("%s.csv" % t for t in needs)))
        else:
            lines.append("- %s: %d lead row(s) -> %s.csv" % (name, counts[name], name))
    if expect:
        lines += ["", "## Known answers"]
        for hunt, uuid in expect:
            hit = (hunt, uuid) not in misses
            lines.append("- %s %s: %s" % (hunt, uuid, "HIT" if hit else "PROBE-MISS; the run is VOID"))
    (out / "RUN_DIGEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.glob("*.csv"))}
    (out / "stage_manifest.sha256.json").write_text(json.dumps(manifest, indent=1, sort_keys=True),
                                                     encoding="utf-8", newline="\n")
    return counts, misses


def main(argv=None):
    ap = argparse.ArgumentParser(description="Deterministic hunts over staged LDA tables (lead-emit-only).")
    ap.add_argument("--filings", required=True)
    ap.add_argument("--activities")
    ap.add_argument("--foreign")
    ap.add_argument("--out", required=True)
    ap.add_argument("--hunt", action="append", choices=list(HUNTS), help="a hunt to run; repeatable (default all)")
    ap.add_argument("--expect", action="append", metavar="HUNT=FILING_UUID",
                    help="a planted known answer; a miss voids the run (exit 2)")
    args = ap.parse_args(argv)
    expect = []
    for e in args.expect or []:
        if "=" not in e:
            ap.error("--expect takes HUNT=FILING_UUID")
        hunt, uuid = e.split("=", 1)
        if hunt not in HUNTS:
            ap.error("unknown hunt %r" % hunt)
        expect.append((hunt, uuid))
    tables = {"filings": _read(args.filings), "activities": _read(args.activities), "foreign": _read(args.foreign)}
    counts, misses = run(tables, args.out, args.hunt, expect)
    for name, n in counts.items():
        print("%s: %s" % (name, "NOT RUN" if n is None else "%d lead row(s)" % n))
    if misses:
        for hunt, uuid in misses:
            print("PROBE-MISS: %s did not return %s; the run is VOID" % (hunt, uuid))
        return 2
    print("staged to %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
