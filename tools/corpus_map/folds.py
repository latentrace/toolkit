"""The fold ledger: a person folds raw labels, the raw names stay on the page, the cutoff is printed, and an
ordinary word waits for its contexts.

A label run (tools/corpus_map/labels.py) leaves raw names as the model printed them: "Function Health",
"function", "functional health labs". Collected Company's reporter folded such names in a ledger that showed what
each final name absorbed, and the ledger printed its own cutoff ("Showing the top 400 by mention count of 831",
p. 4 [Secondary]). Its screenshot also shows the trap: "Function Health" absorbs "function", a dictionary word.

    folds.csv   written by a person: raw, canonical, kind, action (fold | exclude), decided_by, decided_at, reason,
                contexts_read. A raw name with no row is its own canonical name; counting never merges without a row.

    python3 -m tools.corpus_map folds ledger   --run <dir> --folds <folds.csv> [--nodes <nodes.csv>] [--top 400]
    python3 -m tools.corpus_map folds suggest  --run <dir> [--folds <folds.csv>]
    python3 -m tools.corpus_map folds contexts --run <dir> --raw <name> [--k 6]

* Counting key: the raw name as printed, format characters dropped and fullwidth ASCII folded (entities.scan_form,
  imported). Nothing is casefolded or normalized before counting. ``suggest`` pairs names under a looser key and
  says why (Unicode form, case, plural, word order); it folds nothing.
* The ledger: canonical, kind, mentions (label instances), units, records, share of units, absorbs (each raw name
  with its own count), excluded, canon namesake; largest first; the view shows the top N and prints its cutoff.
* The ordinary-word guard: a raw name is an ordinary word when the run's units print it in lowercase inside a
  sentence at least as often as capitalized inside one (a sentence start counts as neither). Folding an ordinary word
  into a capitalized canonical name that differs from it beyond case is refused until ``contexts_read`` records a
  reading ("6 read, 5 the brand"); ``contexts`` draws the reading sheet. A script without case is ``caseless``.
  Each character is matched as printed or as its own one-code-point case partner, never through str.lower() on the
  whole name, because Python lowers U+0130 to two code points.
* Canon namesake: a canonical name whose names.norm_key equals a node's is marked for the entity-resolution
  procedure. It never links, and a name match is never merge evidence.

Navigation and counting only; a finding quotes the record. Stdlib only; reads canon through wt.paths, writes none.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from tools.corpus_map import labels as lb
from tools.corpus_map import units as un
from tools.corpus_map.entities import scan_form

COLUMNS = ("raw", "canonical", "kind", "action", "decided_by", "decided_at", "reason", "contexts_read")
ACTIONS = ("fold", "exclude")
DEFAULT_TOP = 400
CONTEXT_CHARS = 120
READING = re.compile(r"^\s*(\d+)\s+read\b", re.I)
SENTENCE_END = ".!?\n\r"
SKIP_BEFORE = " \t\"'([{“‘"
LEDGER_COLUMNS = ("canonical", "kind", "mentions", "units", "records", "share", "absorbs", "excluded", "namesake")
CONTEXT_COLUMNS = ("unit_id", "where", "context", "verdict")


def scan_key(raw: str) -> str:
    """The counting key: the name as printed, Cf dropped and fullwidth ASCII folded, nothing else."""
    return scan_form(raw or "")[0].strip()


# ---------------------------------------------------------------- folds.csv

def read_folds(path) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    seen: Dict[str, int] = {}
    for i, row in enumerate(rows, 2):
        raw, action = scan_key(row.get("raw", "")), (row.get("action") or "").strip()
        if not raw:
            raise ValueError("%s line %d: a fold row needs a raw name" % (path, i))
        if action not in ACTIONS:
            raise ValueError("%s line %d: action must be fold or exclude, not %r" % (path, i, action))
        if action == "fold" and not (row.get("canonical") or "").strip():
            raise ValueError("%s line %d: a fold needs its canonical name" % (path, i))
        if not (row.get("decided_by") or "").strip():
            raise ValueError("%s line %d: a fold row needs decided_by (who made the call)" % (path, i))
        if raw in seen:
            raise ValueError("%s line %d: %r already has a row at line %d" % (path, i, raw, seen[raw]))
        seen[raw] = i
    return rows


def canonical_map(rows: Sequence[Dict[str, str]]) -> Callable[[str], str]:
    """raw -> canonical name ("" for an excluded raw); a raw with no row is its own canonical name."""
    table = {scan_key(r["raw"]): ("" if r["action"].strip() == "exclude" else r["canonical"].strip()) for r in rows}
    return lambda raw: table.get(scan_key(raw), scan_key(raw))


# ---------------------------------------------------------------- the ordinary-word guard

def _pattern(raw: str) -> "re.Pattern[str]":
    parts = []
    for c in raw:
        alts = {c} | {x for x in (c.lower(), c.upper()) if len(x) == 1}
        parts.append("[%s]" % "".join(re.escape(a) for a in sorted(alts)) if len(alts) > 1 else re.escape(c))
    return re.compile(r"(?<!\w)" + "".join(parts) + r"(?!\w)")


def _sentence_start(text: str, at: int) -> bool:
    k = at
    while k > 0 and text[k - 1] in SKIP_BEFORE:
        k -= 1
    return k == 0 or text[k - 1] in SENTENCE_END


def word_case(raw: str, texts: Sequence[str]) -> Tuple[str, int, int]:
    """(ordinary_word | cased | caseless, lowercase inside a sentence, capitalized inside a sentence)."""
    raw = scan_key(raw)
    if not raw or not (raw[0].isupper() or raw[0].islower()):
        return "caseless", 0, 0
    pat = _pattern(raw)
    lower = capital = 0
    for text in texts:
        scan = scan_form(text)[0]
        for m in pat.finditer(scan):
            if _sentence_start(scan, m.start()):
                continue
            first = m.group(0)[0]
            lower += first.islower()
            capital += first.isupper()
    return ("ordinary_word" if lower and lower >= capital else "cased"), lower, capital


def guard(rows, texts: Sequence[str]) -> List[str]:
    """Every fold the guard refuses, with its reason; an empty list lets the ledger build."""
    out = []
    for r in rows:
        if r["action"].strip() != "fold":
            continue
        raw, canonical = scan_key(r["raw"]), r["canonical"].strip()
        if lb.label_key(raw) == lb.label_key(canonical) or not canonical[:1].isupper():
            continue
        status, low, cap = word_case(raw, texts)
        if status != "ordinary_word":
            continue
        m = READING.match(r.get("contexts_read") or "")
        if not m or int(m.group(1)) < 1:
            out.append("%r -> %r: %r is an ordinary word here (%d lowercase, %d capitalized inside a sentence); "
                       "read its contexts first (folds contexts --raw %r) and record them in contexts_read"
                       % (raw, canonical, raw, low, cap, raw))
    return out


# ---------------------------------------------------------------- instances, suggestions, contexts

def instances(run_dir) -> List[Dict[str, object]]:
    """Every checked label of a run: unit, record, raw (counting key), span and axes."""
    run_dir = Path(run_dir)
    receipt = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    rec_of = {u["unit_id"]: u["record_id"] for u in un.read(receipt["units_path"])}
    out = []
    for row in lb._checked(run_dir):
        for lab in row["labels"]:
            out.append({"unit_id": row["unit_id"], "record_id": rec_of[row["unit_id"]], "raw": scan_key(lab["raw"]),
                        "start": lab["start"], "end": lab["end"], "axes": lab.get("axes", {})})
    return out


def _deplural(tokens: Sequence[str]) -> List[str]:
    return [t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t for t in tokens]


def why_pair(a: str, b: str) -> Optional[str]:
    if unicodedata.normalize("NFC", a) == unicodedata.normalize("NFC", b):
        return "Unicode form"
    if lb.label_key(a) == lb.label_key(b):
        return "case"
    ta, tb = lb.label_key(a).split(), lb.label_key(b).split()
    if _deplural(ta) == _deplural(tb):
        return "plural"
    if sorted(_deplural(ta)) == sorted(_deplural(tb)):
        return "word order"
    return None


def suggest(raws: Sequence[str], folds=None) -> List[Tuple[str, str, str]]:
    """(raw, raw, reason) pairs a person may want to fold; pairs already folded to one name are left out."""
    canon = canonical_map(folds or [])
    names = sorted(set(raws))
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if canon(a) and canon(a) == canon(b):
                continue
            reason = why_pair(a, b)
            if reason:
                out.append((a, b, reason))
    return out


def draw_contexts(run_dir, raw: str, k: int = 6) -> Path:
    """contexts_<slug>.csv: a seeded draw of the raw name's instances, each with the words around it."""
    run_dir = Path(run_dir)
    receipt = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    by_id = {u["unit_id"]: u for u in un.read(receipt["units_path"])}
    key = scan_key(raw)
    pool = [i for i in instances(run_dir) if i["raw"] == key]
    if not pool:
        raise ValueError("no instance of %r in run %s" % (raw, run_dir.name))
    pick = lb.seeded("%s|contexts|%s" % (run_dir.name, key)).sample(pool, min(k, len(pool)))
    path = run_dir / ("contexts_%s.csv" % lb.slug(raw))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CONTEXT_COLUMNS, lineterminator="\n")
        w.writeheader()
        for i in sorted(pick, key=lambda x: (x["unit_id"], x["start"])):
            text = by_id[i["unit_id"]]["text"]
            a, b = i["start"], i["end"]
            ctx = text[max(0, a - CONTEXT_CHARS):a] + "[[" + text[a:b] + "]]" + text[b:b + CONTEXT_CHARS]
            w.writerow({"unit_id": i["unit_id"], "where": lb.where(by_id[i["unit_id"]]), "context": ctx,
                        "verdict": ""})
    return path


