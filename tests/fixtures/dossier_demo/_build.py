"""Build the frozen dossier fixture from the demo graph. A fixture builder, not a test: the leading underscore
keeps pytest from collecting it. It copies demo/data/ under the names CanonSource.from_dir reads, keeps the
hand-written coverage_matrix.csv beside them, and regenerates the two goldens from the code as it stands, so read
the diff of golden_claim_sheet.csv and golden_content.md before committing one.

    PYTHONPATH=. python tests/fixtures/dossier_demo/_build.py
"""
from __future__ import annotations

import shutil
from pathlib import Path

from wt.dossier import claims
from wt.dossier.loader import CanonSource
from wt.dossier.projector import project

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
DEMO = ROOT / "demo" / "data"
NAMES = {"nodes_v2.csv": "nodes.csv", "edges_v2.csv": "edges_core.csv", "edges_v2_leaf.csv": "edges_leaf.csv",
         "documents_v2.csv": "documents.csv", "deals_v2.csv": "deals.csv"}
ANCHOR = "P90001"
COMPILED = "2026-06-15"


def main():
    for source, name in NAMES.items():
        shutil.copyfile(DEMO / source, OUT / name)
    proj = project(ANCHOR, CanonSource.from_dir(OUT), compiled=COMPILED)
    (OUT / "golden_claim_sheet.csv").write_bytes(claims.claim_sheet_csv(proj.claim_rows).encode("utf-8"))
    (OUT / "golden_content.md").write_bytes(proj.content_md.encode("utf-8"))
    print("%d claim rows, fidelity %s" % (len(proj.claim_rows), proj.fidelity.ok))


if __name__ == "__main__":
    main()
