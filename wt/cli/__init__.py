"""wt - one discoverable dispatcher over the read-only / stage-only entry points.

This is a THIN forwarder, not a
rewrite: each verb maps to an existing module/script's argv, and the dispatcher
subprocesses it via sys.executable (so it is correct on both the `py -3.13` lane
and a bare-`python3` container) and propagates the child's exit code unchanged.

Inclusion predicate: a verb is here iff it is read-only over
canon OR writes ONLY under --out / work/. Anything that mutates data/, merges
nodes, loads the graph store, adjudicates, or commits is DELIBERATELY excluded -
its friction is load-bearing (the canonical-write gate, the entity-resolution
procedure). Do not wire those here.

    py -3.13 -m wt.cli              # grouped verb list + exit-code legend
    py -3.13 -m wt.cli gate         # forwards to gate.py, exits with its code
    py -3.13 -m wt.cli dossier --anchor <id> --out work/d   # forwards argv tail
    py -3.13 -m wt.cli source list  # in-process introspection of wt/sources/*

All stdout is ASCII-only (the Windows cp1252 terminal lane).
"""
from __future__ import annotations

import subprocess
import sys
from collections import namedtuple
from pathlib import Path

from wt import paths

ROOT = Path(__file__).resolve().parents[2]

# spec: the argv tail handed to the interpreter. A root script (["gate.py"]) or a
# module (["-m", "wt.dossier"]). group is display-only. The child owns its own
# argument parsing, stops, and exit code; we never re-implement them here.
Verb = namedtuple("Verb", "group spec summary")

# Flat verbs. Order within a group is the display order.
VERBS = {
    # read-only over canon (reports; never writes)
    "orient": Verb("read", ["orient.py"],
                   "session bring-up (ops_check + state + pointers)"),
    "state":  Verb("read", ["state.py"],
                   "re-derive graph metrics; reports, never exits red"),
    "gate":   Verb("read", ["gate.py"],
                   "structural gate verdict; GATE: GREEN|RED (exit 0/1/2)"),
    "ops":    Verb("read", ["ops_check.py"],
                   "continuity / drift check; green / yellow / red"),
    "query":  Verb("read", ["-m", "wt.query"],
                   "k-hop neighborhood as citable triples; --find name search"),
    # write-only under --out / work/ (stages a draft; NEVER writes data/)
    "dossier": Verb("stage", ["-m", "wt.dossier"],
                    "stage a dossier draft to --out (exit 3/4/5)"),
    "ftm":     Verb("stage", ["-m", "wt.ftm_export"],
                    "stage an FtM projection to --out (exit 3/4)"),
}

# `graphdb` is a group verb (read-only over canon; it stages diff CSVs to work/).
GRAPHDB = {
    "status": (["-m", "wt.graphdb.check_connection"],
               "verify Neo4j connectivity from .env (read-only)"),
    "diff":   (["-m", "wt.graphdb.export_diff"],
               "canon -> graph-store diff; stages CSVs to work/ (no data/ write)"),
}

HELD_WORDS = "needs a graph database and is not in this release"

GROUP_TITLES = {
    "read":  "read-only over canon (reports)",
    "stage": "write-only under --out / work/ (stages a draft; never data/)",
}

# Exit codes are DOCUMENTED here, not enforced: each verb passes its OWN code
# through unchanged (dispatch never normalizes). The codes are not uniform across
# the surface - read-side verbs use 0=ok/non-zero=problem; only gate and the stage
# verbs carry the richer codes. Presented per-group so the table can't misinform.
EXIT_CONVENTION = [
    ("read-side (orient / state / ops / graphdb)", "0 = ok, non-zero = problem"),
    ("gate", "0 = GREEN, 1 = RED, 2 = error"),
    ("stage (dossier / ftm / check)",
     "0 = staged OK, 2 = probe STOP, 3 = empty (suspect a join bug), "
     "4 = fidelity/validation red, 5 = prose-lint red"),
]


def _default_runner(tail):
    """Subprocess the resolved argv tail under the current interpreter, at repo root.

    sys.executable keeps us on whatever launched wt.cli (py -3.13 or python3); cwd
    = ROOT so a relative --out lands in the repo's work/. Returns the child's code.
    An installed tool writes nothing beside itself (wt/paths.py), so there the child runs
    in LT_HOME, with a root script named by its full path.
    """
    if paths.CASE != "installed":
        return subprocess.run([sys.executable, *tail], cwd=str(ROOT)).returncode
    script = [str(ROOT / tail[0])] if tail[0].endswith(".py") else [tail[0]]
    return subprocess.run([sys.executable, *script, *tail[1:]], cwd=str(paths.WORK.parent)).returncode


