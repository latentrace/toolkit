#!/usr/bin/env python3
"""Fold a deprecated vocabulary label in canon onto the label the vocabulary says to USE.

    python3 tools/vocab_fold.py --scheme doc_type --value SEC_filing --job VOCAB-FOLD [--apply]

inputs/vocab/README.md: a deprecated concept or an alternative label keeps its vocabulary row and
names the concept to USE, and "the fold itself is a gated canon pass on the maintainer's go". This tool is the
owned path for that pass (built 2026-10-03, on the vocabulary card's last step).

The USE target comes from the vocabulary, never from the command line: `--value` must resolve
through `wt.vocab` as an alternative label or a deprecated preferred label; an active preferred
label or an unknown value refuses. Per scheme the files are fixed: `doc_type` is documents_v2.csv
keyed by `id`; `relationship_canonical` is edges_v2.csv and edges_v2_leaf.csv keyed by `edge_id`.
A verb fold changes dossier routing, so each run is its own go.

Per matching row the column takes the USE label and `notes` gains one appended tag,
``[VOCAB_FOLD <date>: <column> <old> -> <new>; src=inputs/vocab/<scheme>.csv; job=<JOB>]``.
Gates, all fail-closed: header, row count and id order unchanged; only the column and `notes`
change; prior notes kept as a prefix; every changed cell held the old value and now holds the USE
label; the staged five files gate GREEN.

DEFAULT = dry run: writes vocab_fold/<JOB>/ under work (staged files, MANIFEST.json) and no canon.
`--apply` (the maintainer's explicit go) re-derives, checks canon still hashes to the manifest's base
and the staged bytes to the manifest, writes a .bak per file, writes canon, re-runs the live gate
(RED reverts every file), and writes receipt.json for `tools/commit_canon.py --receipt`. ASCII-only
stdout; CRLF-safe IO through wt.security.safe_apply.
"""
import argparse
import hashlib
import json
import pathlib
import sys
from datetime import date as _date
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wt import paths  # noqa
from wt import vocab  # noqa
from wt.security import gate  # noqa
from wt.security import safe_apply as sa  # noqa

FILES = {"doc_type": (("documents_v2.csv",), "id"),
         "relationship_canonical": (("edges_v2.csv", "edges_v2_leaf.csv"), "edge_id")}


def out(s):
    sys.stdout.write(str(s).encode("ascii", "replace").decode("ascii") + "\n")


def use_label(scheme, value, indexes=None):
    """The label the vocabulary says to USE for `value`; SystemExit when there is nothing to fold."""
    idx = (indexes or vocab.load_indexes())[scheme]
    pref, row, via_alt = idx.resolve(value)
    if pref is None:
        raise SystemExit("refuse: %r is not a %s label at all" % (value, scheme))
    if via_alt:
        return pref
    if (row.get("status") or "").strip() == "deprecated" and (row.get("replaced_by") or "").strip():
        return row["replaced_by"].strip()
    raise SystemExit("refuse: %r is a current %s label; nothing to fold" % (value, scheme))


def plan(rows, column, value, use, tag):
    """(new_rows, changed_ids) for one file's rows (header first). Pure."""
    hdr = rows[0]
    for c in (column, "notes"):
        if c not in hdr:
            raise SystemExit("refuse: no %s column" % c)
    ci, ni = hdr.index(column), hdr.index("notes")
    new, changed = [list(hdr)], []
    for r in rows[1:]:
        r = list(r)
        if r[ci].strip() == value:
            r[ci] = use
            r[ni] = (r[ni] + " " + tag) if r[ni] else tag
            changed.append(r[0])
        new.append(r)
    return new, changed


def gates(old, new, column, value, use):
    """Error strings (empty == green)."""
    if old[0] != new[0] or [r[0] for r in old] != [r[0] for r in new]:
        return ["header, row count or id order changed"]
    hdr = old[0]
    ci, ni = hdr.index(column), hdr.index("notes")
    errs = []
    for a, b in zip(old[1:], new[1:]):
        if a == b:
            continue
        for i, col in enumerate(hdr):
            if a[i] != b[i] and i not in (ci, ni):
                errs.append("%s: column %s changed" % (a[0], col))
        if a[ci].strip() != value or b[ci] != use:
            errs.append("%s: %s went %r -> %r, not %r -> %r" % (a[0], column, a[ci], b[ci], value, use))
        if not b[ni].startswith(a[ni]):
            errs.append("%s: notes not kept as a prefix" % a[0])
    return errs


