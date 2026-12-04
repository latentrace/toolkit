# CKAN open-data portals: operator guide

Catalogue row NET-28 (the access pattern), with the portal rows it serves: XBRD-57 (Ukraine's company register on
data.gov.ua), XBRD-08 (Zefix on opendata.swiss). Code: `wt/sources/ckan/`. Tests:
`tests/test_ckan.py` on the frozen cache in `tests/fixtures/ckan/`.

## What it answers

Whether a jurisdiction publishes a record class as open data, and where the bulk file sits. CKAN holds metadata
and links, not the records. A dataset row is what a portal published on the date read; it is not a finding about
anyone and is not matched to canon. Not every national portal runs CKAN (data.gov left in 2026: NET-09).

## Run it

```
python3 -m wt.sources.ckan.run_ckan --list-portals
python3 -m wt.sources.ckan.run_ckan --portal data.gov.ua --probe
python3 -m wt.sources.ckan.run_ckan --portal data.gov.ua --search "register" [--fq 'organization:minjust']
python3 -m wt.sources.ckan.run_ckan --portal data.gov.ua --show <dataset id or name>
python3 -m wt.sources.ckan.run_ckan --portal data.gov.ua --show <id> --fetch-only     # keep the raw bytes
python3 -m wt.sources.ckan.run_ckan --portal data.gov.ua --show <id> --from-raw <dir> # replay, no egress
python3 -m wt.sources.ckan.run_ckan --resolve-demo                                   # frozen synthetic cache
```

On Windows use `py -3.13 -m wt.sources.ckan.run_ckan ...`.

Output goes to `work/ckan/<portal>/<date>/search_<slug>/` or `show_<slug>/`: `datasets.csv`, `resources.csv`,
`listing_<date>.csv` (sha256 of both), `snapshot_diff.csv` against the newest earlier snapshot of the same search or
dataset, `RUN_DIGEST.md`, `search_log.csv` for a search, `package.json` for a show, and `raw/` with `--fetch-only`.
A `--show` on a dataset the portal stops serving writes `gone.csv` and exits 2: `REMOVED` if an earlier snapshot is
held, `NOT-FOUND` if not.

Exit codes: 0 done; 2 a shape departure, a probe MISS, a COUNT-STOP (fewer datasets staged than the portal's own
count, or cut short by `--max-pages`), or a dataset no longer served; 3 EGRESS-STOP (a proxy denial, or a request
or redirect off the pinned hosts).

## What the safety rests on

| Property | Where it is held |
|---|---|
| No URL argument; the portal is a key in `PORTALS` | `ckan_client.PORTALS`; argparse `choices`; a new portal is a reviewed code change |
| HTTPS only, and only the portal's own hosts, including redirect hops | `pinned_fetch`, `_PinRedirects`; breach is `PinBreach`, exit 3 |
| Three read-only GET actions | `ckan_client.ACTIONS`; `url()` refuses any other |
| Response body capped at 32 MB | `pinned_fetch` |
| Portal text is flagged, held faithfully, and kept off the console | `ckan_parse.scan_flags` (injection scan, `raw=True`) marks each row; `package.json` and the raw cache hold the bytes as sent; the digest, the probe line and the stop lines carry counts, allowlisted format names (`FORMATS`, else `other`) and conforming ids (`safe_id`, else a placeholder) only; CKAN's own error message goes to `gone.csv`, and a redirect target that left the pin (a `Location` header, so portal text) goes to `breach.csv`, never the console |
| A spreadsheet will not run a staged cell | `neutralise_cell`: a string starting `=`, `+`, `-`, `@`, tab or CR gets a leading apostrophe in every CSV (plain numbers are left alone). Applied before the write and the diff, so a day-two diff compares like with like |
| `host_pinned=Y` means one thing to every parser | `ckan_parse.pinned_host`: https, a pinned host, no userinfo, no backslash, whitespace or control character, default port. The same check gates every request and redirect hop, so the host we test is the host that is fetched |
| No resource file is fetched | `resources.csv` records each URL, its host and `host_pinned` (Y/N); a download is a later job |
| A zero is a zero for that string | the search log records `match_rule=token` (CKAN's Solr text search) |

## Adding a portal

Add an entry to `PORTALS` with its API base, site, every host a request or redirect may reach, the catalogue row it
serves, and a known-answer probe (a dataset whose existence is certain, with a needle in its title). Open a PR; the
`test_portal_registry_*` test checks the entry's shape and that its row exists in the catalogue.

## Limits

- Fixtures are hand-built to CKAN's documented shape.
- In the CSVs a neutralised cell carries a leading apostrophe. The exact portal value is in `package.json` (a `--show`)
  or the raw cache (`--fetch-only`); a plain `--search` without `--fetch-only` keeps only the CSV form.
- CKAN `package_search` is Solr text search: it matches tokens, and a name written another way will miss. A search
  returning zero does not show the record is absent from the portal.
- A `dataset-absent` row in a search diff means out of that result set, which ranking and the page cap can cause.
  Only `--show` can say a dataset is gone.
- DataStore SQL, the organization and group actions, and resource download are not in this version.