def build_help():
    """The grouped verb list + exit-code legend, as an ASCII string."""
    out = ["wt - read-only / stage-only dispatcher over Latent Trace entry points",
           "  (write / merge / adjudicate are deliberately NOT here)",
           "",
           "usage: py -3.13 -m wt.cli <verb> [args...]",
           "       py -3.13 -m wt.cli <verb> --help     # forwarded to the verb",
           ""]
    for group, title in GROUP_TITLES.items():
        out.append(f"{title}:")
        for name, v in VERBS.items():
            if v.group == group:
                out.append(f"  {name:<9} {v.summary}")
        out.append("")
    out.append("graph store (read-only over canon):")
    for sub, (_spec, summary) in GRAPHDB.items():
        out.append(f"  graphdb {sub:<6} {HELD_WORDS if _graphdb_held(sub) else summary}")
    out.append("")
    out.append("discovery:")
    out.append("  source list   enumerate wt/sources/* drivers (no execution)")
    out.append("")
    out.append("exit codes (documented, not normalized; each verb passes its own through):")
    for group, codes in EXIT_CONVENTION:
        out.append(f"  {group}:")
        out.append(f"    {codes}")
    return "\n".join(out)


def _graphdb_held(sub):
    """A graph-store verb whose module this tree does not carry."""
    return not ROOT.joinpath(*GRAPHDB[sub][0][1].split(".")).with_suffix(".py").exists()


def _graphdb(rest, runner):
    if not rest or rest[0] in ("-h", "--help", "help"):
        print("graphdb subcommands (read-only):")
        for sub, (_spec, summary) in GRAPHDB.items():
            print(f"  {sub:<8} {HELD_WORDS if _graphdb_held(sub) else summary}")
        return 0
    sub, tail = rest[0], rest[1:]
    if sub not in GRAPHDB:
        sys.stderr.write(f"wt: unknown graphdb subcommand '{sub}' "
                         f"(have: {', '.join(GRAPHDB)})\n")
        return 2
    if _graphdb_held(sub):
        sys.stderr.write(f"wt: graphdb {sub} {HELD_WORDS}.\n")
        return 2
    return runner(GRAPHDB[sub][0] + tail)


def _source_list():
    """Introspect wt/sources/* and print each source's driver modules.

    A read-only navigation aid. It does NOT
    classify drivers read-vs-write: a filename is not a reliable signal - some
    run_* drivers write canonical data/ by DEFAULT (e.g. run_fec_aggregate), and
    others (run_t1b_cikfmt) write behind an --apply flag. Read a driver's own
    module docstring before running it; canonical writes stay gated and are
    invoked directly, never through this dispatcher.
    """
    src = ROOT / "wt" / "sources"
    if not src.is_dir():
        sys.stderr.write("wt: wt/sources not found\n")
        return 2
    print("wt/sources drivers (navigation only - NOT classified read vs write):")
    for d in sorted(p for p in src.iterdir() if p.is_dir()):
        if d.name.startswith(("_", ".")) or d.name == "__pycache__":
            continue
        drivers = sorted(
            f.stem for f in d.glob("*.py")
            if not f.stem.startswith("_")
            and f.stem.split("_")[0] in (
                "run", "apply", "stage", "build", "wire", "mint", "cache"))
        if not drivers:
            continue
        print(f"  {d.name}:")
        for stem in drivers:
            print(f"    wt.sources.{d.name}.{stem}")
    print("\n  Some run_* drivers write canonical data/ by default (e.g. "
          "run_fec_aggregate). Read the\n  module docstring first; invoke "
          "directly (py -3.13 -m wt.sources.<src>.<driver>) - canonical\n  "
          "writes are gated and are NOT wired through this dispatcher.")
    return 0


def _source(rest):
    if not rest or rest[0] in ("-h", "--help", "help", "list"):
        return _source_list()
    if rest[0].startswith("-"):
        sys.stderr.write("wt: `source` needs a source name; see `wt source list`\n")
        return 2
    # `source <name> run|discover` is a later pass: 50 drivers
    # with inconsistent argv. Point at direct invocation rather than guess.
    sys.stderr.write(
        f"wt: `source {' '.join(rest)}` is not wired yet (deferred to a later "
        f"pass).\n    Run it directly: py -3.13 -m wt.sources.{rest[0]}.<driver>\n"
        f"    `wt source list` shows the available drivers.\n")
    return 2


def dispatch(argv, runner=None):
    """Route argv to a verb. runner is injectable so routing is testable without
    a subprocess or live canon; defaults to the real subprocess forwarder."""
    runner = runner or _default_runner
    argv = list(argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(build_help())
        return 0
    verb, rest = argv[0], argv[1:]
    if verb == "graphdb":
        return _graphdb(rest, runner)
    if verb == "source":
        return _source(rest)
    if verb in VERBS:
        return runner(VERBS[verb].spec + rest)
    sys.stderr.write(f"wt: unknown verb '{verb}'\n\n")
    sys.stderr.write(build_help() + "\n")
    return 2


def main(argv=None):
    return dispatch(sys.argv[1:] if argv is None else argv)
