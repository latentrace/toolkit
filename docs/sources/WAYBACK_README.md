# Wayback Machine — operator guide (skeleton, drafted 2026-06-11)

**Role:** documents-table enrichment only. Fills `archive_url` on
`documents_v2.csv` rows. No nodes, no edges, no deals. The canonical scripted job per the
script-vs-chat threshold.

## Endpoints

- **Availability API:** `https://archive.org/wayback/available?url=<url>&timestamp=<YYYYMMDD>`
  — GET, no auth, returns nearest snapshot if any
  (`archived_snapshots.closest.{url,timestamp,status,available}`). Empty
  `archived_snapshots` object = no snapshot (a valid outcome, not an error).
- **CDX API:** `https://web.archive.org/cdx/search/cdx?url=<url>&limit=-1&fl=timestamp,statuscode,original&filter=statuscode:200&output=json`
  — GET, no auth, the newest capture with status 200 as a JSON array (a header row,
  then `[timestamp, statuscode, original]`), or `[]` for no capture. `limit=-1` counts
  from the end of the index: `limit=1` is the oldest capture (checked live 2026-10-26). The citation lookup (`wt/sources/wayback/lookup.py`) asks this
  endpoint first and the availability API only when CDX errors, since the availability
  API walled an address for hours on 2026-10-25/26 while CDX answered (hazards below).
  Its own rate behaviour is unmeasured: the lookup keeps the 4 s pace either way.
- **Save Page Now (SPC2):** `https://web.archive.org/save/<url>` — creates a
  new snapshot for misses. Heavier rate limits; authenticated S3-key mode
  recommended for volume. **Separate run, separate review** — saving changes
  external state and can take ~30s/page.

## Rate / etiquette

Availability API: undocumented limit; stay ≤1 req/sec, back off on 429/5xx.
Save endpoint: per-host caps apply (single-digit concurrent, ~hundreds/day
unauthenticated); never run unattended without the cap pinned first.

## Hazards (run-derived; append after each run)

- A snapshot can exist but be a soft-404 / consent-wall capture — `status`
  field 200 is necessary, not sufficient. Spot-check a sample before apply.
- Some canonical urls are PDFs or court-doc deep links; availability hit
  rates differ sharply by host. Expect a long no-snapshot tail; that tail is
  the save-endpoint's queue, not a failure.
- **VPN egress:** archive.org can reset a VPN exit range, which is not an outage (control sites work over
  the same tunnel). Any archive.org job needs the VPN off or split-tunneled, or it silently produces
  all-error rows.
- **Save Page Now can answer 500, not 429, on a resumed queue.** A 500 from the save endpoint is recorded as the row's status and the row stays a miss; it is not a rate limit and is not retried in a loop.
- **A throttle is not an answer, and a lookup is not a capture.** `wt/sources/wayback/lookup.py` defers a throttled row and asks it again on the next run. It paces at 4 s by default: about 15 a minute is the rate past which the archive has been seen to block a client for five minutes (an outside observation, not a published limit). It never calls Save Page Now, which runs only at publication.
- **The availability API can wall an address for four to six hours with an instant 429 and no Retry-After, while page reads and the CDX API stay open.** Probe first (one GET: a 200 says run, a 429 says wait hours). A cap of about 30 requests a run (`--max 30`) is supported, not established. Reading hazards: an archived PDF's plain URL serves the toolbar wrapper as text/html, and the `id_` form (`/web/<timestamp>id_/<url>`) serves the bytes. A ledger URL that is itself a web.archive.org URL comes back `none`, and so does an API endpoint, since the archive holds no copy of a JSON query. A `found` home page is a copy of the front door, not of the record the ledger names.

## A Wayback zero is not "no snapshot exists"

`wt/sources/wayback/` reads the Internet Archive's CDX and availability APIs and nothing else, so a
zero from it means *the Internet Archive has no capture* -- not that the page was never
archived. Coverage genuinely differs: another newsroom's report used `archive.ph` for paywalled
pieces the IA did not hold.

**This is a note, not an ingest.** These mirrors are fragile and `[Secondary]` at
best: archive.today has no stable API, no
licence we have read, and a hostile bot posture. The operator action is only this: when a
Wayback lookup returns nothing for a page that plainly should exist, record the zero as
*IA-scoped* rather than absolute, and say so in the finding. Do not add a driver, and do
not cite a `.ph` capture as a primary record.

## Pipeline shape

`wt/sources/wayback/` (when built): availability sweep → staged diff
(`work/wayback_diff.csv`) → review → apply (addendum, fill-empty only) →
save-endpoint pass over misses as its own gated run.

---

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| Document URL | `sourceUrl` on `documents_v2.csv` (the row's own key) | Availability API lookup URL | deterministic — the URL is the join key |
| Snapshot | `archive_url` (fill-empty only; overwrite guard aborts if populated) + a `[WAYBACK …]` addendum note | snapshot URL + `YYYYMMDD` timestamp + status | deterministic; an empty `archived_snapshots` is a valid no-snapshot outcome |
| Entity joins | none — documents-table enrichment only; no nodes, edges, or deals | — | — |
