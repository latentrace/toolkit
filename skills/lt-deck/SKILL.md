---
disable-model-invocation: true
name: lt-deck
description: "The house format for presentation decks. Use whenever building or revising a deck, slides, a presentation or a talk for a newsroom, editor, funder or partner meeting, including a conversation deck that walks through an investigation's methods. Carries the editorial rules (lead with what the work established, the final reveal is the finding, one local caveat), the visual system, the slide components, the motion rules, and a working template with its runtime, checker and build script. Triggered by: 'deck', 'slides', 'presentation', 'talk', 'pitch deck', 'walkthrough for', 'present this to'."
---

# Latent Trace decks: the house format

`template/` beside this file is a working deck's chrome, stylesheet, runtime, checker and build script, with one worked example of each slide type in place of the story. Start every new deck by copying `template/` to `docs/outreach/<deck_name>/`.

A deck is plain HTML, CSS and JavaScript. No framework, no build step, no network dependency beyond three Google Fonts with local fallbacks. It publishes two ways: a single standalone file with every asset inlined, and, where the client is Claude, a Claude artifact.

## Editorial rules

- **Lead with the advancement.** Start from what the audience now knows or can pursue because of the work. A sophisticated audience does not need the story retold. Get from the title to a record in one slide.
- **Write colleague to colleague.** Concrete verbs: records, lists, shows, registered, appointed, published. State established facts directly. No "appears", "might" or "suggests" where the record establishes the point.
- **The final reveal is the finding or the reporting payoff.** Never end a build on "not established" or "unresolved".
- **Uncertainty is specific, local and stated once.** The one remaining question sits beside the finding it bears on, in one short note. Do not repeat a caveat across slides. Do not weaken an established component because another is open. Frame open items as routes, for example "the port log offers an additional, optional route for corroborating the date of the visit", not as deficits.
- **A takeaway opens on the record.** "The chair cast the deciding vote and signed the agreement", not "The chair is the person to test, not a proven conflict". No chain of negatives; a reading is ruled out, never "killed"; one record informs the next, never "feeds" it.
- **Keep entities and dates precise.** Separate companies stay separate, each relationship labelled as its record labels it. Distinguish event date, publication date and capture date.
- **Make sources inspectable.** Every excerpt carries its custodian, document, date and ledger ID, and the ID links to the source ledger in the appendix. Retrieval mechanics and extended provenance go in the speaker notes or the appendix.
- **A held file gets a compact label**, "Held · SHA-256 0a1b2c3d…". Never a sentence explaining that a hash does not vouch for content.
- **Show who did what honestly.** Model, code and person each get their real contribution. A person's identity call is described as a person reviewing the analysis, comparing the records and concurring.
- **Cut without flattening.** Remove repetition, generic framing and defensive commentary before any evidence.
- **Never:** billing, pricing, spend or sales language (the work is nonprofit); quotes from private correspondence, or presenter lines disavowing endorsement; claims that a partner confirmed or endorsed anything; the internal repository's name or its abbreviations anywhere in the deck folder or its builds.

## Structure

1. **Title.** The mark, the organization's name, a four-to-six-word subtitle, presenter and audience. Nothing else.
2. **Main slides, about nine to eleven.** One idea each: a headline of three to eight words stated as the finding, one dominant visual, at most one short takeaway. Main-slide explanatory copy stays within about 35 to 60 words; a record excerpt, diagram or card does not count against it.
3. **Closing: "Where this could go from here."** Plain statements, no question marks. The audience's need comes first, then that the methods carry over to other investigations, then what is on offer, including where each approach works and where it doesn't.
4. **Appendix.** A divider whose labels fit on one line, then the inventories: sources and connectors (ordered by the stage at which each is reached: find, fetch, render, then records, files, graph, utilities), workflow and controls, search scope and negative results, validation and known limitations, metrics with definitions, and the source ledger. Every appendix page opens with a one-line **so-what** saying what it lets the reader do. Dedicated limitations live here, not in the main sequence.
5. **Speaker notes on every slide**, 30 to 60 seconds, conversational, one paragraph per reveal state, each after the first beginning "Click." The notes carry what the slide leaves out.

## Visual system

| Token | Dark (default) | Paper |
|---|---|---|
| Background | `#101418` | `#f7f7f5` |
| Text | `#e6e8eb` | `#16181c` |
| Accent | `#5b9bd5` | `#1f5f99` |

The theme follows the viewer's device setting. Fonts: Chakra Petch for display and headlines, Source Serif 4 for body, IBM Plex Mono for labels, eyebrows, citations and the bottom bar. Sizes on the 1280×720 stage: headline 48 px, takeaway 23 to 26 px, citations 14.5 px, appendix blocks 14.5 to 16 px.

**The mark** is the organization's own, one inline SVG symbol, `#deckmark` (viewBox `0 0 100 100`), used in the top bar, on the title slide and as the favicon. The template ships a plain placeholder. It sits directly on the slide background, never in a box. The favicon alone is on a black square so it reads in a browser tab.

**Chrome.** Top bar: the mark, "[Organization] / [deck name]", and Index, Show all, Overview, Notes, Full screen. Bottom bar: chapter name, the navigation, a key hint. The navigation sits in a fixed centre grid column; the bar has a fixed height; the count has a fixed width wide enough for the longest label ("A10 / 22") and never wraps; the step dots have a fixed width. So the counter never moves and the slide never shifts between pages.

