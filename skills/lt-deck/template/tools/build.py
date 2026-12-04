"""Build the two deliverables from a deck folder.

    python3 tools/build.py <deck_dir> <out_dir> <standalone_name.html>

Writes <out_dir>/artifact/ (the page with its document skeleton stripped, plus
styles.css, deck.js and assets/, ready to publish as a Claude artifact) and
<out_dir>/<standalone_name.html> (one file: styles, script and every image in
assets/ inlined as data URIs). Give every rebuild a new standalone name: a
browser caches a favicon against the file path, so a reused name keeps showing
the old icon.
"""
from __future__ import annotations
import base64
import mimetypes
import re
import shutil
import sys
from pathlib import Path


def main(deck: Path, out: Path, name: str) -> None:
    html = (deck / "index.html").read_text(encoding="utf-8")
    css = (deck / "styles.css").read_text(encoding="utf-8")
    js = (deck / "deck.js").read_text(encoding="utf-8")
    title = re.search(r"<title>.*?</title>", html, re.S).group(0)
    fonts = re.search(r'<link rel="stylesheet" href="https://fonts\.googleapis\.com[^>]*>', html).group(0)
    body = re.search(r"<body>(.*)</body>", html, re.S).group(1)
    art = out / "artifact"
    (art / "assets").mkdir(parents=True, exist_ok=True)
    (art / "index.html").write_text(f'{title}\n{fonts}\n<link rel="stylesheet" href="styles.css">\n{body.strip()}\n', encoding="utf-8")
    (art / "styles.css").write_text(css, encoding="utf-8")
    (art / "deck.js").write_text(js, encoding="utf-8")
    for f in (deck / "assets").glob("*"):
        if f.is_file() and not f.name.startswith("."):
            shutil.copyfile(f, art / "assets" / f.name)
    sa = html.replace('<link rel="stylesheet" href="styles.css">', "<style>\n" + css + "\n</style>")
    sa = sa.replace('<script src="deck.js"></script>', "<script>\n" + js.replace("</script>", "<\\/script>") + "\n</script>")

    def inline(m: re.Match) -> str:
        path = m.group(1)
        mt = mimetypes.guess_type(path)[0] or "application/octet-stream"
        return f'"data:{mt};base64,{base64.b64encode((deck / path).read_bytes()).decode()}"'

    sa = re.sub(r'"(assets/[^"]+\.(?:jpg|jpeg|png|webp|svg))"', inline, sa)
    if 'src="assets/' in sa:
        sys.exit("an asset reference was left un-inlined")
    (out / name).write_text(sa, encoding="utf-8")
    print(f"artifact page: {art / 'index.html'}")
    print(f"standalone:    {out / name} ({(out / name).stat().st_size:,} bytes)")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])