def _sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scheme", required=True, choices=sorted(FILES))
    ap.add_argument("--value", required=True, help="the stored label to fold (alt or deprecated)")
    ap.add_argument("--job", required=True)
    ap.add_argument("--date", default=_date.today().isoformat())
    ap.add_argument("--data-dir", default=str(paths.DATA), help=argparse.SUPPRESS)
    ap.add_argument("--work-dir", default=str(paths.WORK), help=argparse.SUPPRESS)
    ap.add_argument("--apply", action="store_true", help="write canon (the maintainer's explicit go only)")
    a = ap.parse_args(argv)
    data, outdir = pathlib.Path(a.data_dir), pathlib.Path(a.work_dir) / "vocab_fold" / a.job
    names, _key = FILES[a.scheme]
    use = use_label(a.scheme, a.value)
    tag = "[VOCAB_FOLD %s: %s %s -> %s; src=inputs/vocab/%s.csv; job=%s]" % (
        a.date, a.scheme, a.value, use, a.scheme, a.job)
    cur, new, changed = {}, {}, {}
    for n in names:
        cur[n] = sa.read_rows(data / n)
        new[n], changed[n] = plan(cur[n], a.scheme, a.value, use, tag)
        errs = gates(cur[n], new[n], a.scheme, a.value, use)
        if errs:
            for e in errs[:40]:
                out("GATE FAIL %s %s" % (n, e))
            raise SystemExit("refuse: %d gate failures in %s; nothing written" % (len(errs), n))
    total = sum(len(v) for v in changed.values())
    manifest_p = outdir / "MANIFEST.json"
    if not a.apply:
        if not total:
            out("NOTHING TO FOLD: no %s cell holds %r" % (a.scheme, a.value))
            return 0
        res = sa.stage_and_gate(data, {n: new[n] for n in names}, outdir / "staged_gate")
        if not res.green:
            raise SystemExit("refuse: staged result gate-RED: %s" % "; ".join(res.failures))
        files = {}
        for n in names:
            sa.write_rows(outdir / "staged" / n, new[n])
            files[n] = {"base_sha256": _sha(data / n), "staged_sha256": _sha(outdir / "staged" / n),
                        "changed": changed[n]}
        manifest_p.write_text(json.dumps({"job_id": a.job, "scheme": a.scheme, "value": a.value,
                                          "use": use, "tag": tag, "files": files, "gate": "GREEN"},
                                         indent=1, sort_keys=True) + "\n", encoding="utf-8")
        for n in names:
            for rid in changed[n]:
                out("%-20s %-8s %s -> %s" % (n, rid, a.value, use))
        out("STAGED (no canon write): %d cell(s) to fold; manifest %s" % (total, manifest_p))
        return 0
    if not manifest_p.exists():
        raise SystemExit("refuse: no manifest; stage first (run without --apply)")
    m = json.loads(manifest_p.read_text(encoding="utf-8"))
    if (m["scheme"], m["value"], m["use"], m["tag"]) != (a.scheme, a.value, use, tag):
        raise SystemExit("refuse: this run is not the staged run (scheme, value, USE label or tag differ)")
    if not total:
        raise SystemExit("refuse: nothing to fold")
    for n in names:
        if _sha(data / n) != m["files"][n]["base_sha256"]:
            raise SystemExit("refuse: %s moved since staging; re-stage" % n)
        tmp = outdir / "rederived" / n
        sa.write_rows(tmp, new[n])
        if _sha(tmp) != m["files"][n]["staged_sha256"] or _sha(outdir / "staged" / n) != m["files"][n]["staged_sha256"]:
            raise SystemExit("refuse: re-derived or staged bytes of %s differ from the manifest; re-stage" % n)
    bak = ".bak.vocab_fold_" + a.job.lower()
    for n in names:
        sa.write_bak(data / n, bak)
    for n in names:
        sa.write_rows(data / n, new[n])
    g = gate.run_checks(gate.load(str(data)))
    if not g.green:
        for n in names:
            sa.revert(data / n, bak)
        raise SystemExit("refuse: live gate RED after write; reverted: %s" % "; ".join(g.failures))
    receipt = {"job_id": a.job, "ts": datetime.now().isoformat(timespec="seconds"), "applied": True,
               "gate": "GREEN", "bak_suffix": bak, "tier_a_changes": [],
               "files": {n: {"rows_before": len(cur[n]), "rows_after": len(new[n]), "delta": 0,
                             "changed": changed[n], "sha256_after": _sha(data / n)} for n in names}}
    (outdir / "receipt.json").write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n",
                                         encoding="utf-8")
    out("APPLIED: %d cell(s) folded %s -> %s; receipt %s" % (total, a.value, use, outdir / "receipt.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
