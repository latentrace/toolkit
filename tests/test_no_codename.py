"""The private codename never appears in this tree. The word is assembled from two halves here so this
test is the one file that may not be made to trip itself; it is matched letter-bounded in any case, so a
package or module whose name merely starts with the same letters passes."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORD = "watch" + "tower"
PATTERN = re.compile(r"(?<![A-Za-z])" + WORD + r"s?(?![A-Za-z])", re.IGNORECASE)


def text_files(root):
    for p in sorted(root.rglob("*")):
        if ".git" in p.parts or not p.is_file():
            continue
        data = p.read_bytes()
        if b"\x00" in data[:8000]:
            continue
        yield p.relative_to(root).as_posix(), data.decode("utf-8", errors="replace")


def test_the_codename_appears_nowhere():
    hits = []
    for rel, text in text_files(ROOT):
        for n, line in enumerate(text.split("\n"), 1):
            if PATTERN.search(line):
                hits.append("%s:%d" % (rel, n))
    assert hits == [], "the private codename appears at: " + ", ".join(hits)
