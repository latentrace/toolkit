"""CLI: run the dossier projector against LIVE canon and STAGE the draft to work/.

    py -3.13 -m wt.dossier --anchor <id> --out work/dossier

Read-only over canon (CanonSource.live via wt.paths); writes ONLY under --out.
Three hard stops, mirroring the job stop-line:
  * empty claim sheet   -> exit 3 (a join bug, not a result; verify-any-zero)
  * fidelity gate red   -> exit 4 (report; never loosen the gate)
  * prose lint red      -> exit 5 (em/en dash or dead/plain link in rendered prose)
All stdout is ASCII-only (Windows cp1252 terminal lane).
"""
from __future__ import annotations

import argparse
import csv
import datetime
import io
from pathlib import Path

from wt import paths
from wt.checkers import prose
from wt.dossier import classify
from wt.dossier.loader import CanonSource, _read
from wt.dossier.projector import DEFAULT_COMPILED, project
from wt.ftm_export import disclosure


def _write(path: Path, text: str):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _doc_type_map_csv() -> tuple[str, int, int]:
    """Classify every doc_type present in live documents_v2 (primary vs not)."""
    docs = _read(paths.DOCUMENTS)
    seen = sorted({d.get("doc_type", "") for d in docs})
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["doc_type", "is_primary"])
    nprim = 0
    for dt in seen:
        prim = classify.is_primary_doc(dt)
        nprim += int(prim)
        w.writerow([dt, str(prim)])
    return buf.getvalue(), len(seen), nprim


def _record_ids(sg) -> set:
    """Every node, deal, document and edge the build drew on, overlays included."""
    ids = set(sg.nodes) | set(sg.spine_nodes) | set(sg.lit_nodes) | set(sg.deals) | set(sg.all_documents())
    for edges in (sg.core_edges, sg.leaf_edges, sg.spine_edges, sg.lit_party_edges, sg.lit_personal_edges,
                  sg.lit_rep_edges, sg.lit_hpa_edges):
        ids |= {e["edge_id"] for e in edges if e.get("edge_id")}
    return ids


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wt.dossier")
    ap.add_argument("--anchor", default=paths.default_anchor())
    ap.add_argument("--out", default="work/dossier")
    # Dynamic compile date: the live build stamps today's date (deterministic golden
    # tests pass --compiled explicitly). --compiled overrides; default = today.
    ap.add_argument("--compiled", default=datetime.date.today().isoformat())
    args = ap.parse_args(argv)
    if not args.anchor:
        ap.error("this graph has no default subject: name one with --anchor <id>")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    from wt.dossier import claims  # local import keeps module import side-effect-free
    proj = project(args.anchor, CanonSource.live(args.anchor), compiled=args.compiled)

    runlog = [f"dossier projector LIVE run  anchor={args.anchor}  compiled={args.compiled}",
              f"  core edges        : {len(proj.subgraph.core_edges)}",
              f"  leaf edges        : {len(proj.subgraph.leaf_edges)}",
              f"  neighbors         : {len(proj.subgraph.nodes) - 1} nodes + "
              f"{len(proj.subgraph.deals)} deals",
              f"  claim rows        : {len(proj.claim_rows)}",
              f"  research queue    : {len(proj.research_queue)} inferred/unsourced"]

    # STOP: empty claim sheet == join bug (verify-any-zero), not a result.
    if not proj.claim_rows:
        print("STOP: empty claim sheet for anchor "
              f"{args.anchor} -- join bug, not a result. Nothing staged.")
        _write(out / "runlog.txt", "\n".join(runlog) + "\nSTOP: empty claim sheet\n")
        return 3

    # The build's own record first, so nothing leaves without its line.
    disclosure.record("wt.dossier", {"anchor": args.anchor, "out": str(out), "compiled": args.compiled},
                      _record_ids(proj.subgraph))

    # Stage the draft + audit trail (always, so a red gate is inspectable).
    _write(out / "content.md", proj.content_md)
    _write(out / "claim_sheet.csv", claims.claim_sheet_csv(proj.claim_rows))
    _write(out / "research_queue.csv", claims.research_queue_csv(proj.research_queue))
    _write(out / "fidelity.txt", proj.fidelity.text())
    prose_results = prose.lint(proj.content_md)
    _write(out / "prose_lint.txt", prose.report(proj.content_md))
    dt_csv, n_dt, n_prim = _doc_type_map_csv()
    _write(out / "doc_type_classification.csv", dt_csv)
    runlog.append(f"  doc_types classified: {n_dt} ({n_prim} primary, {n_dt - n_prim} secondary)")

    # Coverage matrix moved internal: the dossier shows the short
    # Coverage-and-gaps summary; the full per-source matrix is staged here
    # as the internal QA artifact the summary line points to.
    cov_rows = proj.subgraph.coverage_rows
    if cov_rows:
        cbuf = io.StringIO(newline="")
        cw = csv.DictWriter(cbuf, fieldnames=list(cov_rows[0].keys()), lineterminator="\n")
        cw.writeheader()
        cw.writerows(cov_rows)
        _write(out / "coverage_matrix.csv", cbuf.getvalue())
        runlog.append(f"  coverage matrix    : {len(cov_rows)} sources (internal QA artifact)")
    runlog.append(f"  fidelity gate     : {'PASS' if proj.fidelity.ok else 'FAIL'}")
    runlog.append(f"  prose lints       : {'PASS' if all(r.ok for r in prose_results) else 'FAIL'}")
    _write(out / "runlog.txt", "\n".join(runlog) + "\n")

    print("\n".join(runlog))

    # STOP: fidelity red on the live draft -- report, never loosen the gate.
    if not proj.fidelity.ok:
        failed = [c.name for c in proj.fidelity.checks if not c.ok]
        print("STOP: fidelity gate RED on live draft. Failed checks: "
              + ", ".join(failed) + ". See fidelity.txt. Gate NOT loosened.")
        return 4

    # STOP: prose lint red (em/en dash or dead/plain link in rendered prose).
    if not all(r.ok for r in prose_results):
        failed = [r.name for r in prose_results if not r.ok]
        print("STOP: prose lint RED on rendered draft. Failed lints: "
              + ", ".join(failed) + ". See prose_lint.txt.")
        return 5

    print("staged to " + str(out).replace("\\", "/"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
