"""Single source of path truth. Anchored to this file: cwd never matters.

Three cases, decided once at import, each with a test (tests/test_paths_contract.py in the public tree):

  checkout   A checkout holding data/. ROOT is the checkout, DATA is ROOT/data, WORK is ROOT/work. A tree with no
             graph at all is this case too, so the error a reader meets names data/.
  demo       A fresh clone with no data/ and a demo graph. DATA is ROOT/demo/data, so everything runs with nothing
             configured. An investigator who adds data/ takes over from the demo at once.
  installed  The package sits in an environment's package directory, so ROOT is that directory and nothing writes
             there. WORK and ARCHIVE sit under LT_HOME (an environment variable, default a .latentrace folder in the
             user's home). DATA is LT_HOME/data once the user has loaded a graph there, and until then the packaged
             demo graph, which is read-only.

`lt doctor` prints which case it is in.
"""
import csv
import os
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "inputs"

INSTALL_DIRS = ("site-packages", "dist-packages")


class Layout(NamedTuple):
    case: str
    data: Path
    work: Path
    archive: Path


def layout(root, environ=os.environ):
    """Which case a tree at root is in, and where that puts the paths that move."""
    root = Path(root)
    if root.name.lower() in INSTALL_DIRS:
        home = Path(environ.get("LT_HOME") or Path.home() / ".latentrace").expanduser().resolve()
        own = home / "data"
        return Layout("installed", own if own.is_dir() else root / "demo" / "data", home / "work", home / "archive")
    data = root / "data"
    if not data.is_dir() and (root / "demo" / "data").is_dir():
        return Layout("demo", root / "demo" / "data", root / "work", root / "archive")
    return Layout("checkout", data, root / "work", root / "archive")


CASE, DATA, _WORK, ARCHIVE = layout(ROOT)

NODES = DATA / "nodes_v2.csv"
EDGES = DATA / "edges_v2.csv"
EDGES_LEAF = DATA / "edges_v2_leaf.csv"
DOCUMENTS = DATA / "documents_v2.csv"
DEALS = DATA / "deals_v2.csv"
CANONICAL = (NODES, EDGES, EDGES_LEAF, DOCUMENTS, DEALS)

_OWN_GRAPH_ANCHOR = None


def default_anchor(nodes=None):
    """The subject a dossier or an FtM export reads when none is named: the demo graph's first row while the paths resolve
    to the demo (its anchor, by the graph's own rule), else this graph's. None means a graph of a user's own, which names
    its anchor with --anchor."""
    nodes = Path(nodes or NODES)
    if nodes.parent.parent.name != "demo":
        return _OWN_GRAPH_ANCHOR
    with open(nodes, encoding="utf-8", newline="") as f:
        return next(csv.DictReader(f))["id"]


def __getattr__(name):
    """WORK, created the first time a caller reads it. Importing this module does not
    create the folder, so no import, a hook's or a test's included, writes to disk: `import wt.paths` writes
    nothing, and the folder appears when code that will write under it asks for it (PEP 562)."""
    if name == "WORK":
        _WORK.mkdir(parents=True, exist_ok=True)
        globals()["WORK"] = _WORK
        return _WORK
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
