# OGE filings (278e / 278-T / Ethics Agreements) — source README (skeleton, 2026-06-12)

**Status: skeleton.** No live parser exists in this repository yet. A new OGE pass starts from a new
parser under a kickoff. One known failure to test against: an earlier parser stapled a fund's leaf
holdings onto the wrong numbered or lettered sibling by matching on a parent name.

## What this source is

US Office of Government Ethics public filings: nominee/annual 278e financial
disclosures, 278-T transaction reports, ethics agreements (EA) + amendments,
certifications, CDIVs. Primary documents for holdings, divestitures, recusal
terms.

## Access paths

- **Live:** extapps2.oge.gov (Presidential PAS index) — dynamic `.nsf` URLs;
  Wayback rarely holds them.

## Known hazards (gathered from retro/lead notes; copy into any kickoff)

- **Filer-scoped naming:** OGE-generic asset names mint per-filer, never shared.
- **Suffix-exactness is evidence.** EA appendices list LP/GP/LLC siblings as
  distinct lines (Sidecar GP / L.P. / LLC all three listed) — never normalize
  away legal-form suffixes; they're the parent/sub-trap signal.
- **Jurisdiction junk class:** Yes/No values in a jurisdiction column trace to
  OGE-filing parsing (a column shift).
- **PDF mechanics:** digital PDFs with line-wrapped entity names and footnote
  markers; extract with layout-aware tooling, repair wraps explicitly, record
  every repair.
- **A derived roster can false-miss.** OCR splits entity names: roman numerals (`XLV`→`"XL V"`),
  compounds (`OneWater`→`"One Water"`) and dotted legal forms (`L.L.C.`→tokens `{l,c}`, not `llc`), so a
  token-set match against the raw OCR false-misses them. **Rules:** (1) a miss against a *derived oracle*
  is a hypothesis, not absence: re-confirm against the **primary** before recording a miss; (2) match
  against a normalized name column, never the raw OCR.
- Anything minting Documents/edges from OGE filings is a gated pass
  (graph-mutation skill); roster/oracle extractions that write only `inputs/`
  still take a mini-kickoff because they feed canonical decisions.

---

## Join keys

Our key /
their key / match class, deterministic IDs first. Everything below deterministic
routes through **lt-entity-resolution** — nothing auto-merges on name.

| Peer / surface | Ours | Theirs | Match class |
|---|---|---|---|
| Filings | Document ids | 278e / 278-T / ethics agreements + amendments / certifications / CDIVs; live `.nsf` dynamic URLs — no numeric record-ID scheme | no deterministic surface; documents pinned by id |
| Filer-scoped assets | per-filer minted asset nodes + `UNDERLYING_ASSET_OF` leaf edges (`extraction_method=oge_parser`) | asset lines in the filing | filer-scoped mint — an OGE-generic asset name is NEVER shared across filers |
| Roster match | the derived roster's `normalized_name` column — never raw OCR `entity_name_exact` | — | oracle-derived; any miss re-confirms against the primary PDF (verify-any-zero); suffix-exactness (LP/GP/LLC) is DISTINCT evidence |
