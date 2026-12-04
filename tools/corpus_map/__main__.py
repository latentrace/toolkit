"""The corpus map's command line; ``python3 -m tools.corpus_map -h``. The package docstring has the usage."""
import argparse
import sys
from pathlib import Path

from tools.corpus_map import entities as en
from tools.corpus_map import folds as fd
from tools.corpus_map import index as ix
from tools.corpus_map import labels as lb
from tools.corpus_map import query as qy
from tools.corpus_map import units as un

# commands that register and run themselves, and need no index loaded first
COUNTING = {"units": un, "labels": lb, "folds": fd}


def _corpus(a):
    path = Path(a.index) if a.index else ix.index_dir(a.name) / "index.json"
    if not path.exists():
        raise SystemExit("no index at %s; build it: python3 -m tools.corpus_map build <folder> --name %s"
                         % (path, a.name or "<name>"))
    return qy.Corpus.open(path)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m tools.corpus_map", description=ix.__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="index a folder (or files) of held records")
    b.add_argument("paths", nargs="+")
    for name, kw in (("orient", {}), ("topic", {}), ("search", {}), ("doc", {}), ("read", {}),
                     ("coverage", {}),
                     ("entities", {"help": "a page per canon node holding an identifier the records print"})):
        sub.add_parser(name, **kw)
    for mod in dict.fromkeys(COUNTING.values()):
        mod.register(sub)
    sp = {n: sub.choices[n] for n in sub.choices}
    sp["topic"].add_argument("topic_id")
    sp["topic"].add_argument("--expand", action="store_true", help="each subtopic with two records")
    sp["search"].add_argument("scope", help="a topic id (T, T.1, ...) or one record's id")
    sp["search"].add_argument("query")
    sp["search"].add_argument("--limit", type=int, default=qy.SEARCH_DEFAULT)
    sp["doc"].add_argument("doc_id")
    sp["doc"].add_argument("--terms", default="")
    sp["read"].add_argument("doc_id")
    g = sp["read"].add_mutually_exclusive_group(required=True)
    g.add_argument("--pages", help='"3", "3-5" or "2,7-8"')
    g.add_argument("--window", nargs=3, type=int, metavar=("PAGE", "START", "END"),
                   help="a search hit's page and character span")
    sp["read"].add_argument("--max-chars", type=int)
    sp["coverage"].add_argument("--reset", action="store_true", help="start the ledger over")
    sp["entities"].add_argument("set", nargs="?", default="", help="the corpus name given at build (or --name)")
    sp["entities"].add_argument("--nodes", default="", help="a nodes CSV in canon's columns (default data/nodes_v2.csv)")
    sp["entities"].add_argument("--out", default="", help="the pages folder (default entities/ beside the index)")
    for p in sp.values():
        p.add_argument("--name", default="", help="the corpus name given at build")
        p.add_argument("--index", default="", help="an index.json path instead of --name")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if a.cmd == "build":
        if not a.name:
            raise SystemExit("build needs --name")
        data = ix.build(a.paths, a.name)
        path = ix.save(data, Path(a.index) if a.index else ix.index_dir(a.name) / "index.json")
        print("built %s: %d records, %d chunks, %d topics, %d skipped, %d duplicates | tree %s | %s" % (
            a.name, len(data["docs"]), len(data["chunks"]), len(data["topics"]), len(data["skipped"]),
            len(data["duplicates"]), data["fingerprint"], path))
        return 0
    if a.cmd in COUNTING:
        return COUNTING[a.cmd].run(a)
    if a.cmd == "entities" and a.set and not a.name:
        a.name = a.set
    c = _corpus(a)
    if a.cmd == "entities":
        s = en.build_pages(c, a.nodes or None, a.out or None)
        print("%d pages, %d unmatched, %d collisions, %d unresolved | build %s | %s" % (
            s["pages"], s["unmatched"], s["collisions"], s["unresolved"], s["fingerprint"], s["out"]))
        return 0
    try:
        if a.cmd == "orient":
            print(qy.orient(c))
        elif a.cmd == "topic":
            print(qy.expand_topic(c, a.topic_id) if a.expand else qy.topic_card(c, a.topic_id))
        elif a.cmd == "search":
            print(qy.search_within(c, a.scope, a.query, a.limit))
        elif a.cmd == "doc":
            print(qy.doc_card(c, a.doc_id, [t.strip() for t in a.terms.split(",") if t.strip()]))
        elif a.cmd == "read":
            print(qy.read_pages(c, a.doc_id, a.pages, a.max_chars) if a.pages
                  else qy.read_window(c, a.doc_id, *a.window, a.max_chars))
        elif a.cmd == "coverage":
            if a.reset:
                c.reset_ledger()
            print(qy.coverage(c))
    except KeyError as e:
        print("refused: %s" % e.args[0])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
