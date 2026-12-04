"""Export the speaker notes embedded in index.html to docs/notes.md.

The in-page notes (each slide's <aside class="notes">) are the single source;
this script keeps docs/notes.md identical to them. Run from anywhere:
    python3 tools/export_notes.py
"""
from __future__ import annotations
import html as htmllib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "index.html"
OUT = ROOT / "docs" / "notes.md"

def main() -> None:
    text = SRC.read_text(encoding="utf-8")
    slides = re.findall(r'<section class="slide[^"]*" id="slide-(\d+)"[^>]*?data-chapter="([^"]*)".*?<aside class="notes">(.*?)</aside>', text, flags=re.S)
    lines = ["# Speaker notes", "",
             "Exported from the notes embedded in `index.html` (press N in the deck). One entry per slide, 30 to 60 seconds each, conversational.", ""]
    for num, chapter, body in slides:
        lines.append(f"## {int(num):02d} · {htmllib.unescape(chapter)}")
        lines.append("")
        for para in re.findall(r'<p(?: class="([^"]*)")?>(.*?)</p>', body, flags=re.S):
            cls, inner = para
            inner = re.sub(r"<[^>]+>", "", inner)
            inner = htmllib.unescape(re.sub(r"\s+", " ", inner)).strip()
            if cls and "flag" in cls:
                lines.append(f"> **Consent-gated.** {inner}")
            else:
                lines.append(inner)
            lines.append("")
    OUT.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} with {len(slides)} slides")

if __name__ == "__main__":
    main()
