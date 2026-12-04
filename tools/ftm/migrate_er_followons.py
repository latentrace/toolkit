#!/usr/bin/env python3
"""migration (2026-10-02): the canon items an earlier job left for kickoff.

Series V5 after an earlier job (V4, tools/ftm/migrate_align_idcols.py), same shape.
Deterministic, no model. DEFAULT = dry-run: reads canon, writes the staged nodes file, the
cell-level change list and a manifest under the work folder, gates the staged result with
wt.security.safe_apply.stage_and_gate, and writes NO canon. `--apply` writes data/nodes_v2.csv
from the staged bytes only when canon still hashes to the manifest's base and the
re-derived result hashes to the staged file; a .bak.er_followons goes alongside first and a
safe-apply-shaped receipt goes beside them for tools/commit_canon.py.
Apply runs only on the maintainer's explicit in-session go; this script does not check that.
ASCII-only stdout; CRLF-safe IO.

WHAT IT DOES:
  * ADD four columns at the end of nodes_v2: innCode, ogrnCode, idNumber, id_provenance.
    idNumber and id_provenance are added empty (filling them is its own gated job).
  * MOVE every INN= and OGRN= token out of external_ids into innCode / ogrnCode, after the
    scheme's own check digit (wt.graph.anchor_taxonomy.valid).
  * WRITE the remaining KEY=VALUE tokens in external_ids as KEY:VALUE, in place and in order
    (the colon is the LittleSis and CourtListener drivers' own form and registrationNumber's).
  * CLEAR address and jurisdiction where both hold the same Yes, No or Inactive (the
    column-shifted OGE 278e ingest), appending a note that keeps the value.

GATES (before any write; any failure writes nothing):
  * the file is not already migrated; a moved value passes its check digit; one value per
    new column per row; a shifted row's first tag is an OGE 278e extract tag.
  * row count and id order unchanged; every other cell byte-identical; notes keep the old
    text as a prefix; no identifier dropped or added (token multiset over external_ids plus
    the two new columns equals the old external_ids multiset).
  * the FtM projector input (idfields.parse_node_ids) and the near-miss id index
    (near_miss._node_id_tokens) are identical for every row.
  * no INN=, OGRN= or KEY=VALUE token remains in external_ids.
"""
import argparse
import csv
import hashlib
import json
import pathlib
import sys
from collections import Counter
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wt import paths  # noqa
from wt.ftm_export import idfields  # noqa
from wt.graph import anchor_taxonomy as at  # noqa
from wt.graph import near_miss as nm  # noqa
from wt.security import gate  # noqa
from wt.security import safe_apply as sa  # noqa

JOB = "JOB-NZBQSP"
TAG = "[JOB-NZBQSP 2026-10-02"
NEW_COLS = ["innCode", "ogrnCode", "idNumber", "id_provenance"]
MOVE = {"INN": ("innCode", "inn"), "OGRN": ("ogrnCode", "ogrn")}
SHIFT_VALUES = ("Yes", "No", "Inactive")
SHIFT_SOURCE_TAGS = ("[OGE_278E_",)
TOUCHABLE = ("external_ids", "address", "jurisdiction", "notes")
OUT = paths.WORK / "er_followons"
STAGED = OUT / "staged" / "nodes_v2.csv"
MANIFEST = OUT / "MANIFEST.json"
CHANGES = OUT / "cell_changes.csv"
RECEIPT = OUT / "receipt.json"
BAK = ".bak.er_followons"


def out(s):
    sys.stdout.write(str(s).encode("ascii", "replace").decode("ascii") + "\n")


def _is_equals_form(tok):
    """KEY=VALUE where the '=' comes before any ':' (the form being retired)."""
    ei, ci = tok.find("="), tok.find(":")
    return ei > 0 and (ci < 0 or ei < ci)


def shift_note(value):
    return ('%s: cleared address=jurisdiction="%s"; a column-shifted cell from the OGE 278e '
            'extract tagged first in these notes, not an address or a jurisdiction; which 278e '
            'column it came from is not identified]' % (TAG, value))


