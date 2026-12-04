"""Build a package's citation register and look up archived copies of what it cites.

    python3 tools/citation_register.py lookup <briefing.md> [--ledger <annex.md> ...]
        [--out-dir <dir>] [--max N] [--interval S] [--probe-url URL]
        [--wait-for-probe MINUTES] [--wait-cap MINUTES]
    python3 tools/citation_register.py build  <briefing.md> [--ledger <annex.md> ...] [--out-dir <dir>]

The register (``register.csv``) holds one row per source id in the package's ledgers: its URL, the
Internet Archive's copy of it if one exists, and whether the house keeps its own copy and why
(wt/dossier/citation_register.py). ``lookup`` asks the archive's availability API about every URL
it has not yet resolved and rewrites the register; ``build`` rewrites the register from the
lookups already made, with no network. Both write to work/citation_register/<stem>/ by default:

    register.csv          the register; a person's columns are kept across rebuilds
    archive_lookups.csv   every lookup answer, appended as it lands (the resume point)
    lookup_runlog.txt     each run's probe, counts, pacing and stop reason

Lookup only: no run creates a capture (wt/sources/wayback/lookup.py rule 1). The CDX API is asked
first and the availability API only when CDX errors (rule 2: the availability API can wall an
address for hours while CDX answers). Terminal lane with
the VPN off or archive.org split-tunnelled (docs/sources/WAYBACK_README.md). A run that stops on a
throttle wall has lost nothing: run it again later and it asks only what is still open, or run it
with --wait-for-probe so it probes every that many minutes and starts when the wall lifts.
Exit codes: 0 every URL is answered; 3 some URLs are still open (deferred, or not yet asked under
--max) or the run stopped at a throttle wall, a long Retry-After or the wait cap (resumable, run
again later); 1 stopped for a person (the probe could not reach the archive, or the archive's reply
changed shape); 2 bad arguments. ASCII-only stdout.
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wt.dossier.citation_register import (CAPTURE_WINDOW_DAYS, build_register, capture_counts,  # noqa
                                          load_register, sources, summary, write_register)
from wt.paths import WORK  # noqa
from wt.sources.wayback import lookup as lk  # noqa


def _ascii(s) -> str:
    return str(s).encode("ascii", "replace").decode("ascii")


def _paths(a):
    md = Path(a.md)
    out = Path(a.out_dir) if a.out_dir else WORK / "citation_register" / md.stem
    return md, out, out / "register.csv", out / "archive_lookups.csv", out / "lookup_runlog.txt"


def _check_inputs(a) -> int:
    for p in [a.md] + list(a.ledger):
        if not Path(p).is_file():
            print("error: no such document: %s" % _ascii(p))
            return 2
    return 0


def _rebuild(md, ledgers, reg_path, ckpt_path):
    rows = sources(md, ledgers)
    reg = build_register(rows, lk.load_checkpoint(ckpt_path), load_register(reg_path))
    write_register(reg, reg_path)
    return reg


def _report(reg, reg_path):
    s = summary(reg)
    print("REGISTER  %d sources: keep a copy %d, pointer only %d, pending %d -> %s"
          % (len(reg), s.get("yes", 0), s.get("no", 0), s.get("pending", 0), _ascii(reg_path)))
    c = capture_counts(reg)
    print("CAPTURE  clean copies: %d dated against the read, %d against the ledger's date only, "
          "%d not checked; %d kept as captured more than %d days off"
          % (c["read"], c["ledger"], c["none"], c["far"], CAPTURE_WINDOW_DAYS))


def cmd_build(a, **_) -> int:
    if _check_inputs(a):
        return 2
    md, out, reg_path, ckpt_path, _log = _paths(a)
    _report(_rebuild(md, a.ledger, reg_path, ckpt_path), reg_path)
    return 0


def cmd_lookup(a, session=None, sleep=None, clock=None, now=None) -> int:
    if _check_inputs(a):
        return 2
    md, out, reg_path, ckpt_path, log_path = _paths(a)
    if a.wait_for_probe is not None and a.wait_for_probe <= 0:
        print("error: --wait-for-probe takes a positive number of minutes")
        return 2
    if a.wait_for_probe is not None and a.wait_cap < a.wait_for_probe:
        print("error: --wait-cap must be at least --wait-for-probe")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    try:
        kw = {}
        if sleep is not None:
            kw["sleep"] = sleep
        if clock is not None:
            kw["clock"] = clock
        if now is not None:
            kw["now"] = now
        client = lk.LookupClient(session, base_interval=a.interval, **kw)
    except ValueError as exc:
        print("error: %s" % exc)
        return 2
    rows = sources(md, a.ledger)
    lines = ["== %s lookup %s" % (datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                                  md.name)]

    def log(msg):
        lines.append(msg)
        print(_ascii(msg))

    res = lk.run([r.url for r in rows.values()], ckpt_path, client, probe_url=a.probe_url,
                 max_rows=a.max, wait_for_probe=a.wait_for_probe, wait_cap=a.wait_cap, log=log)
    counts = ", ".join("%s %d" % kv for kv in sorted(res.counts.items())) or "none"
    log("LOOKED UP %d: %s; throttles %d; interval now %.1f s" % (res.asked, counts, res.throttles,
                                                                 res.interval))
    if res.stopped:
        log("STOPPED  %s" % res.stopped)
    elif res.open:
        log("OPEN     %d URL(s) still unresolved (deferred, or not yet asked); run again later" % res.open)
    with open(log_path, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(_ascii(x) for x in lines) + "\n")
    reg = _rebuild(md, a.ledger, reg_path, ckpt_path)
    _report(reg, reg_path)
    if res.stopped:
        return 3 if res.resumable else 1
    return 3 if res.open else 0


def main(argv=None, **inject) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    exits = ("exit codes: 0 every URL answered; 3 rows still open, a throttle wall, a long "
             "Retry-After or the wait cap (resumable: run again later, or with --wait-for-probe); "
             "1 the probe could not reach the archive, or a reply changed shape; 2 bad arguments")
    for name, fn, help_ in (("lookup", cmd_lookup, "look up archived copies, then rewrite the register"),
                            ("build", cmd_build, "rewrite the register from lookups already made")):
        p = sub.add_parser(name, help=help_, epilog=exits if name == "lookup" else None)
        p.add_argument("md")
        p.add_argument("--ledger", action="append", default=[], metavar="DOC.md",
                       help="another document whose source ledger defines ids the package cites")
        p.add_argument("--out-dir", help="default: work/citation_register/<stem>/")
        if name == "lookup":
            p.add_argument("--max", type=int, default=None, help="ask at most N URLs this run")
            p.add_argument("--interval", type=float, default=lk.DEFAULT_INTERVAL,
                           help="seconds between requests (default %.0f, at least %.0f)"
                                % (lk.DEFAULT_INTERVAL, lk.MIN_INTERVAL))
            p.add_argument("--probe-url", default=lk.PROBE_URL,
                           help="a page the archive certainly holds (the known answer)")
            p.add_argument("--wait-for-probe", type=float, default=None, metavar="MINUTES",
                           help="before the first row, send the probe again every MINUTES until "
                                "the archive answers it clean (a wall has lasted four to six hours)")
            p.add_argument("--wait-cap", type=float, default=lk.WAIT_CAP, metavar="MINUTES",
                           help="stop waiting for the probe after this long and exit 3 "
                                "(default %.0f)" % lk.WAIT_CAP)
        p.set_defaults(func=fn)
    a = ap.parse_args(argv)
    return a.func(a, **inject)


if __name__ == "__main__":
    sys.exit(main())
