# Source: LittleSis (power-mapping API) — operator guide

> Code: `wt/sources/littlesis/`. Tests:
> `tests/test_littlesis.py` (offline, frozen synthetic fixtures).

## What it is

LittleSis (littlesis.org, Public Accountability Initiative) is a community-edited
database of relationships among people and organizations with power: board seats,
executive positions, donations, transactions, lobbying, ownership, family and social
ties. It is cheap broad-recall power mapping and it does not go deep.
Its value to the graph is discovery and corroboration: which counterparts sit one hop
from a canon node, and which relationships between two canon nodes we have not yet
recorded. It is community-sourced, so nothing from it is sole evidence for a canon
claim: every staged row is `tier=lead`, and a counterpart enters canon only through the
entity-resolution gate and a signed kickoff.

## Access

REST JSON, no key. Base `https://littlesis.org/api` (endpoint shapes below are
prior-knowledge claims, verified at each kickoff's probe; the parser STOPs on a shape it
does not recognize):

- `GET /entities/search?q=<name>&page=<n>` — entity search (data / attributes / meta).
- `GET /entities/<id>` — entity detail.
- `GET /entities/<id>/relationships?page=<n>[&category_id=<c>]` — relationships, paged,
  with counterpart entities under `included`.

Pacing: one request per second (client default `min_interval=1.0`), bounded timeouts,
retry on 429/5xx, User-Agent reads Latent Trace (naming law). Driver:

    python3 -m wt.sources.littlesis.run_littlesis --probe            # egress + known-answer probe
    python3 -m wt.sources.littlesis.run_littlesis --fetch-only       # raw payload cache
    python3 -m wt.sources.littlesis.run_littlesis --from-raw <dir>   # replay + stage (no egress)
    python3 -m wt.sources.littlesis.run_littlesis --resolve-demo     # fixture cache -> PARTIAL stage
    python3 -m wt.sources.littlesis.run_littlesis                    # fetch + stage (needs egress)

On Windows: `py -3.13` in place of `python3`. **Some networks refuse littlesis.org.** Run `--fetch-only`
where the host is reachable, keep the raw cache with the run's receipts, then `--from-raw` anywhere.
The raw cache carries a sha256 manifest; replay verifies it (the checksum gate).

## Schema (what we take)

| LittleSis field | Lands in |
|---|---|
| entity `id` | `external_ids` token `littlesis:entity:<id>` (node stamp, addendum-only) |
| entity `name`, `primary_ext` (Org/Person) | seed matching only; counterparts are ranked, never minted by code |
| entity `blurb`, relationship descriptions | staged notes, delimited via `wrap_external` (untrusted data) |
| relationship `category_id` | `relationship_canonical` via `CATEGORY_TO_CANON` (existing terms only, table below) |
| relationship `description1` | `role` (sanitized, 60 chars) |
| `amount` + `currency` | `amountUsd` when USD; `amount_provenance` is declared-by-LittleSis, lead-tier |
| `start_date` / `end_date` | `startDate` / `endDate` |
| relationship `links.self` | the `URL=` in the provenance tag |

Category map (entity1 -> entity2 kept as source -> target): Position -> HOLDS_POSITION;
Membership -> MEMBER_OF; Family / Social / Professional / Generic -> RELATED_TO;
Donation -> DONATED_TO; Transaction -> TRANSACTED_WITH; Lobbying -> LOBBIED_FOR;
Ownership -> OWNS; Hierarchy -> SUBSIDIARY_OF; Education -> dropped (counted). New
`lead_type` token `LITTLESIS_LEAD` is surfaced in the first kickoff for sign-off.

## Coverage

US-centric elites and institutions; strongest on corporate boards, federal officials,
political donors and large nonprofits; thin on small private companies and on
individuals below public-company-officer level. Update cadence is community editing
(no fixed release). We hydrate per-run neighborhoods (a seed roster's one-hop
relationships), never bulk.

## Join keys

| Peer | Our key | Their key | Class |
|---|---|---|---|
| canon `nodes_v2.csv` | `external_ids` `littlesis:entity:<id>` (after a stamped run) | entity `id` | deterministic ID (only after a reviewed LINK) |
| canon nodes (first contact) | `name` + `alias` core token set, schema-agreeing | entity `name`, `aliases`, `primary_ext` | fuzzy — `pick_match` LINK only on a single exact core match; HOLD/REVIEW otherwise; counterparts route through `wt.graph.near_miss` and the ER procedure, never auto-merge |
| FEC / OpenSecrets | none direct | LittleSis carries FEC-derived donations with cycle/amount | model-adjudicated; corroborate against `wt/sources/fec` before any tier change |
| SEC EDGAR | none direct (LittleSis has no CIK field in the API shape we take) | — | — |

LittleSis exposes no LEI/CIK/EIN in the fields this driver takes, so first contact is
always a name match, and the deterministic key is the LittleSis id we stamp AFTER a human
reviews the LINK. A name-only LINK is a lead-tier corroboration key, not merge evidence.

## Quality caveats

- Community-edited: stale positions (no end_date), duplicated entities, and unsourced
  amounts happen. Treat every relationship as a lead to corroborate.
- Namesakes: search returns Person namesakes for Org seeds and vice-versa; the matcher
  blocks cross-schema hits, but same-schema namesakes (two "Ambiguous Holdings") are HOLD.
- Parent/subsidiary trap: LittleSis often holds the parent only (e.g. "Alphabet" and
  "Google" as separate entities with separate boards). A seed's LINK to the parent must
  not be read as the subsidiary; the seed roster names the exact canon entity.
- Direction conventions for Hierarchy / Ownership / Lobbying are prior-knowledge and
  verified live at the kickoff (section 5 hazard).
- Relationship pages are capped at `--max-pages` (default 10); a truncated seed is named
  in `RUN_DIGEST.md` and is a gap, not a result.

## Legal / licensing

LittleSis data is published under a Creative Commons Attribution-ShareAlike license
(verify the current license text on the site at the kickoff); attribution rides on every
staged row's `URL=` tag. Public API, no ToS-restricted bulk use at our per-neighborhood
volume; we do not mirror the database.
