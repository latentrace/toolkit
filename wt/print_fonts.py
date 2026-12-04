"""Where the print faces live, in the one lookup order the renderer, the render QA and the render
tests share.

The print set is Chakra Petch, shipped in the repository, and three system faces: DejaVu Serif
regular and bold (Debian fonts-dejavu-core) and Liberation Serif italic (Debian fonts-liberation).
CI and the remote lane install the system faces under /usr/share/fonts; a Windows machine holds them in
its font folder. Each is looked for at the Linux path first, then in the Windows font folder, the
order tools/lt_doc_pdf.py has used since 2026-09-15. The render tests and tools/deliverable_qa.py
named the Linux path alone, which on Windows resolves under the drive's root and never exists, so
50 render tests skipped on a local machine as "print fonts absent" with the faces on disk, and the QA
glyph check read the missing body font as no gaps.

Path lookups only. Nothing here imports reportlab, so a test's skip condition can call it at
collection. A face found nowhere is None from find() and FileNotFoundError from require(), never a
substitute.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAKRA_DIR = ROOT / "tools" / "dossier_build" / "fonts"
CHAKRA = ("ChakraPetch-Regular.ttf", "ChakraPetch-Bold.ttf")

SERIF = "DejaVuSerif.ttf"
SERIF_BOLD = "DejaVuSerif-Bold.ttf"
SERIF_ITALIC = "LiberationSerif-Italic.ttf"
SYSTEM_FACES = (SERIF, SERIF_BOLD, SERIF_ITALIC)

# the folder each system face installs to on Debian and Ubuntu, then the Windows font folder
LINUX_DIRS = {SERIF: Path("/usr/share/fonts/truetype/dejavu"),
              SERIF_BOLD: Path("/usr/share/fonts/truetype/dejavu"),
              SERIF_ITALIC: Path("/usr/share/fonts/truetype/liberation")}
WINDOWS_DIR = Path(os.environ.get("WINDIR") or "/Windows") / "Fonts"


def candidates(name):
    """Where a system face is looked for, in order."""
    return (LINUX_DIRS[name] / name, WINDOWS_DIR / name)


def find(name):
    """The first candidate path of a system face that exists, or None."""
    for path in candidates(name):
        if path.exists():
            return path
    return None


def require(name):
    """The face's path; FileNotFoundError naming every place looked when it is nowhere."""
    path = find(name)
    if path is None:
        raise FileNotFoundError("font not found on this box: %s" % ", ".join(str(p) for p in candidates(name)))
    return path


def missing():
    """Every face of the print set this box lacks, by file name: the renderer cannot build without
    any of them."""
    return ([n for n in CHAKRA if not (CHAKRA_DIR / n).exists()]
            + [n for n in SYSTEM_FACES if find(n) is None])
