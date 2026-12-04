"""Draft the claim ledger's data from a delivered package, and record approvals.

The claim ledger is the annex's companion sheet: one row per claim, with its excerpt, pinpoint,
source and status, rendered by claims.py in the news-atom-lite fork. This command writes the draft
claims that sheet is rendered from. It reads a delivered briefing, the quote bindings beside it and
its source ledger, and writes three files to a scratch folder (work/ledger_claims/<stem>/ by default):

    python3 tools/ledger_claims.py build <briefing.md> [--quotes <stem>.quotes.json]
        [--ledger <annex.md> ...] [--out-dir <dir>] [--previous <claims.jsonl>] [--prefix B5]
    python3 tools/ledger_claims.py approve <claims.jsonl> --by <initials> (--ids ID[,ID...] | --all)
        [--gate evidence] --out <new.jsonl>
    python3 tools/ledger_claims.py reject  <claims.jsonl> --by <initials> --ids ID[,ID...]
        --reason wrong|duplicate|unreliable_source|other [--gate evidence] --out <new.jsonl>
    python3 tools/ledger_claims.py notice  <claims_vN.partner.jsonl> --previous <claims_v1.partner.jsonl>
        [--previous ...] --by <initials> --handoff-version N [--package NAME] [--out-dir <dir>] [--log <csv>]

build: <stem>.claims.jsonl holds the claims every input fully supports, each review pending;
<stem>.claims_todo.csv lists each chipped sentence it could not complete and why; and
<stem>.sources.map.json maps each source id to the held text its spans index, for
`claims.py validate --source-map`. --ledger adds the source ledger of another document (the annex,
an earlier briefing) for ids the briefing cites but defines elsewhere; the briefing's own rows win.
--previous reuses the claim ids of an earlier build or delivery
wherever the statement is unchanged, so a delivered id never moves.

approve and reject: record a person's decision at a gate on a new copy of the file, and append it to
decisions.csv beside the claims (who, when, which gate, why, and the build's batch id). They decide
nothing; the person running them does. Every run of build stamps its claims with a batch
id, so a bad run can be found and withdrawn whole. No command touches canon or the package.
ASCII-only stdout.

notice (BERKELEY-4): from the second handoff on, compare the delivery about to go out with every
earlier delivery and write the partner's change notice, notice_vN.md with notice_vN.csv beside it
(beside the new delivery by default). One entry per delivered claim that changed: the claim as
delivered, the claim now and the reason, from the change_note of the version that made the change.
Each change is appended to the decision log as gate "notice". It refuses (exit 2, nothing written)
when a delivered version is missing or edited, a change has no change_note, or the notice exists;
with no change it writes nothing and exits 0.

Then, in the news-atom-lite folder:

    python3 claims.py validate <claims.jsonl> --source-map <stem>.sources.map.json --strict
    python3 claims.py render   <claims.jsonl> --source-map <stem>.sources.map.json --strict --out ledger.xlsx
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from wt.dossier.ledger_claims import (REJECT_REASONS, append_log, approve, build, change_notice,  # noqa
                                      notice_log, reject, write, write_notice)
from wt.paths import WORK  # noqa


def _ascii(s: str) -> str:
    return s.encode("ascii", "replace").decode("ascii")


def _load_jsonl(path: Path):
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        line = line.rstrip("\r")
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError as exc:
                raise SystemExit("error: %s line %d is not JSON (%s)" % (path.name, n, exc))
    return out


def cmd_build(a) -> int:
    md = Path(a.md)
    if not md.is_file():
        print("error: no such briefing: %s" % _ascii(str(md)))
        return 2
    previous = _load_jsonl(Path(a.previous)) if a.previous else None
    for extra in a.ledger:
        if not Path(extra).is_file():
            print("error: no such ledger document: %s" % _ascii(extra))
            return 2
    res = build(md, a.quotes, previous=previous, prefix=a.prefix, extra_ledgers=a.ledger)
    out_dir = Path(a.out_dir) if a.out_dir else WORK / "ledger_claims" / md.stem
    paths = write(res, out_dir, md.stem)
    done = len(res.claims)
    pct = (100.0 * done / res.chipped) if res.chipped else 0.0
    print("BUILT  %d of %d chipped sentences as claims (%.0f%%); %d to the to-do list; batch %s"
          % (done, res.chipped, pct, len(res.todo), _ascii(res.batch)))
    reasons = {}
    for t in res.todo:
        for r in t.reasons.split(" | "):
            key = r.split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
    for k, v in sorted(reasons.items(), key=lambda kv: -kv[1]):
        print("  TODO %4d  %s" % (v, _ascii(k)))
    for c in res.conflicts:
        print("  CONFLICT  %s" % _ascii(c))
    for k, p in paths.items():
        print("  %-6s %s" % (k, _ascii(str(p))))
    return 0


def cmd_decide(a) -> int:
    src, out = Path(a.claims), Path(a.out)
    if out.resolve() == src.resolve():
        print("error: --out would overwrite the input; write a new file")
        return 2
    if out.exists():
        print("error: %s exists; choose a new name" % _ascii(str(out)))
        return 2
    rejecting = a.cmd == "reject"
    if rejecting and not a.ids:
        print("error: name the claims to reject with --ids")
        return 2
    if not rejecting and not a.all and not a.ids:
        print("error: name the claims with --ids, or pass --all")
        return 2
    ids = None if (not rejecting and a.all) else [i.strip() for i in a.ids.split(",") if i.strip()]
    claims = _load_jsonl(src)
    known = {c.get("claim_id") for c in claims}
    unknown = [i for i in (ids or []) if i not in known]
    if unknown:
        print("error: not in %s: %s" % (src.name, ", ".join(unknown)))
        return 2
    try:
        if rejecting:
            new, log = reject(claims, ids, a.gate, a.by, a.reason)
        else:
            new, log = approve(claims, ids, a.gate, a.by)
    except ValueError as exc:
        print("error: %s" % exc)
        return 2
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for c in new:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    log_path = Path(a.log) if a.log else src.with_name("decisions.csv")
    append_log(log_path, log, out.name)
    verb = "REJECTED" if rejecting else "APPROVED"
    print("%s  %d claim(s) at gate %s by %s -> %s (logged to %s)"
          % (verb, len(log), a.gate, _ascii(a.by), _ascii(str(out)), _ascii(log_path.name)))
    return 0


def cmd_notice(a) -> int:
    new_path = Path(a.claims)
    for p in [new_path] + [Path(x) for x in a.previous]:
        if not p.is_file():
            print("error: no such delivery: %s" % _ascii(str(p)))
            return 2
    if a.handoff_version < 2:
        print("error: --handoff-version is the handoff this delivery is (2 or later)")
        return 2
    previous = [c for x in a.previous for c in _load_jsonl(Path(x))]
    res = change_notice(previous, _load_jsonl(new_path))
    if res.problems:
        print("REFUSED  %d problem(s); nothing written" % len(res.problems))
        for p in res.problems:
            print("  PROBLEM  %s" % _ascii(p))
        return 2
    if not res.changes:
        print("NO CHANGE  no delivered claim changed; %d added; no notice written" % len(res.added))
        return 0
    out_dir = Path(a.out_dir) if a.out_dir else new_path.parent
    try:
        rows = notice_log(res, a.by, a.handoff_version)
        paths = write_notice(res, out_dir, a.handoff_version, a.package or new_path.stem)
    except (ValueError, FileExistsError) as exc:
        print("error: %s" % _ascii(str(exc)))
        return 2
    log_path = Path(a.log) if a.log else new_path.with_name("decisions.csv")
    append_log(log_path, rows, paths["md"].name)
    print("NOTICE  %d delivered claim(s) changed (%d revised, %d withdrawn); %d added -> %s (logged to %s)"
          % (len(res.changes), sum(c["change"] == "revised" for c in res.changes),
             sum(c["change"] == "withdrawn" for c in res.changes), len(res.added),
             _ascii(str(paths["md"])), _ascii(log_path.name)))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="draft claims from a delivered briefing")
    b.add_argument("md")
    b.add_argument("--quotes", help="the .quotes.json binding (default: beside the briefing)")
    b.add_argument("--ledger", action="append", default=[], metavar="DOC.md",
                   help="another document whose source ledger defines ids the briefing cites")
    b.add_argument("--out-dir", help="default: work/ledger_claims/<stem>/")
    b.add_argument("--previous", help="an earlier build or delivery, to keep its claim ids")
    b.add_argument("--prefix", help="claim id prefix (default: the ledger ids' prefix, else LT)")
    b.set_defaults(func=cmd_build)
    p = sub.add_parser("approve", help="record a person's approval at a gate")
    p.add_argument("claims")
    p.add_argument("--by", required=True, help="who approved (initials)")
    p.add_argument("--ids", help="comma-separated claim ids")
    p.add_argument("--all", action="store_true")
    p.add_argument("--gate", default="evidence")
    p.add_argument("--out", required=True)
    p.add_argument("--log", help="decision log (default: decisions.csv beside the claims)")
    p.set_defaults(func=cmd_decide)
    r = sub.add_parser("reject", help="record a person's rejection, with the reason")
    r.add_argument("claims")
    r.add_argument("--by", required=True, help="who rejected (initials)")
    r.add_argument("--ids", required=True, help="comma-separated claim ids")
    r.add_argument("--reason", required=True, choices=REJECT_REASONS)
    r.add_argument("--gate", default="evidence")
    r.add_argument("--out", required=True)
    r.add_argument("--log", help="decision log (default: decisions.csv beside the claims)")
    r.set_defaults(func=cmd_decide, all=False)
    n = sub.add_parser("notice", help="write the partner's notice of delivered claims that changed")
    n.add_argument("claims", help="the delivery about to go out (the partner export)")
    n.add_argument("--previous", action="append", required=True, metavar="DELIVERY.jsonl",
                   help="an earlier delivery; repeat for each")
    n.add_argument("--by", required=True, help="who sends the notice (initials)")
    n.add_argument("--handoff-version", type=int, required=True, help="the handoff this delivery is")
    n.add_argument("--package", help="the package name the notice prints (default: the file's stem)")
    n.add_argument("--out-dir", help="default: beside the new delivery")
    n.add_argument("--log", help="decision log (default: decisions.csv beside the new delivery)")
    n.set_defaults(func=cmd_notice)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
