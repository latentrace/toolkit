# Source: Census Bureau geocoder: operator guide

> Code: `wt/sources/censusgeo/`. Catalogue row: `NET-52`. Tests: `tests/test_censusgeo.py` over a synthetic
> fixture under `tests/fixtures/censusgeo/`. Built 2026-10-29 after WhatsMyLA's address-in-context idea (Matt Stiles, github.com/stiles,
> read as data).

## What it is

The Census Bureau's public geocoder reads a one-line address onto its address ranges and returns the
matched address, its coordinates and the geographies it falls in: state, county or parish, incorporated
place, county subdivision, congressional district, state legislative districts and census tract. For a
desk the useful part is the county or parish: it says whose recorder, clerk, assessor and parcel layer hold
records about the property (ASSET-09, ASSET-12), and the place and districts say which city and which
officials answer for it.

## Access

Keyless HTTPS GET at `geocoding.geo.census.gov/geocoder/geographies/onelineaddress` with `address`,
`benchmark=Public_AR_Current`, `vintage=Current_Current` and `format=json`. The client reaches no other
host.

    python3 -m wt.sources.censusgeo.run_censusgeo --probe                     # the known answer
    python3 -m wt.sources.censusgeo.run_censusgeo --address "705 Main St, Town, ST 00000"
    python3 -m wt.sources.censusgeo.run_censusgeo --addresses addresses.csv   # columns label,address
    python3 -m wt.sources.censusgeo.run_censusgeo --resolve-demo              # the synthetic fixture

On Windows: `py -3.13`. `--fetch-only` and `--from-raw <dir>` keep and replay the raw answers.

**Known-answer probe:** 1600 Pennsylvania Avenue NW, Washington, DC 20500 must match once and land in county
11001 (District of Columbia, whose state and county codes are fixed). A miss is exit 2.

## Schema (what we take)

| Geocoder | `jurisdictions.csv` |
|---|---|
| `matchedAddress` | `matched_address` |
| `coordinates.y`, `coordinates.x` | `lat`, `lon` |
| States (`STUSAB` or `NAME`, `GEOID`) | `state`, `state_geoid` |
| Counties (`NAME`, `GEOID`) | `county`, `county_geoid` (the five-digit FIPS code) |
| Incorporated Places | `place`, `place_geoid` |
| County Subdivisions | `county_subdivision` |
| "<n>th Congressional Districts" | `congressional_district`, `congressional_layer` (the layer's own name, so the Congress is on record) |
| "<year> State Legislative Districts - Upper / Lower" | `state_upper`, `state_lower` |
| Census Tracts | `tract_geoid` |
| derived | `status` (`match`, `tie`, `no_match`) and `rank` |

The layer names are PRIOR KNOWLEDGE from the fitnr/censusgeocode documentation (read through Context7 on
2026-10-29) and are matched by their stable words, so a new Congress or a new legislative vintage does not
break the parse. The first live `--probe` confirms them.

## Coverage

United States addresses the geocoder's address ranges cover. Rural routes, new construction, PO boxes and
misspelled streets often do not match.

## Join keys

| Peer | Our key | Their key | Class |
|---|---|---|---|
| ASSET-12 parcel layers | `county_geoid` and the county name | the layer the registry pins for that county | routing, not identity |
| ASSET-09 recorder and clerk indexes | the county or parish | the office that holds deeds and liens | routing |
| canon `Organization` or `Person` addresses | the address text | `input` | fuzzy; a shared address is a lead, never an identity |

## Quality caveats

- A match places text on the geocoder's address ranges. It is not proof that anyone lives, works or owns
  property there, and its coordinates are interpolated along a street segment.
- A `no_match` is the geocoder not reading the text, never "no such address". Try the county's own address
  search before writing that an address does not exist.
- A `tie` lists every candidate with its rank and is never chosen between; the county may differ between
  candidates.
- The fixture is synthetic. NET-52 moved to `tested-client` on 2026-10-29, when the probe hit on live bytes.

## Legal / licensing

A U.S. government service; its output is public domain.
