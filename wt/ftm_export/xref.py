"""nomenklatura xref over the FtM export -- the matching-layer demonstration (BB-5.8).

XREF-IMAGE-ONLY. nomenklatura (PyPI <=2.2.3) pins followthemoney<3.0.0, so this
runs ONLY in the dedicated xref image (Dockerfile.xref, ftm 2.9.x era), NEVER on
the host or in the primary ftm-4.9.2 env (FINDINGS F11). The host test suite never
imports this module; importing it without nomenklatura raises ImportError by design.

What it does: loads the (version-stable) entities the projector emitted, indexes
them with nomenklatura, runs a self-xref, and writes the candidate match pairs +
a summary. Candidates are SUGGESTIONS FOR REVIEW, never merges -- name/score
similarity is not identity (the latentrace ER standard holds on the way out too:
e.g. Position nodes that share a generic role label like "overseer" are distinct
posts at different orgs, not duplicates).

    python -m wt.ftm_export.xref --in work/ftm_export/entities.ftm.json --out work/ftm_export
"""
from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

# Hard import -- this module is only ever run inside the xref image.
from followthemoney import model
from nomenklatura import CompositeEntity, MemoryLoader
from nomenklatura.dataset import Dataset
from nomenklatura.resolver import Resolver
from nomenklatura.xref import xref as nk_xref


def _ascii(s: str) -> str:
    return (s or "").encode("ascii", "replace").decode("ascii")


def load_entities(path: Path, ds: Dataset):
    """FtM entity JSON -> (entities, name_by_id, schema_by_id). The 4.9.2-projected
    JSON is version-stable; ftm 2.9.7 reads it (props it does not know are dropped
    with a warning, which is itself a recorded cross-version observation)."""
    ents, names, schemas = [], {}, {}
    skipped: dict = {}                          # schema -> count (4.x-only in 2.9.x)
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            d = json.loads(line)
            sch = d.get("schema", "")
            if model.get(sch) is None:          # schema absent from the 2.9.x model
                skipped[sch] = skipped.get(sch, 0) + 1
                continue
            # from_dict(model, data) is the working 2.2.3 path; from_data()'s
            # dataset-merge choked on these dicts ("No schema for entity").
            e = CompositeEntity.from_dict(model, d)
            try:
                e.datasets.add(ds.name)        # associate for the self-xref
            except Exception:
                pass
            ents.append(e)
            props = d.get("properties", {})
            names[d["id"]] = (props.get("name") or [d["id"]])[0]
            schemas[d["id"]] = sch
    return ents, names, schemas, skipped


def run(in_path: Path, out_dir: Path, limit: int, fuzzy: bool, threshold: float):
    ds = Dataset(name="subject_ftm", title="FtM export of one subject")
    ents, names, schemas, skipped = load_entities(in_path, ds)

    loader = MemoryLoader(ds, ents)
    resolver = Resolver()
    nk_xref(loader, resolver, limit=limit, fuzzy=fuzzy, auto_threshold=threshold)

    cands = sorted(resolver.get_candidates(limit=100000),
                   key=lambda c: -(c[2] or 0.0))

    # candidate pairs -> CSV
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["score", "id_a", "schema_a", "name_a", "id_b", "schema_b", "name_b"])
    for a, b, score in cands:
        w.writerow([f"{score:.4f}" if score is not None else "",
                    a, schemas.get(a, ""), names.get(a, a),
                    b, schemas.get(b, ""), names.get(b, b)])
    (out_dir / "xref_candidates.csv").write_text(buf.getvalue(), encoding="utf-8")

    # summary report
    n_hi = sum(1 for _, _, s in cands if (s or 0) >= 0.7)
    lines = [
        "NOMENKLATURA XREF -- matching layer over the FtM export (BB-5.8)",
        "=" * 66,
        f"  env              : nomenklatura 2.2.3 / followthemoney (ftm 2.9.x era)",
        f"  input            : {in_path.name}  ({len(ents)} entities loaded)",
        f"  skipped (4.x-only schema, absent in 2.9.x): {sum(skipped.values())} "
        f"{dict(sorted(skipped.items()))}",
        f"  params           : limit={limit} fuzzy={fuzzy} auto_threshold={threshold}",
        f"  candidate pairs  : {len(cands)} (>=0.70 score: {n_hi})",
        "",
        "  Candidates are SUGGESTIONS FOR REVIEW, never merges. Score/name",
        "  similarity is not identity -- the latentrace ER standard (shared",
        "  external ID or a primary filing) governs any actual merge. Generic",
        "  shared labels (e.g. Position 'overseer' at different orgs) are the",
        "  expected false-positive class.",
        "",
        "  TOP CANDIDATES:",
    ]
    for a, b, score in cands[:25]:
        sc = f"{score:.3f}" if score is not None else "  -  "
        lines.append(f"   {sc}  {a} [{_ascii(names.get(a, a))[:30]}]  <->  "
                     f"{b} [{_ascii(names.get(b, b))[:30]}]")
    if not cands:
        lines.append("   (none -- the index found no candidate pairs above the floor)")
    report = "\n".join(lines) + "\n"
    (out_dir / "xref_report.txt").write_text(report, encoding="utf-8")
    print("\n".join(_ascii(x) for x in lines))
    print(f"\nstaged: {out_dir}/xref_candidates.csv + xref_report.txt")
    return len(cands)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wt.ftm_export.xref")
    ap.add_argument("--in", dest="inp", default="work/ftm_export/entities.ftm.json")
    ap.add_argument("--out", default="work/ftm_export")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--fuzzy", action="store_true", default=True)
    ap.add_argument("--threshold", type=float, default=0.990)
    args, _ = ap.parse_known_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    run(Path(args.inp), out, args.limit, args.fuzzy, args.threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