# ---------------------------------------------------------------- the ledger

def _namesakes(nodes_path) -> Dict[str, List[str]]:
    from wt.sources._base.names import norm_key
    out: Dict[str, List[str]] = {}
    if nodes_path is None:
        return out
    with open(nodes_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            k = norm_key(row.get("name") or "")
            if k:
                out.setdefault(k, []).append(row["id"])
    return out


def ledger(run_dir, folds_rows, nodes_path=None, top: int = DEFAULT_TOP):
    """(ledger rows, refusals, the denominator line, the excluded raw names with their counts)."""
    from wt.sources._base.names import norm_key
    run_dir = Path(run_dir)
    receipt = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    all_units = un.read(receipt["units_path"])
    run_ids = set(lb.run_units(run_dir, all_units))
    texts = [u["text"] for u in all_units if u["unit_id"] in run_ids]
    refusals = guard(folds_rows, texts)
    canon = canonical_map(folds_rows)
    kinds = {r["canonical"].strip(): (r.get("kind") or "").strip() for r in folds_rows if r["action"].strip() == "fold"}
    names = _namesakes(nodes_path)
    agg: Dict[str, Dict[str, object]] = {}
    excluded: Dict[str, int] = {}
    unit_labels: Dict[str, set] = {}
    for inst in instances(run_dir):
        c = canon(inst["raw"])
        if not c:
            excluded[inst["raw"]] = excluded.get(inst["raw"], 0) + 1
            continue
        a = agg.setdefault(c, {"mentions": 0, "units": set(), "records": set(), "absorbs": {}})
        a["mentions"] += 1
        a["units"].add(inst["unit_id"])
        a["records"].add(inst["record_id"])
        a["absorbs"][inst["raw"]] = a["absorbs"].get(inst["raw"], 0) + 1
        unit_labels.setdefault(inst["unit_id"], set()).add(c)
    run_records = {u["record_id"] for u in all_units if u["unit_id"] in run_ids}
    # the run's units and its records' empty windows, so the line says what it left out
    run_units = [u for u in all_units if u["unit_id"] in run_ids
                 or (u.get("empty") == "yes" and u["record_id"] in run_records)]
    share_rows, line = un.shares(run_units, unit_labels)
    share = {lab: pct for lab, _, pct in share_rows}
    rows = []
    for c, a in agg.items():
        ids = names.get(norm_key(c), [])
        rows.append({"canonical": c, "kind": kinds.get(c, ""), "mentions": a["mentions"], "units": len(a["units"]),
                     "records": len(a["records"]), "share": round(share.get(c, 0.0), 1),
                     "absorbs": "; ".join("%s (%d)" % (r, n) for r, n in sorted(a["absorbs"].items(),
                                                                                key=lambda t: (-t[1], t[0]))),
                     "excluded": "", "namesake": ";".join(ids)})
    rows.sort(key=lambda r: (-r["mentions"], r["canonical"]))
    return rows, refusals, line, excluded


def render_md(run_id: str, rows, line: str, excluded, top: int, status: str) -> str:
    shown = rows[:top]
    out = ["# Fold ledger, run %s" % run_id, ""]
    if status == "probe_missed":
        out += ["**%s:** this run missed a known answer, so its counts are a floor and its zeros are void." % lb.VOID, ""]
    out.append(line + ".")
    if len(rows) > top:
        out.append("Showing the top %d of %d canonical names by mention count. Names below the cutoff were not "
                   "reviewed in this view." % (top, len(rows)))
    out += ["", "| Canonical | Kind | Mentions | Units | Records | Share of units | Absorbs | Canon namesake |",
            "|---|---|---|---|---|---|---|---|"]
    for r in shown:
        name = ("lead only, not linked: %s" % r["namesake"]) if r["namesake"] else ""
        out.append("| %s | %s | %d | %d | %d | %.1f%% | %s | %s |" % (
            r["canonical"], r["kind"], r["mentions"], r["units"], r["records"], r["share"], r["absorbs"], name))
    if excluded:
        out += ["", "Excluded raw names (counted nowhere): " + "; ".join(
            "%s (%d)" % (k, v) for k, v in sorted(excluded.items()))]
    return "\n".join(out) + "\n"


def write_ledger(run_dir, folds_path, nodes_path=None, top: int = DEFAULT_TOP):
    """Write ledger.csv and ledger.md, and the folds' sha256 into the receipt; refuse with nothing written."""
    run_dir, folds_path = Path(run_dir), Path(folds_path)
    rows, refusals, line, excluded = ledger(run_dir, read_folds(folds_path), nodes_path, top)
    if refusals:
        return refusals, None
    receipt = json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))
    with open(run_dir / "ledger.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(r)
        for raw, n in sorted(excluded.items()):
            w.writerow({"canonical": raw, "mentions": n, "excluded": "yes"})
    md = render_md(run_dir.name, rows, line, excluded, top, receipt.get("status", ""))
    (run_dir / "ledger.md").write_text(md, encoding="utf-8")
    receipt["folds_sha256"] = lb.sha256_file(folds_path)
    lb._write_receipt(run_dir, receipt)
    return [], md


# ---------------------------------------------------------------- command line

def register(sub) -> None:
    p = sub.add_parser("folds", help="the fold ledger: ledger, suggest, contexts")
    p.add_argument("action", choices=("ledger", "suggest", "contexts"))
    p.add_argument("--run", required=True, help="a checked run folder")
    p.add_argument("--folds", default="", help="folds.csv, written by a person")
    p.add_argument("--nodes", default="", help="a nodes CSV in canon's columns (default data/nodes_v2.csv)")
    p.add_argument("--top", type=int, default=DEFAULT_TOP, help="ledger: how many names the view shows")
    p.add_argument("--raw", default="", help="contexts: the raw name to read")
    p.add_argument("--k", type=int, default=6, help="contexts: how many instances to draw")


def run(a) -> int:
    from wt import paths
    try:
        if a.action == "ledger":
            if not a.folds:
                raise ValueError("ledger needs --folds")
            refusals, md = write_ledger(a.run, a.folds, a.nodes or paths.NODES, a.top)
            if refusals:
                print("REFUSED: %d fold(s); nothing written" % len(refusals))
                print("\n".join("  " + r for r in refusals))
                return lb.EXIT_FAULTS
            print(md, end="")
            return lb.EXIT_OK
        if a.action == "suggest":
            rows = read_folds(a.folds) if a.folds else []
            pairs = suggest([i["raw"] for i in instances(a.run)], rows)
            print("%d suggestion(s); none is applied" % len(pairs))
            for x, y, why in pairs:
                print("  %r ~ %r  (%s)" % (x, y, why))
            return lb.EXIT_OK
        if not a.raw:
            raise ValueError("contexts needs --raw")
        print("contexts sheet for %r: %s" % (a.raw, draw_contexts(a.run, a.raw, a.k)))
        return lb.EXIT_OK
    except ValueError as e:
        print("refused: %s" % e)
        return lb.EXIT_FAULTS
