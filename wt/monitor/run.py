"""Read a monitor run's route for a scheduler or a person.

    python3 -m wt.monitor.run --staged work/<instance> [--instance plum]

The instance's driver fetches and calls the gate, because only the driver holds the run's
context (the prior count, the source's reported total); this runner never fetches and never
re-gates. It reads the route.json the gate wrote, prints the route and the summary's path, and
exits by the route: 0 quiet or auto, 4 review, 2 issue. A missing or unreadable route.json, or one
from another instance, exits 2: a run that left no route is treated as a failed run.
"""
import argparse
import json
import sys
from pathlib import Path

from wt.monitor.gate import EXIT, ROUTES


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read a monitor run's gate route.")
    ap.add_argument("--staged", required=True, help="the instance's output directory")
    ap.add_argument("--instance", help="refuse a route.json written by another instance")
    args = ap.parse_args(argv)
    path = Path(args.staged) / "route.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print("ISSUE: no readable route at %s (%s)" % (path, e.__class__.__name__))
        return EXIT["issue"]
    route_ = record.get("route")
    if route_ not in ROUTES or (args.instance and record.get("instance") != args.instance):
        print("ISSUE: route.json at %s names route %r for instance %r" % (path, route_, record.get("instance")))
        return EXIT["issue"]
    print("%s: %s (%s); summary %s" % (record.get("instance"), route_,
                                       json.dumps(record.get("counts") or {}, sort_keys=True),
                                       path.parent / "GATE_SUMMARY.md"))
    return EXIT[route_]


if __name__ == "__main__":
    sys.exit(main())
