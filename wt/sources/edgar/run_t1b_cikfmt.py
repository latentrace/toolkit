"""T1-B batch 4: CIK-token padding normalization (kickoff §5, signed UNPADDED).

    py -3.13 -m wt.sources.edgar.run_t1b_cikfmt                 # stage diff, stop
    py -3.13 -m wt.sources.edgar.run_t1b_cikfmt --apply --expect-sha <hex>

Converts the legacy zero-padded CIK tokens (e.g. CIK:0000012345 ->
CIK:12345) in nodes_v2.csv registrationNumber. Format-only: token VALUES are
never altered (a suspect CIK stays a leads-queue question); other tokens
in the field untouched; every changed row gets a [NORMALIZED] note addendum.

Stage mode writes work/t1b_cikfmt_diff.csv + runlog and STOPS for the maintainer review
(kickoff §6 step 4). Apply mode requires --expect-sha (the reviewed diff's
sha256, recorded in the kickoff §7 slot), re-derives the transformation from
live canonical, asserts it still matches the reviewed diff exactly, then does
the surgical CRLF line-rewrite with per-row stability proof and .bak.

Expected deltas (asserted before write): nodes rows Δ0; modified exactly the
staged ids (cols registrationNumber+notes only); documents/edges/leaf/deals
byte-identical by hash.
"""
import argparse
import csv
import datetime
import hashlib
import io
import re
import shutil
import sys

import pandas as pd

from wt.paths import DEALS, DOCUMENTS, EDGES, EDGES_LEAF, NODES, WORK

PAD_TOKEN = re.compile(r"\bCIK:0+(\d+)\b")
MUTABLE_COLS = {"registrationNumber", "notes"}
CRLF = "\r\n"


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _serialize(fields):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow(fields)
    return buf.getvalue()


def _cell(v):
    return "" if pd.isna(v) else str(v)


def derive(nodes, today):
    """(new_nodes, change_records) — unpad CIK tokens, note each change."""
    out = nodes.copy()
    recs = []
    for i in out.index:
        reg = _cell(out.at[i, "registrationNumber"])
        new_reg = PAD_TOKEN.sub(lambda m: f"CIK:{m.group(1)}", reg)
        if new_reg == reg:
            continue
        out.at[i, "registrationNumber"] = new_reg
        note = (f"[NORMALIZED {today}: CIK token unpadded per the kickoff "
                "decision; "
                f"was {';'.join(t for t in reg.split(';') if 'CIK:0' in t)}]")
        out.at[i, "notes"] = (_cell(out.at[i, "notes"]) + " " + note).strip()
        recs.append({"org_id": out.at[i, "id"], "name": _cell(out.at[i, "name"]),
                     "registrationNumber_before": reg,
                     "registrationNumber_after": new_reg})
    return out, recs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--expect-sha", default="",
                    help="sha256 of the the maintainer-reviewed staged diff (required with --apply)")
    args = ap.parse_args()
    today = datetime.date.today().isoformat()
    diff_path = WORK / "t1b_cikfmt_diff.csv"
    mode = "apply" if args.apply else "stage"
    log = [f"T1-B CIK-format normalization [{mode}] — start "
           f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}"]

    def fail(msg):
        log.append(f"ABORT: {msg}")
        (WORK / f"t1b_cikfmt_runlog_{mode}.txt").write_text("\n".join(log) + "\n",
                                                            encoding="utf-8")
        print("\n".join(log))
        sys.exit(msg)

    pre = {p.name: _sha(p) for p in (NODES, EDGES, EDGES_LEAF, DOCUMENTS, DEALS)}
    for name, h in pre.items():
        log.append(f"pre sha256 {name}: {h}")

    nodes = pd.read_csv(NODES, dtype=str)
    new_nodes, recs = derive(nodes, today)
    log.append(f"padded-token rows found: {len(recs)} -> "
               f"{[r['org_id'] for r in recs]}")

    if not args.apply:
        pd.DataFrame(recs).to_csv(diff_path, index=False, encoding="utf-8")
        log.append(f"staged {diff_path.name}: {len(recs)} rows, "
                   f"sha256 {_sha(diff_path)}")
        log.append("STAGED ONLY — review gate (kickoff §6 step 4) before apply.")
        (WORK / "t1b_cikfmt_runlog_stage.txt").write_text("\n".join(log) + "\n",
                                                          encoding="utf-8")
        print("\n".join(log))
        return

    if not args.expect_sha:
        fail("--apply requires --expect-sha (the reviewed diff's sha256)")
    dsha = _sha(diff_path)
    if dsha != args.expect_sha.lower():
        fail(f"staged diff sha256 {dsha} != reviewed {args.expect_sha}")
    log.append(f"diff sha256 gate: PASS ({dsha})")
    staged = pd.read_csv(diff_path, dtype=str).fillna("")
    if (list(staged["org_id"]) != [r["org_id"] for r in recs]
            or list(staged["registrationNumber_after"])
            != [r["registrationNumber_after"] for r in recs]):
        fail("live derivation no longer matches the reviewed diff — re-stage")

    if len(new_nodes) != len(nodes):
        fail("nodes row count would change")
    for col in nodes.columns:
        if col not in MUTABLE_COLS and \
                (new_nodes[col].fillna("") != nodes[col].fillna("")).any():
            fail(f"immutable column would change: {col}")
    changed = (new_nodes["registrationNumber"].fillna("")
               != nodes["registrationNumber"].fillna(""))
    if int(changed.sum()) != len(recs):
        fail(f"modified rows {int(changed.sum())} != staged {len(recs)}")
    log.append(f"pre-write deltas: PASS (rows {len(nodes)} unchanged; "
               f"modified == staged {len(recs)})")

    raw = NODES.read_bytes().decode("utf-8")
    lines = raw.split(CRLF)
    if lines.pop() != "":
        fail("nodes_v2.csv does not end with CRLF")
    if len(lines) != len(nodes) + 1:
        fail("line count != header + rows")
    for i in sorted(nodes.index[changed]):
        line_no = i + 1
        if _serialize([_cell(nodes.at[i, c]) for c in nodes.columns]) != lines[line_no]:
            fail(f"stability proof failed on line {line_no}")
        lines[line_no] = _serialize([_cell(new_nodes.at[i, c]) for c in nodes.columns])
    log.append(f"surgical rewrite: {int(changed.sum())} lines, stability proof PASS")

    shutil.copy2(NODES, str(NODES) + ".pre_t1b_cikfmt.bak")
    log.append("bak written: nodes_v2.csv.pre_t1b_cikfmt.bak")
    NODES.write_bytes((CRLF.join(lines) + CRLF).encode("utf-8"))

    back = pd.read_csv(NODES, dtype=str)
    pd.testing.assert_frame_equal(back.fillna(""), new_nodes.fillna(""))
    if back["registrationNumber"].fillna("").str.contains(r"CIK:0\d", regex=True).any():
        fail("padded CIK tokens still present after apply")
    for p in (EDGES, EDGES_LEAF, DOCUMENTS, DEALS):
        if _sha(p) != pre[p.name]:
            fail(f"{p.name} hash CHANGED during apply — concurrent writer")
    log.append("post-write: round-trip == computed; zero padded tokens remain; "
               "documents + edges core/leaf + deals hash-identical")
    log.append(f"post-apply sha256 nodes_v2.csv: {_sha(NODES)}")
    log.append("APPLY COMPLETE "
               + datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
    (WORK / "t1b_cikfmt_runlog_apply.txt").write_text("\n".join(log) + "\n",
                                                      encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main()
