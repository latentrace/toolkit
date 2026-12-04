#!/usr/bin/env bash
#
# build_all.sh — one command from filled template to a font-embedded dossier.
#
#   ./build_all.sh content.md dossier.docx
#
# Steps: ensure docx-js is available -> render the styled docx -> embed Chakra
# Petch -> validate -> export a matching PDF. Each step is its own script so you
# can run them by hand when debugging; this just wires them together. The PDF is
# written next to the docx (same basename) and relies on the embedded font, so it
# renders faithfully without installing anything.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"

IN="${1:-content.md}"
OUT="${2:-dossier.docx}"
FONTS="$ROOT/fonts"

if [[ ! -f "$IN" ]]; then
  echo "no content file: $IN" >&2
  echo "fill in content.template.md, save it as content.md, then re-run." >&2
  exit 1
fi

# docx-js: prefer a global install; fall back to a local one in the skill root.
export NODE_PATH="$(npm root -g 2>/dev/null || true)"
if ! node -e "require('docx')" >/dev/null 2>&1; then
  if [[ ! -d "$ROOT/node_modules/docx" ]]; then
    echo "installing docx (one-time)..."
    (cd "$ROOT" && npm install --ignore-scripts --no-save --no-audit --no-fund docx@9.14.0 >/dev/null 2>&1)
  fi
  export NODE_PATH="$ROOT/node_modules"
fi

echo "[1/4] rendering $OUT from $IN"
mkdir -p "$(dirname "$OUT")"
node "$HERE/build_docx.js" --in "$IN" --out "$OUT"

echo "[2/4] embedding fonts"
python3 "$HERE/embed_fonts.py" --in "$OUT" --out "$OUT" --fonts "$FONTS"

echo "[3/4] validating zip + parts"
python3 - "$OUT" <<'PY'
import sys, zipfile
p = sys.argv[1]
z = zipfile.ZipFile(p)
bad = z.testzip()
assert bad is None, f"corrupt member: {bad}"
need = ["word/document.xml", "word/fontTable.xml",
        "word/fonts/font_regular.odttf", "word/fonts/font_bold.odttf"]
have = set(z.namelist())
missing = [n for n in need if n not in have]
assert not missing, f"missing parts: {missing}"
assert b"embedTrueTypeFonts" in z.read("word/settings.xml")
assert b"embedRegular" in z.read("word/fontTable.xml")
print("  ok:", p, "->", len(z.namelist()), "parts")
PY

echo "[4/4] exporting PDF"
PDF="${OUT%.docx}.pdf"
OUTDIR="$(cd "$(dirname "$OUT")" && pwd)"
SOFFICE="$(command -v soffice || command -v libreoffice || true)"
if [[ -z "$SOFFICE" ]]; then
  echo "  skipped: LibreOffice (soffice) not found — the .docx is complete; install"
  echo "  LibreOffice to get the PDF, or print-to-PDF from Word." >&2
else
  # temp profile dir avoids the multi-instance lock in sandboxed/headless runs
  PROFILE="$(mktemp -d)"
  "$SOFFICE" --headless --convert-to pdf --outdir "$OUTDIR" \
    "-env:UserInstallation=file://$PROFILE" "$OUT" >/dev/null 2>&1 || true
  rm -rf "$PROFILE"
  if [[ -f "$PDF" ]]; then echo "  ok: $PDF"; else echo "  warning: PDF export did not produce $PDF" >&2; fi
fi

echo "done: $OUT${SOFFICE:+ + $PDF}"
