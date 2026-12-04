#!/usr/bin/env python3
"""migration: FtM-named BARE identifier columns in nodes_v2.

Series V4 (after V1 cikCode-column, V2 typed amounts, IDKEYS native Identification).
Deterministic, no LLM. DEFAULT = dry-run (writes the migrated nodes + a staged canon
dir under work/ftm_align_idcols/migrate_dry/, read-only over canon). --apply writes
data/nodes_v2.csv in place with a .bak.ftm_align_idcols alongside. ASCII-only stdout
(cp1252 lane). CRLF-safe IO (open(newline="", encoding="utf-8")).

WHAT IT DOES (the deterministic contract):
  * ADD 9 bare FtM-named id columns: uniqueEntityId, vatCode, cageCode, giiNumber,
    isin, isinCode, ticker, wikidataId, dunsCode.
  * MOVE each native identifier's value out of the registrationNumber/external_ids
    KEY:VALUE tokens into its own column, BARE. The destination value is driven by
    idfields.parse_node_ids on the PRE-migration row -- i.e. the column literally
    stores what the projector already extracts -- so the canon->FtM native-id
    projection becomes a pure PASS-THROUGH and the export is byte-identical by
    construction. (UEI->uniqueEntityId, VAT->vatCode, CAGE->cageCode,
    WIKIDATA->wikidataId, DUNS->dunsCode, GIIN->giiNumber, ISIN->isin[Security]/
    isinCode[Company], TICKER/NASDAQ/NYSE*->ticker, bare-own-CIK->cikCode[unpadded],
    LEI->leiCode, EIN(token or labelled column)->taxNumber[label stripped, BARE].)
  * STRIP the moved native-id tokens from registrationNumber + external_ids, leaving
    the no-FtM-property schemes (PFID/CRD/SEC#/FEC/FARA/SoS...) and the qualified CIK
    (CIK_GP/CIK_GROUP/CIK_TECHMGMT -- the parent/sub trap) UNCHANGED and in order.

GATES (inline, BEFORE any write):
  * no UNKNOWN token KEY (a non-native, non-scheme key is a STOP, never a silent move).
  * a stray ISIN on neither a Security nor a Company is a STOP.
  * no duplicate cikCode across distinct nodes (the V1 content-validity contract).
  * per-node projector-input identity: parse_node_ids(old_row) == parse_node_ids(new_row)
    for every node (the byte-identical export guarantee at the row level).
  * 0 native-id tokens remain; schemes + qualified-CIK unchanged.
"""
import csv
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(errors="replace")
sys.path.insert(0, ".")
from wt import paths
from wt.ftm_export import idfields, model_spec

APPLY = "--apply" in sys.argv

NEW_COLS = ["uniqueEntityId", "vatCode", "cageCode", "giiNumber", "isin",
            "isinCode", "ticker", "wikidataId", "dunsCode"]

# native-id token KEYs that MOVE out of registrationNumber/external_ids into a column.
TICKER_KEYS = {"TICKER", "NASDAQ", "NYSE", "NYSE_AMERICAN", "AMEX"}
NATIVE_REMOVE_KEYS = (
    {"CIK", "UEI", "EIN", "LEI"}
    | set(idfields._NATIVE_TOKEN_PROPS)      # VAT/CAGE/WIKIDATA/DUNS/ISIN/GIIN
    | TICKER_KEYS
)
SCHEME_KEYS = {k.upper() for k in model_spec.SCHEME_AUTHORITY}
_QUALIFIED_CIK = re.compile(r"^CIK[_-]", re.IGNORECASE)
_SEP = re.compile(r"[;,]+")


def seg_key(seg: str) -> str:
    """The (uppercased) KEY of one raw token segment, '' for a bare value."""
    s = seg.strip()
    ci, ei = s.find(":"), s.find("=")
    idx = min([i for i in (ci, ei) if i >= 0], default=-1)
    return s[:idx].strip().upper() if idx >= 0 else ""