def migrate(rows, tag=TAG):
    """(new_rows, changes) from canon-shaped rows (header first). changes is a list of
    (id, column, before, after) for every cell that differs, new columns included."""
    hdr = list(rows[0])
    present = [c for c in NEW_COLS if c in hdr]
    if present:
        raise SystemExit("refuse: nodes_v2 already has %s (already migrated?)" % present)
    ix = {c: i for i, c in enumerate(hdr)}
    new_hdr = hdr + NEW_COLS
    new_rows, changes = [new_hdr], []
    for r in rows[1:]:
        row = list(r) + [""] * len(NEW_COLS)
        nid = row[0]
        extra = dict.fromkeys(NEW_COLS, "")
        kept = []
        for tok in [t.strip() for t in row[ix["external_ids"]].split(";") if t.strip()]:
            key, val = at.parse_token(tok)
            if key in MOVE:
                col, anchor_key = MOVE[key]
                if not at.valid(anchor_key, "", val):
                    raise SystemExit("refuse: %s %s=%s fails its check digit" % (nid, key, val))
                if extra[col]:
                    raise SystemExit("refuse: %s carries two values for %s" % (nid, col))
                extra[col] = val
                continue
            if _is_equals_form(tok):
                k, _, v = tok.partition("=")
                tok = "%s:%s" % (k.strip(), v.strip())
            kept.append(tok)
        row[ix["external_ids"]] = ";".join(kept)
        for col in NEW_COLS:
            row[len(hdr) + NEW_COLS.index(col)] = extra[col]
        addr, jur = row[ix["address"]], row[ix["jurisdiction"]]
        if addr in SHIFT_VALUES and addr == jur:
            notes = row[ix["notes"]]
            if not notes.startswith(SHIFT_SOURCE_TAGS):
                raise SystemExit("refuse: %s holds address=jurisdiction=%r but its first tag is "
                                 "not an OGE 278e extract" % (nid, addr))
            if tag in notes:
                raise SystemExit("refuse: %s already carries %s (rerun)" % (nid, tag))
            row[ix["address"]] = ""
            row[ix["jurisdiction"]] = ""
            row[ix["notes"]] = (notes + " " + shift_note(addr).replace(TAG, tag)).strip()
        for i, col in enumerate(new_hdr):
            before = r[i] if i < len(hdr) else ""
            if row[i] != before:
                changes.append((nid, col, before, row[i]))
        new_rows.append(row)
    return new_rows, changes


def _id_multiset(d):
    toks = Counter()
    for tok in [t.strip() for t in (d.get("external_ids") or "").split(";") if t.strip()]:
        key, val = at.parse_token(tok)
        toks[(key, val)] += 1
    for key, (col, _) in MOVE.items():
        if d.get(col):
            toks[(key, d[col])] += 1
    return toks


def gates(old, new):
    """Error strings (empty == green) for a migrated row-list against its source."""
    errs = []
    if new[0] != list(old[0]) + NEW_COLS:
        return ["header is not the old header plus %s" % NEW_COLS]
    if [r[0] for r in old] != [r[0] for r in new]:
        return ["row count or id order changed"]
    hdr = old[0]
    ix = {c: i for i, c in enumerate(hdr)}
    for a, b in zip(old[1:], new[1:]):
        nid = a[0]
        if len(b) != len(new[0]):
            errs.append("%s: row width %d" % (nid, len(b)))
            continue
        for i, col in enumerate(hdr):
            if col not in TOUCHABLE and a[i] != b[i]:
                errs.append("%s: untouched column %s changed" % (nid, col))
        if not b[ix["notes"]].startswith(a[ix["notes"]]):
            errs.append("%s: notes not preserved as a prefix" % nid)
        oa, ob = a[ix["address"]], b[ix["address"]]
        oj, oj2 = a[ix["jurisdiction"]], b[ix["jurisdiction"]]
        if (oa, oj) != (ob, oj2):
            if not (oa in SHIFT_VALUES and oa == oj and ob == "" and oj2 == ""
                    and shift_note(oa) in b[ix["notes"]]):
                errs.append("%s: address/jurisdiction changed outside the column-shift rule" % nid)
        da, db = dict(zip(old[0], a)), dict(zip(new[0], b))
        for col in ("idNumber", "id_provenance"):
            if db[col]:
                errs.append("%s: %s is not empty" % (nid, col))
        if _id_multiset(da) != _id_multiset(db):
            errs.append("%s: identifier dropped or added (external_ids + innCode/ogrnCode)" % nid)
        if idfields.parse_node_ids(da) != idfields.parse_node_ids(db):
            errs.append("%s: FtM projector input differs" % nid)
        fam = nm._family(da.get("schema"))
        if nm._node_id_tokens(da, fam) != nm._node_id_tokens(db, fam):
            errs.append("%s: near-miss id index differs" % nid)
        for tok in [t.strip() for t in db["external_ids"].split(";") if t.strip()]:
            if at.parse_token(tok)[0] in MOVE or _is_equals_form(tok):
                errs.append("%s: token %r left in external_ids" % (nid, tok))
    return errs


