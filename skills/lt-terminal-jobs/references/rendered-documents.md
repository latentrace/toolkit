# Rendered documents: recreating a designed artifact, QA before a ship, and acceptance by render

Read this before rebuilding a designed artifact, before shipping any rendered document, and before an
edit to a renderer or to render QA.

- **Recreating a designed artifact starts with its producer.** Read the original's PDF producer
  metadata and fill-color profile before choosing a toolchain, and match it: headless Chromium
  for HTML brand pieces, reportlab for print memos. Acceptance is rasterize-and-compare against the original, side
  by side and iterated, never a source review alone.
- **Rendered-document QA**, on the rendered artifact before every ship:
  1. **No orphaned section headers.** Bind heading, rule and first following flowable
     (KeepTogether), the table branch included; verify page by page on the render.
  2. **Every hyperlink anchors exactly the intended text.** A link regex with `[^\]]+?`
     swallows an adjacent chip's bracket (`[Primary, the [commission's minutes](url)]` rendered
     "the [commission's" as the link). Exclude nested brackets (`[^\[\]]+?`) and verify by extracting
     each annotation's anchor text.
  3. **Counts and text checks via pypdf on the output:** page and link counts, forbidden
     strings (removed phrasing, em and en dashes, curly quotes, checked in Python), required
     strings present.
  4. **Inline markup.** Source-strength chips color-only, because bold reads as shouting at that density;
     endnote markers as true superscripts; bold kept for the one deliberate emphasis passage.
  5. **No widow words.** Enforce it in the builder: join the final two words of each paragraph
     and cell with a non-breaking space, and verify with a per-block
     last-line scan (pymupdf) on the render. Adjacent single-word cells merged into one block
     are scanner artifacts, not widows.

  A defect this list would catch that the investigator finds in a screenshot is a gate escape; add it here.
- **Visual acceptance criteria travel as images.** A render-judged deliverable gates on
  re-exported renders, never on source alone; a session that cannot render names the exact check the investigator performs.
  The render tests skip without the print fonts, so a green suite says nothing about a
  renderer or render-QA edit there: trial-build a real document to `work/`, run
  `tools/deliverable_qa.py` on it, look at the changed pages, then read the PR's CI.
