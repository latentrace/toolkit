"""CLI: project a subject anchor canon subgraph -> FtM and STAGE to work/.

    py -3.13 -m wt.ftm_export --anchor P90001 --out work/ftm_export

Read-only over canon (CanonSource.live via wt.paths); writes ONLY under --out.
One-way projection -- NEVER writes data/. Mirrors the dossier CLI's stop-line
discipline (ASCII-only stdout for the Windows cp1252 lane):

  * empty entity set        -> exit 3 (a join bug, not a result; verify-any-zero)
  * model-validation FAIL   -> exit 4 (an emitted Schema:property is invalid)
  * fidelity-#8 leak        -> exit 4 (a name-only org got an id-match prop)
  * no graph loader         -> exit 5 (the tree holds wt.dossier back; nothing is written)

Schema-map gaps / parity divergences are recorded FINDINGS, never auto-fixes.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

from wt import paths
from wt.ftm_export import disclosure, live_gate, project, validate


def _write(path: Path, text: str):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _write_jsonl(path: Path, rows: list):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def _csv(rows: list, cols: list) -> str:
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def _a(s: str) -> str:
    return (s or "").encode("ascii", "replace").decode("ascii")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wt.ftm_export")
    ap.add_argument("--anchor", default=paths.default_anchor())
    ap.add_argument("--out", default="work/ftm_export")
    args, _unknown = ap.parse_known_args(argv)
    if not args.anchor:
        ap.error("this graph has no default subject: name one with --anchor <id>")

    # project.py guards its loader import, so CanonSource is None on a tree without wt.dossier.
    if project.CanonSource is None:
        print("wt.ftm_export: wt.dossier.loader is not in this tree and the projection reads the "
              "graph through it; nothing written")
        return 5

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runlog = [f"FtM export  anchor={args.anchor}  (one-way projection; data/ untouched)"]

    # 1) LIVE GATE -- installed-model validation of the signed map's terms.
    gate = live_gate.run_gate()
    _write(out / "live_gate.txt", gate.text())
    runlog.append("  live gate         : "
                  + ("PASS" if gate.ok else ("BLOCKED" if not gate.available else "FINDINGS"))
                  + f" ({gate.model_source})")

    # 2) PROJECT (read-only over canon). deal_type rides Event:category ONLY when the
    # installed model confirms the property (decision #7); else it degrades into the
    # description note (record drift, never emit an invalid Schema:property).
    event_category_ok = True
    if gate.available:
        event_category_ok = any(
            term == "prop:Event:category" and ok for term, ok in gate.checks)
    runlog.append("  Event:category    : "
                  + ("present (deal_type->category)" if event_category_ok
                     else "ABSENT (deal_type->description; drift recorded)"))
    export = project.build_export(args.anchor, project.CanonSource.live(), event_category_ok)
    runlog.append(f"  canon core/leaf   : {export.stats['core_edges']}/{export.stats['leaf_edges']}")
    runlog.append(f"  canon deals->Event: {export.stats.get('canon_deals', 0)} "
                  f"(edges folded into Event:involved: {export.stats.get('edges_folded', 0)})")
    runlog.append(f"  FtM entities      : {export.stats['ftm_entities']}")
    runlog.append(f"  FtM schema mix    : {export.stats['ftm_schema_mix']}")
    runlog.append(f"  projector findings: {export.stats['findings']}")

    # STOP: empty entity set == join bug, not a result.
    if not export.entities:
        msg = f"STOP: empty FtM entity set for {args.anchor} -- join bug, not a result."
        runlog.append(msg)
        _write(out / "runlog.txt", "\n".join(runlog) + "\n")
        print("\n".join(_a(x) for x in runlog))
        return 3

    # the export's own record first, so nothing leaves without its line.
    disclosure.record("wt.ftm_export", {"anchor": args.anchor, "out": str(out)},
                      [e["id"] for e in export.entities])

    # stage the entities + audit (always, so a red validation is inspectable).
    _write_jsonl(out / "entities.ftm.json", export.entities)
    _write(out / "entities.pretty.json",
           json.dumps(export.entities, ensure_ascii=False, indent=2, sort_keys=True))
    _write(out / "audit_edges.csv", _csv(export.audit,
           ["edge_id", "verb", "ftm_schema", "ftm_id", "src", "tgt", "polarity",
            "tier", "leaf", "source_ids", "flags"]))
    _write(out / "node_types.csv", _csv(
        [{"canon_id": k, "ftm_schema": v} for k, v in sorted(export.node_types.items())],
        ["canon_id", "ftm_schema"]))
    _write(out / "findings.txt", "\n".join(export.findings) + "\n")

    # 3) MODEL VALIDATION (installed model, or spec fallback recorded as blocked).
    mv = validate.validate_entities(export.entities)
    _write(out / "model_validation.txt", mv.text())
    runlog.append("  model validation  : "
                  + ("PASS" if mv.ok else ("BLOCKED" if not mv.available else "FAIL"))
                  + f" ({mv.n_props_checked} props)")
    if mv.available:
        runlog.append(f"  range check       : {len(mv.range_offenders)} of "
                      f"{mv.n_refs_checked} references out of range (report-only)")

    # 4) PARITY (canon <-> FtM <-> Neo4j; Neo4j injected from a sidecar json).
    neo = {}
    neo_path = out / "neo4j_counts.json"
    if neo_path.exists():
        try:
            neo = json.loads(neo_path.read_text(encoding="utf-8"))
        except Exception:
            neo = {}
    parity = validate.build_parity(export.subgraph, export, neo)
    _write(out / "parity_report.txt", parity.text_report)
    runlog.append(f"  parity orgs       : {parity.rows['id_keyable']} id-keyable / "
                  f"{parity.rows['name_only']} name-only of {parity.rows['orgs']}")
    runlog.append(f"  fidelity #8       : {'PASS' if parity.rows['fidelity8_pass'] else 'FAIL'}")

    _write(out / "runlog.txt", "\n".join(runlog) + "\n")
    print("\n".join(_a(x) for x in runlog))

    # STOP conditions (report; never loosen).
    if mv.available and not mv.ok:
        print("STOP: model validation FAIL -- emitted Schema:property not in the "
              "installed model. See model_validation.txt. Not loosened.")
        return 4
    if not parity.rows["fidelity8_pass"]:
        print("STOP: fidelity #8 FAIL -- a name-only org carries an id-match prop. "
              "See parity_report.txt.")
        return 4

    print("staged to " + str(out).replace("\\", "/"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
