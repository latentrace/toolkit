"""OpenCorporates enrichment driver — SCAFFOLD skeleton.

Run from repo root: `py -3.13 -m wt.sources.opencorporates.run_pilot --dry-run`
(on the maintainer's box; `python3.13 -m ...` in the Linux container).

This is the wiring outline only. The live path is GATED: OCClient.fetch raises
NotWiredError until the hydration kickoff is signed (route: API-direct) and the
ToS-vs-publication check is cleared. The driver writes diffs to work/ ONLY; it
never touches data/*.csv — canonical writes go through apply.py behind the full
graph-mutation gate (.bak, expected-delta assertions, CHANGELOG), run by the maintainer.

Outline of the eventual run (kept here so the kickoff can pin each step):
  1. Load the enrichment cohort (orgs lacking a registry number, with their
     known jurisdiction prior from GLEIF/EDGAR) -> the cohort extract CSV is
     the dataset of record, reviewed before the run.
  2. Per org: client.search_companies(name, jurisdiction=prior) -> map records
     to resolver.Candidate -> resolver.adjudicate(name, cands,
     target_jurisdiction=prior).
  3. Resolve scheme = kickoff_scheme_map[jurisdiction] for matched rows
     (the jurisdiction->scheme map is a kickoff decision; no guessed stamp).
  4. Write the diff CSV to work/ for the maintainer review. STOP. No apply until reviewed.
"""
import argparse

from wt.paths import WORK
from wt.sources.opencorporates.oc_client import OCClient
from wt.sources.opencorporates import resolver  # noqa: F401  (used once wired)

DIFF_OUT = WORK / "oc_pilot_diff.csv"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="offline wiring check; no network, no canonical write")
    args = ap.parse_args(argv)

    client = OCClient()  # construction is fine; fetch is guarded until wired
    if args.dry_run:
        print("[oc] scaffold dry-run: resolver importable, client constructed.")
        print(f"[oc] live fetch is gated (NotWiredError) until the kickoff is "
              f"signed; diffs will write to {DIFF_OUT}.")
        return 0

    # Live path intentionally not enabled in the scaffold.
    raise SystemExit(
        "OpenCorporates connector is a scaffold. Wire oc_client and sign the "
        "hydration kickoff (route: API-direct) before a live run. "
        "See docs/sources/OpenCorporates_README.md."
    )


if __name__ == "__main__":
    raise SystemExit(main())
