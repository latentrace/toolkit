# tools/dossier_build — vendored dossier .docx build

Vendored copy of the `public-education-dossier` skill's build pipeline, brought
into the repo so the dossier build is **reproducible
from canon** and not dependent on an un-versioned app-side skill.

## What's here
- `scripts/build_docx.js`  — markdown `content.md` -> styled `.docx` (Chakra Petch).
- `scripts/embed_fonts.py` — embed the TTFs as ECMA-376 obfuscated font parts.
- `scripts/build_all.sh`   — render -> embed -> validate -> (optional) PDF.
- `fonts/`                 — `ChakraPetch-Regular.ttf`, `ChakraPetch-Bold.ttf`, `OFL.txt`.
- `content.template.md`    — the content contract (frontmatter + section syntax).

`build_all.sh` resolves `fonts/` and `scripts/` relative to itself, so it already
points at this repo copy — no app-side skill is consulted.

## Local patch (the reason for vendoring)
`build_docx.js` `inlineRuns()` is patched so a markdown `[anchor](url)` renders as
a **true Word hyperlink**: the anchor text only (accent-colored, underlined) with
the URL embedded as the link target. The upstream skill instead printed the URL
inline as muted text (`anchor (https://…)`), which clutters a record-of-reference
document and is not clickable. The patch keeps the minimal-anchor (RDP) style the
projector emits. See the comment above `inlineRuns` in `scripts/build_docx.js`.

## Usage
```
# from a regenerated draft (the projector writes content.md):
bash tools/dossier_build/scripts/build_all.sh work/<run>/content.md work/<run>/dossier.docx
```
Requires Node (`docx` is installed on first run into this dir's `node_modules/`)
and Python 3 for `embed_fonts.py`. PDF export is best-effort (needs LibreOffice).

## Provenance
Copied from the installed `public-education-dossier` skill
(`scripts/{build_docx.js,embed_fonts.py,build_all.sh}`, `fonts/*`,
`content.template.md`). Only `build_docx.js` carries the local hyperlink patch;
the other files are byte-for-byte upstream.