def _sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def _summary(changes):
    c = Counter()
    for nid, col, before, after in changes:
        if col in ("innCode", "ogrnCode"):
            c["moved_" + col] += 1
        elif col == "external_ids":
            c["external_ids_rewritten"] += 1
        elif col in ("address", "jurisdiction"):
            c["cleared_" + col] += 1
        elif col == "notes":
            c["notes_appended"] += 1
    c["rows_touched"] = len({ch[0] for ch in changes})
    return dict(sorted(c.items()))


def stage():
    cur = sa.read_rows(paths.NODES)
    new, changes = migrate(cur)
    errs = gates(cur, new)
    if errs:
        for e in errs[:40]:
            out("GATE FAIL " + e)
        raise SystemExit("refuse: %d gate failures; nothing written" % len(errs))
    res = sa.stage_and_gate(paths.DATA, {"nodes_v2.csv": new}, OUT / "staged_gate")
    if not res.green:
        raise SystemExit("refuse: staged result gate-RED: %s" % "; ".join(res.failures))
    sa.write_rows(STAGED, new)
    CHANGES.parent.mkdir(parents=True, exist_ok=True)
    with open(CHANGES, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "column", "before", "after"])
        w.writerows(changes)
    manifest = {
        "job_id": JOB, "base_sha256": _sha(paths.NODES), "staged_sha256": _sha(STAGED),
        "rows": len(cur) - 1, "columns_before": len(cur[0]), "columns_after": len(new[0]),
        "new_columns": NEW_COLS, "cells_changed": len(changes), "counts": _summary(changes),
        "gate": "GREEN", "staged": str(STAGED.relative_to(paths.ROOT)),
    }
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    out("STAGED (no canon write): %s" % json.dumps(manifest, sort_keys=True))
    return manifest


def apply():
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if _sha(paths.NODES) != m["base_sha256"]:
        raise SystemExit("refuse: canon nodes_v2 moved since staging; re-stage")
    if _sha(STAGED) != m["staged_sha256"]:
        raise SystemExit("refuse: staged file edited since staging; re-stage")
    cur = sa.read_rows(paths.NODES)
    new, _ = migrate(cur)
    if gates(cur, new):
        raise SystemExit("refuse: gates fail on re-derivation")
    tmp = OUT / "rederived" / "nodes_v2.csv"
    sa.write_rows(tmp, new)
    if _sha(tmp) != m["staged_sha256"]:
        raise SystemExit("refuse: re-derived bytes differ from the staged file")
    sa.write_bak(paths.NODES, BAK)
    sa.write_rows(paths.NODES, new)
    res = gate.run_checks(gate.load(str(paths.DATA)))
    if not res.green:
        sa.revert(paths.NODES, BAK)
        raise SystemExit("refuse: live gate RED after write; reverted from %s" % BAK)
    receipt = {
        "job_id": JOB, "ts": datetime.now().isoformat(timespec="seconds"), "applied": True,
        "gate": "GREEN", "bak_suffix": BAK,
        "files": {"nodes_v2.csv": {"rows_before": len(cur), "rows_after": len(new), "delta": 0,
                                   "sha256_after": _sha(paths.NODES)}},
        "tier_a_changes": [],
    }
    RECEIPT.write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    out("APPLIED: nodes_v2.csv sha256 %s; receipt %s" % (receipt["files"]["nodes_v2.csv"]
                                                        ["sha256_after"], RECEIPT))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true",
                    help="write canon from the staged bytes (the maintainer's explicit go only)")
    a = ap.parse_args(argv)
    if a.apply:
        apply()
    else:
        stage()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
