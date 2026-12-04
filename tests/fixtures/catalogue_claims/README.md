# catalogue_claims fixtures

Frozen snapshots for `tests/test_data_catalogue.py`. Each file
holds the `id` and `source` columns of `docs/sources/data_catalogue.csv` as it stood at one commit,
values verbatim, for the groups LEGAL, NET and XBRD (every group the five branches touched). The
catalogue is not canon, and the tests never read the live file for these cases.

All five branches were cut from `origin/main` at `4a213a7` (#289), the merge-base of each.

| File | Commit | What it freezes |
|---|---|---|
| `main_4a213a7.csv` | `4a213a782a1d` | the base: no row of the five branches is in it |
| `pr291_c8ef526.csv` | `c8ef526` | PR 291, `claude/vt-global-catalogue`: adds LEGAL-47 (Violation Tracker Global) |
| `pr293_7a4d6bb.csv` | `7a4d6bb` | PR 293, `claude/violation-tracker-eval`, as first pushed: LEGAL-47 to LEGAL-49. Commit `56c5654` then moved its Violation Tracker row to LEGAL-51 |
| `pr294_5375925.csv` | `5375925` | PR 294, `claude/bellingcat-people-tools`, as first pushed: NET-28 to NET-36 and LEGAL-47. Commits `85a6e3b` and `d5534b4` then renumbered it |
| `pr295_a3f82cd.csv` | `a3f82cd` | PR 295, `claude/ckan-mcp-recon`: NET-28, NET-29, XBRD-57 |
| `pr296_b0ac0ca.csv` | `b0ac0ca` | PR 296, `claude/media-meta`: NET-28, NET-29 |

The collisions the snapshots hold are the ones observed on 2026-10-21: LEGAL-47 (291, 293, 294) and
NET-28 and NET-29 (294, 295, 296; 295 and 296 as a pair). Branches are deleted at merge, so the
commits may not outlive their branches; these files are the record.

To regenerate one: read `docs/sources/data_catalogue.csv` at the commit with `git show`, keep the rows
whose `group` is LEGAL, NET or XBRD, and write the `id` and `source` columns with the `csv` module.