def classify_key(k: str) -> str:
    if not k:
        return "BARE_VALUE"
    if _QUALIFIED_CIK.match(k):
        return "QUALIFIED_CIK"
    if k in NATIVE_REMOVE_KEYS:
        return "NATIVE_MOVE"
    if k in SCHEME_KEYS:
        return "SCHEME_STAY"
    return "UNKNOWN"


def strip_native(raw: str) -> str:
    """Drop the native-id tokens; keep schemes / qualified-CIK / bare values verbatim
    and in order (rejoined with ';')."""
    if not raw:
        return raw or ""
    kept = []
    for seg in _SEP.split(raw):
        s = seg.strip()
        if not s:
            continue
        if classify_key(seg_key(s)) == "NATIVE_MOVE":
            continue
        kept.append(s)
    return ";".join(kept)


def dest(canon: Path) -> Path:
    if APPLY:
        return canon
    d = paths.WORK / "ftm_align_idcols" / "migrate_dry"
    d.mkdir(parents=True, exist_ok=True)
    return d / canon.name


def load(p):
    with open(p, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        return r.fieldnames, list(r)


def stop(msg):
    print("STOP:", msg)
    sys.exit(3)


def main():
    nf, nodes = load(paths.NODES)
    if any(c in nf for c in NEW_COLS):
        stop(f"a new column already exists in nodes_v2 header (already migrated?): "
             f"{[c for c in NEW_COLS if c in nf]}")
    fields = list(nf) + NEW_COLS

    fill = Counter()
    native_tokens_before = 0
    migrated_rows = []
    parse_diffs = []        # (node_id, old, new) -- must stay empty
    scheme_changed = []     # (node_id, before_scheme_segs, after_scheme_segs)

    for r in nodes:
        old = dict(r)                                   # the pre-migration row
        ids = idfields.parse_node_ids(old)              # what the projector extracts

        # count native tokens present before (for the expected-delta + 0-after assert)
        for fld in ("registrationNumber", "external_ids"):
            for seg in _SEP.split(old.get(fld) or ""):
                if seg.strip() and classify_key(seg_key(seg)) == "NATIVE_MOVE":
                    native_tokens_before += 1
                if seg.strip() and classify_key(seg_key(seg)) == "UNKNOWN":
                    stop(f"UNKNOWN token key on {r['id']} {fld}: {seg.strip()!r} "
                         "(a new scheme -- surface, do not move)")

        new = dict(r)
        for c in NEW_COLS:
            new[c] = ""

        # --- existing FtM-named columns: BARE pass-through (driven by the reader) ---
        # leiCode is NOT rewritten (0 LEI tokens move; the original cell stays byte-identical).
        new["cikCode"] = ids["cik"] or ""               # bare, unpadded (_digits)
        new["taxNumber"] = ids["ein"] or ""             # EIN: label stripped, BARE

        # --- the 9 new bare columns (driven by the reader) ---
        new["uniqueEntityId"] = ids["uei"] or ""
        new["ticker"] = ids["ticker"] or ""
        for prop, val in ids.get("native", {}).items():
            if prop == "isin":
                sch = (r.get("schema") or "").strip()
                has_cik = bool(ids["cik"])
                if sch == "Security":
                    new["isin"] = val
                elif has_cik:                            # a Company's ISIN
                    new["isinCode"] = val
                else:
                    stop(f"stray ISIN on {r['id']} (schema={sch!r}, no CIK) -- "
                         "neither Security nor Company; surface, do not move")
            else:
                new[prop] = val                          # vat/cage/wikidata/duns/giin

        # --- strip the moved native-id tokens; keep schemes/qualified-CIK verbatim ---
        before_scheme = {fld: [s.strip() for s in _SEP.split(old.get(fld) or "")
                               if s.strip() and classify_key(seg_key(s)) != "NATIVE_MOVE"]
                         for fld in ("registrationNumber", "external_ids")}
        new["registrationNumber"] = strip_native(old.get("registrationNumber") or "")
        new["external_ids"] = strip_native(old.get("external_ids") or "")
        after_scheme = {fld: [s.strip() for s in _SEP.split(new.get(fld) or "") if s.strip()]
                        for fld in ("registrationNumber", "external_ids")}
        if before_scheme != after_scheme:
            scheme_changed.append((r["id"], before_scheme, after_scheme))

        # --- per-node projector-input identity (the byte-identical guarantee) ---
        new_ids = idfields.parse_node_ids(new)
        if new_ids != ids:
            parse_diffs.append((r["id"], ids, new_ids))

        for c in NEW_COLS + ["cikCode", "taxNumber", "leiCode"]:
            if (new.get(c) or "").strip():
                fill[c] += 1
        migrated_rows.append(new)

    # ---- content-validity gates -------------------------------------------------
    if parse_diffs:
        for nid, o, n in parse_diffs[:10]:
            print(f"  PARSE-DIFF {nid}\n    old={o}\n    new={n}")
        stop(f"per-node projector-input identity FAILED on {len(parse_diffs)} nodes "
             "(the migration changed what the projector extracts -- NOT byte-identical)")
    if scheme_changed:
        for nid, b, a in scheme_changed[:10]:
            print(f"  SCHEME-CHANGED {nid}\n    before={b}\n    after={a}")
        stop(f"scheme/qualified-CIK token set changed on {len(scheme_changed)} nodes "
             "(only native-id tokens may move)")
    # 0 native-id tokens remain anywhere
    remain = 0
    for r in migrated_rows:
        for fld in ("registrationNumber", "external_ids"):
            for seg in _SEP.split(r.get(fld) or ""):
                if seg.strip() and classify_key(seg_key(seg)) == "NATIVE_MOVE":
                    remain += 1
    if remain:
        stop(f"{remain} native-id tokens REMAIN in registrationNumber/external_ids")
    # no duplicate cikCode across distinct nodes (V1 contract)
    dups = {c: n for c, n in Counter(
        r["cikCode"] for r in migrated_rows if (r.get("cikCode") or "").strip()).items()
        if n > 1}
    if dups:
        offenders = {c: [r["id"] for r in migrated_rows if r.get("cikCode") == c] for c in dups}
        stop(f"duplicate cikCode across nodes: {offenders}")

    # ---- write ------------------------------------------------------------------
    out = dest(paths.NODES)
    if APPLY:
        shutil.copy2(paths.NODES, str(paths.NODES) + ".bak.ftm_align_idcols")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(migrated_rows)

    # stage a full canon dir (CanonSource.from_dir naming) for the export gate (dry-run)
    if not APPLY:
        sd = paths.WORK / "ftm_align_idcols" / "staged_canon"
        sd.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, sd / "nodes.csv")
        shutil.copy2(paths.EDGES, sd / "edges_core.csv")
        shutil.copy2(paths.EDGES_LEAF, sd / "edges_leaf.csv")
        shutil.copy2(paths.DOCUMENTS, sd / "documents.csv")
        shutil.copy2(paths.DEALS, sd / "deals.csv")

    print(f"MODE: {'APPLY (canon + .bak.ftm_align_idcols)' if APPLY else 'DRY-RUN (work/ftm_align_idcols/migrate_dry/ + staged_canon/)'}")
    print(f"nodes_v2: rows={len(migrated_rows)} (0 added/removed); +{len(NEW_COLS)} columns -> {out}")
    print(f"native-id tokens moved out: {native_tokens_before} (0 remain)")
    print("per-column populated (post-move):")
    for c in NEW_COLS + ["cikCode", "taxNumber", "leiCode"]:
        print(f"    {c:18s} {fill[c]}")
    print("GATES: per-node projector-input identity OK; schemes+qualified-CIK unchanged; "
          "0 native tokens remain; no duplicate cikCode.")


if __name__ == "__main__":
    main()