## Slide components (all in `template/styles.css`)

| Component | Use it for |
|---|---|
| `.docs` / `.doc` | Two source excerpts side by side, consequential fields highlighted together |
| `.searchbox` with `.swap` | One fixed search field whose query and result change in place, the changed character highlighted |
| `.record`, `.entity`, `.keys` | A registry record, an entity card with its key field marked, identifier keys by entity type |
| `.diagram` SVG | Entity relationships with labelled edges that draw in; one edge per relationship the record establishes |
| `.langs` / `.lang` | One column per language: the finding, the original passage, a translation, the source label |
| `.map` SVG with `.tl3` | Graticule-only map with separate tracks per person; lines only for documented movement; dated cards beneath |
| `.film` with `.strip` | One large frame, a timecode strip, clickable thumbnails that change the frame without advancing |
| `.roles2` | A record that stays visible while contribution boxes reveal beside it |
| `.entry` | One ledger row: header, passage, what it supports, discrepancy, next record |
| `.qs.plain` | The closing statements |
| `.sowhat`, `.ap2`, `table.ap` | Appendix pages |

## Motion

Show it running before building it: serve the slide or the prototype and have the investigator look at it before porting a motion or layout spec, and again after the first increment. A written spec and a hash-pinned prototype are not their agreement; one port ran faithfully through nine green gates, and the investigator cut most of it on first sight. An initial state plus at most two clicks per slide; three only where each click adds one parallel item, as with one language per click. Fades, highlights and lines that draw in, 180 to 250 ms. Objects stay anchored: builds never reflow text. No autoplay, typewriter text, loops, particles or number count-ups. Back navigation restores the previous state exactly. `prefers-reduced-motion` removes the motion. Reading mode (R), overview (O) and print show every state; a swapping search field shows both states there.

## Images

Use held captures, frames cut from held files, and published photographs when they explain something. Caption each with the outlet or custodian, the publication date, the credit as published, and the capture date or "capture date not stated". Frames are cut at the stated timecode, scaled, never enhanced, at their own aspect ratio. Where a capture is not held, use a transcription labelled as one. Never synthesise source imagery or leave an unexplained placeholder.

## Checks before delivery

```
NODE_PATH="$(npm root -g)" node docs/outreach/<deck>/tools/check_deck.js docs/outreach/<deck> /tmp/shots
NOFONTS=1 NODE_PATH="$(npm root -g)" node docs/outreach/<deck>/tools/check_deck.js docs/outreach/<deck> /tmp/shots-nofonts
python3 docs/outreach/<deck>/tools/export_notes.py
```

Both checker passes must be green. The second walks the deck on the local fallback fonts, which are wider than the web fonts: a table that fits only with the web fonts overflows for any viewer whose fonts are blocked. The checker covers five viewports, overflow and clipping, text sitting under an image, justified text, reveals forward and back, click, hash, index, notes, reading mode, overview, print, single-word last lines, and the bottom bar: the counter holds one position, never wraps, and the bar keeps one height on every slide and step. Also look at every main slide in both themes, and grep the folder for the internal repository name.

## Delivery

```
python3 docs/outreach/<deck>/tools/build.py docs/outreach/<deck> <scratch_dir> <Organization>_<Deck>_<YYYY-MM-DD>.html
```

This writes the artifact page (skeleton stripped, with `styles.css`, `deck.js` and `assets/` as supporting files) and the standalone file with everything inlined. Publish the artifact and republish to the same URL for revisions. **Give each standalone build a new dated filename**: browsers cache a favicon against the file path, so a reused name keeps showing the old icon. Keep the deck folder's `docs/` current: `storyboard.md` (per slide: headline, reveal states, evidence and source), `factcheck.md` (one row per claim with source and slide, flags first, asset provenance), `notes.md` (exported).

## Lessons from an earlier deck

- Fallback-font overflow is invisible with the web fonts loaded; hence `NOFONTS=1`.
- A flex-centred counter drifts as the chapter name changes; hence the grid.
- A counter sized for "08 / 22" wraps at "A10 / 22", the bar grows and the whole slide jumps up. Size the count for the longest label, forbid wrapping, fix the bar height; the checker now fails on any of the three.
- Two parallel items revealed on one click read as one; give each its own click.
- A relationship diagram must attach each company to the record that establishes it. One deck first attached a shareholder to the wrong company.
- Check the reported fact before changing code: a "changed background" was the device switching to dark mode.
- From another newsroom's deck: a line set over a screenshot lost its last word, and justified text opened rivers at slide measure. The checker now fails both.

## What this misses

- It cannot judge whether a finding is true or a relationship established; that rests on the briefing, its annex and the fact check, not on the format.
- The checker proves layout and behaviour, not reading: it will pass a slide whose takeaway buries the finding or whose caveat is repeated elsewhere.
- It checks one browser engine (Chromium). Safari and Firefox rendering, and projector colour, need a look by eye.
- It cannot tell whether an image's caption matches what the outlet actually published; the credit and dates are checked against the held page by hand.
- The template's components cover an earlier deck's needs; a new kind of evidence may need a new component, built to the same motion and inspectability rules.
