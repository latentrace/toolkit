"""An investigation's questions, each bound to the query that answers it, with a verdict.

A question file (inputs/questions/<investigation>.csv, format in inputs/questions/README.md) holds one row per
hypothesis. Its `query` names a function and its `needs` names the schemas, verbs, properties and catalogue rows the
answer rests on. The runner reads canon read-only, checks each active question's needs, runs its function, and returns one verdict:

    answers                          the function ran, with its rows (none is a result too)
    cannot answer: missing type      a needed schema is not one canon holds, under its own label or by subtype
    cannot answer: missing verb      a needed verb is not an active row in the vocabulary
    cannot answer: missing property  a needed column is a header of no canon file the runner reads
    cannot answer: missing source    a needed catalogue row is absent, uncatalogued, dropped or closed
    cannot answer: not yet hydrated  the model can hold the answer and canon does not hold it yet

"Answers wrongly" is a person's call after review, written in the file's `notes`. Code never sets it.

    run(investigation, canon_dir=, vocab=, catalogue=, questions_dir=, functions=)  -> [Verdict]
    render(verdicts, fmt="text" | "md")                                              -> str
    shared_holder(ctx, q, since=None)   the generic query: a person who holds vehicles in two different sets
    shared_organization(ctx, q)         the same query with an organization as the holder

A query function takes (ctx, question row) and returns a Verdict through `answers(...)` or `cannot(...)`. The runner
looks a query up in the functions mapping it is given, then in wt/questions/<investigation>.py, then among the generic
queries here.
"""
from __future__ import annotations

import csv
import importlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from wt import paths
from wt.ftm_export.model_spec import SUBTYPE_SCHEMAS

QUESTIONS_DIR = paths.INPUTS / "questions"
VOCAB = paths.INPUTS / "vocab" / "relationship_canonical.csv"
CATALOGUE = paths.ROOT / "docs" / "sources" / "data_catalogue.csv"

SCHEMAS = ("Organization", "Security", "Person", "Position", "Event")   # canon's five (PROJECT_INSTRUCTIONS)
# FtM schemas canon stores in the Security bucket by an exact subtype_legacy: the projector's
# own map, so a `schema:License` need is a type canon holds and the two cannot drift.
STORED_SCHEMAS = {schema: ("Security", subtype) for subtype, schema in SUBTYPE_SCHEMAS.items()}
QUESTION_COLUMNS = ("id", "question", "source", "query", "needs", "status", "notes")
SET_COLUMNS = ("set", "node_id", "name", "status", "notes")
# a `lead` member is held in canon but its tie to the set's named company is weaker than an ownership, control,
# management or formation link; a hit through it is reported apart and never counted
SET_STATUSES = ("held", "not held", "lead")
STATUSES = ("active", "retired")
NEED_KINDS = ("schema", "verb", "property", "catalogue")
VERDICT_KINDS = ("answers", "cannot answer", "retired")
REASONS = ("missing type", "missing verb", "missing property", "missing source", "not yet hydrated")
GONE = ("dropped", "closed")                                             # catalogue statuses that are no source
UNCATALOGUED = "?"


# --------------------------------------------------------------------------- #
# file formats
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Need:
    kind: str       # schema | verb | property | catalogue
    value: str      # a schema name, a verb, a canon column, a catalogue id ("?<slug>" when no catalogue row exists)
    label: str      # the link kind, property or source in words; a labelled verb or property is what the question
                    # turns on

    @property
    def word(self) -> str:
        return self.label or self.value


def parse_needs(text: str) -> list:
    """`kind:value[=label]` items separated by semicolons."""
    out = []
    for part in (text or "").split(";"):
        part = part.strip()
        if not part:
            continue
        kind, sep, rest = part.partition(":")
        kind = kind.strip()
        if not sep or kind not in NEED_KINDS:
            raise ValueError(f"unknown need kind in {part!r}: use one of {', '.join(NEED_KINDS)}")
        value, _, label = rest.partition("=")
        if not value.strip():
            raise ValueError(f"empty need value in {part!r}")
        out.append(Need(kind, value.strip(), label.strip()))
    return out


def _read_csv(path: Path) -> list:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _header(path: Path) -> list:
    with open(path, encoding="utf-8", newline="") as f:
        return next(csv.reader(f), [])


def load_questions(path: Path) -> list:
    path = Path(path)
    if tuple(_header(path)) != QUESTION_COLUMNS:
        raise ValueError(f"{path}: columns must be {','.join(QUESTION_COLUMNS)}")
    rows = _read_csv(path)
    seen = set()
    for r in rows:
        if r["id"] in seen:
            raise ValueError(f"{path}: duplicate id {r['id']}")
        seen.add(r["id"])
        if r["status"] not in STATUSES:
            raise ValueError(f"{path}: {r['id']} status {r['status']!r} is not one of {', '.join(STATUSES)}")
        if r["status"] == "retired" and not r["notes"].strip():
            raise ValueError(f"{path}: {r['id']} is retired and its notes give no reason")
        parse_needs(r["needs"])
    return rows


def load_sets(path: Path) -> list:
    path = Path(path)
    if tuple(_header(path)) != SET_COLUMNS:
        raise ValueError(f"{path}: columns must be {','.join(SET_COLUMNS)}")
    rows = _read_csv(path)
    for r in rows:
        if None in r:
            raise ValueError(f"{path}: {r['name']} has more fields than columns; quote a value that holds a comma")
        if r["status"] not in SET_STATUSES:
            raise ValueError(f"{path}: {r['name']} status {r['status']!r} is not one of {', '.join(SET_STATUSES)}")
        if r["status"] in ("held", "lead") and not r["node_id"].strip():
            raise ValueError(f"{path}: {r['name']} is {r['status']} and names no node_id")
    return rows


def load_active_verbs(path: Path) -> set:
    return {r["pref_label"] for r in _read_csv(path) if r.get("status") == "active"}


def load_catalogue(path: Path) -> dict:
    return {r["id"]: r.get("status", "") for r in _read_csv(path)}


# --------------------------------------------------------------------------- #
# canon, read-only
# --------------------------------------------------------------------------- #
@dataclass
class Canon:
    nodes: dict
    edges: list
    documents: dict
    deals: list = field(default_factory=list)
    columns: dict = field(default_factory=dict)     # canon file name -> its header, for every file read

    @classmethod
    def from_dir(cls, d=None):
        d = Path(d) if d else paths.DATA
        columns = {}

        def read(path):
            if not path.exists():
                return []
            columns[path.name] = _header(path)
            return _read_csv(path)

        for required in (paths.NODES.name, paths.EDGES.name):      # leaf, documents and deals are optional
            if not (d / required).exists():
                raise FileNotFoundError(d / required)
        nodes = {r["id"]: r for r in read(d / paths.NODES.name)}
        edges = read(d / paths.EDGES.name) + read(d / paths.EDGES_LEAF.name)
        documents = {r["id"]: r for r in read(d / paths.DOCUMENTS.name)}
        deals = read(d / paths.DEALS.name)
        return cls(nodes, edges, documents, deals, columns)

    def has_column(self, column: str) -> bool:
        return any(column in h for h in self.columns.values())

    def fills(self, column: str) -> bool:
        """Whether any canon row holds a non-blank value in `column`."""
        rows = (*self.nodes.values(), *self.edges, *self.documents.values(), *self.deals)
        return any((r.get(column) or "").strip() for r in rows)

    def carries(self, verb: str) -> bool:
        return any(e.get("relationship_canonical") == verb for e in self.edges)

    def name(self, nid: str) -> str:
        return self.nodes.get(nid, {}).get("name", "")

    def schema(self, nid: str) -> str:
        return self.nodes.get(nid, {}).get("schema", "")

    def stored_as(self, ftm_schema: str) -> list:
        """The ids of nodes canon stores as `ftm_schema` under a storage label by subtype (STORED_SCHEMAS), sorted."""
        label, subtype = STORED_SCHEMAS[ftm_schema]
        return sorted(i for i, r in self.nodes.items()
                      if r.get("schema") == label and (r.get("subtype_legacy") or "").strip().lower() == subtype)


@dataclass
class Context:
    canon: Canon
    active_verbs: set
    catalogue: dict
    sets: list = field(default_factory=list)

    @classmethod
    def build(cls, canon_dir=None, vocab=None, catalogue=None, sets_path=None):
        sets = load_sets(sets_path) if sets_path and Path(sets_path).exists() else []
        return cls(Canon.from_dir(canon_dir), load_active_verbs(vocab or VOCAB), load_catalogue(catalogue or CATALOGUE),
                   sets)


# --------------------------------------------------------------------------- #
# verdicts
# --------------------------------------------------------------------------- #
@dataclass
class Verdict:
    qid: str
    kind: str                       # one of VERDICT_KINDS
    reason: str = ""                # "<one of REASONS> (<word>)" on cannot answer
    detail: str = ""
    rows: list = field(default_factory=list)
    columns: tuple = ()

    def head(self) -> str:
        if self.kind == "answers":
            verdict = f"answers: {len(self.rows)} row{'' if len(self.rows) == 1 else 's'}"
        elif self.kind == "cannot answer":
            verdict = f"cannot answer: {self.reason}"
        else:
            verdict = "retired"
        return verdict


def answers(rows, columns, detail="") -> Verdict:
    return Verdict("", "answers", "", detail, list(rows), tuple(columns))


def cannot(reason: str, word: str, detail="") -> Verdict:
    if reason not in REASONS:
        raise ValueError(f"reason {reason!r} is not one of {', '.join(REASONS)}")
    return Verdict("", "cannot answer", f"{reason} ({word})", detail)


def check_needs(needs, ctx: Context):
    """The first gap in the order type, verb, property, source, hydration; None when every need is met. Hydration
    checks the labelled verbs, then the labelled properties."""
    for n in needs:
        if n.kind == "schema" and n.value not in SCHEMAS and n.value not in STORED_SCHEMAS:
            return cannot("missing type", n.word, f"{n.value} is not one of canon's schemas ({', '.join(SCHEMAS)}) "
                          f"and not stored under one by subtype ({', '.join(sorted(STORED_SCHEMAS))})")
    for n in needs:
        if n.kind == "verb" and n.value not in ctx.active_verbs:
            return cannot("missing verb", n.word, f"{n.value} is not an active row in the vocabulary")
    for n in needs:
        if n.kind == "property" and not ctx.canon.has_column(n.value):
            return cannot("missing property", n.word, f"{n.value} is a column of no canon file the runner reads "
                          f"({', '.join(sorted(ctx.canon.columns))})")
    for n in needs:
        if n.kind != "catalogue":
            continue
        if n.value.startswith(UNCATALOGUED):
            return cannot("missing source", n.word, f"no catalogue row ({n.value[1:]})")
        if n.value not in ctx.catalogue:
            return cannot("missing source", n.word, f"{n.value} is not in the catalogue")
        if ctx.catalogue[n.value] in GONE:
            return cannot("missing source", n.word, f"{n.value} is {ctx.catalogue[n.value]} in the catalogue")
    for n in needs:
        if n.kind == "verb" and n.label and not ctx.canon.carries(n.value):
            return cannot("not yet hydrated", n.word, f"no canon edge carries {n.value}")
    for n in needs:
        if n.kind == "property" and n.label and not ctx.canon.fills(n.value):
            return cannot("not yet hydrated", n.word, f"no canon row fills {n.value}")
    return None


def _resolve(investigation: str, query: str, functions):
    if functions is not None and query in functions:
        return functions[query]
    if functions is None:
        mod = investigation.replace("-", "_")
        try:
            m = importlib.import_module(f"wt.questions.{mod}")
        except ModuleNotFoundError:
            m = None
        if m is not None and callable(getattr(m, query, None)):
            return getattr(m, query)
    if query in GENERIC:
        return GENERIC[query]
    raise ValueError(f"query {query!r} names no function for investigation {investigation!r}")


def verdict_for(q: dict, ctx: Context, functions=None, investigation="") -> Verdict:
    if q["status"] == "retired":
        v = Verdict(q["id"], "retired", "", q["notes"])
        return v
    fn = _resolve(investigation, q["query"], functions)
    v = check_needs(parse_needs(q["needs"]), ctx) or fn(ctx, q)
    v.qid = q["id"]
    return v


def run(investigation, *, canon_dir=None, vocab=None, catalogue=None, questions_dir=None, functions=None) -> list:
    qdir = Path(questions_dir) if questions_dir else QUESTIONS_DIR
    questions = load_questions(qdir / f"{investigation}.csv")
    for q in questions:                      # a file error stops the run before any canon is read
        if q["status"] == "active":
            _resolve(investigation, q["query"], functions)
    ctx = Context.build(canon_dir, vocab, catalogue, qdir / f"{investigation}-sets.csv")
    return [verdict_for(q, ctx, functions, investigation) for q in questions]


# --------------------------------------------------------------------------- #
# dates
# --------------------------------------------------------------------------- #
_ISO = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")
_US = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def date_key(s: str, end=False):
    """An ISO date string for comparison, or None. A partial end date pads to the end of its period."""
    s = (s or "").strip()
    m = _US.match(s)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = _ISO.match(s)
    if not m:
        return None
    y, mo, d = m.groups()
    return f"{y}-{mo or ('12' if end else '01')}-{d or ('31' if end else '01')}"


# --------------------------------------------------------------------------- #
# generic queries
# --------------------------------------------------------------------------- #
SHARED_HOLDER_COLUMNS = ("holder", "holder_name", "set", "vehicle", "vehicle_name", "verb", "edge_id", "role", "tier")


def shared_holder(ctx: Context, q: dict, since=None, holder_schema="Person") -> Verdict:
    """A `holder_schema` node that holds, by any verb in the question's needs, two vehicles that sit in different sets
    of the investigation's sets file. The holder is the edge's source and the vehicle its target. With `since`, a
    position whose end date falls before it is left out; an open or unread end date stays in.

    A `lead` member counts for nothing: a holder who reaches a second set only through one is no shared holder, and
    the detail names that hit apart, with its edges, as not counted.

    A verb whose label is the name of a set counts only into that set (`verb:DONATED_TO=campaign`), so a question
    about one tie into one set and another tie into a second set is not met by either tie into any two sets."""
    verbs = {n.value for n in parse_needs(q["needs"]) if n.kind == "verb"}
    names = {s["set"] for s in ctx.sets}
    into = {}
    for n in parse_needs(q["needs"]):
        if n.kind == "verb" and n.label in names:
            into.setdefault(n.value, set()).add(n.label)
    member, lead, ghosts, empty = {}, {}, [], []
    by_set = {}
    for s in ctx.sets:
        by_set.setdefault(s["set"], [])
        if s["status"] in ("held", "lead") and s["node_id"] not in ctx.canon.nodes:
            ghosts.append(s["node_id"])
        elif s["status"] == "held":
            member[s["node_id"]] = s["set"]
            by_set[s["set"]].append(s["node_id"])
        elif s["status"] == "lead":
            lead[s["node_id"]] = s["set"]
    empty = sorted(k for k, v in by_set.items() if not v)
    held_sets = sorted(k for k, v in by_set.items() if v)
    note = []
    if empty:
        note.append(f"sets with no held vehicle: {', '.join(empty)}")
    if ghosts:
        note.append(f"listed held or lead and absent from canon: {', '.join(sorted(ghosts))}")
    if len(held_sets) < 2:
        return cannot("not yet hydrated", "sets", "; ".join(note + [f"fewer than two sets hold a vehicle ({held_sets})"]))
    floor = date_key(since) if since else None
    positions = {}
    reach = {**lead, **member}
    for e in ctx.canon.edges:
        if e.get("relationship_canonical") not in verbs or e.get("target") not in reach:
            continue
        if ctx.canon.schema(e.get("source", "")) != holder_schema:
            continue
        if e["relationship_canonical"] in into and reach[e["target"]] not in into[e["relationship_canonical"]]:
            continue
        end = date_key(e.get("endDate", ""), end=True)
        if floor and end and end < floor:
            continue
        positions.setdefault(e["source"], []).append(e)
    rows, lead_hits = [], []
    for holder, all_es in sorted(positions.items()):
        es = [e for e in all_es if e["target"] in member]
        if len({member[e["target"]] for e in es}) < 2 or len({e["target"] for e in es}) < 2:
            if len({reach[e["target"]] for e in all_es}) >= 2 and len({e["target"] for e in all_es}) >= 2:
                lead_hits.append(f"{holder} (" + ", ".join(
                    f"{reach[e['target']]} {e['target']}{' lead' if e['target'] in lead else ''} {e['edge_id']}"
                    for e in sorted(all_es, key=lambda x: (reach[x["target"]], x["target"], x["edge_id"]))) + ")")
            continue
        for e in sorted(es, key=lambda x: (member[x["target"]], x["target"], x["edge_id"])):
            rows.append({"holder": holder, "holder_name": ctx.canon.name(holder), "set": member[e["target"]],
                         "vehicle": e["target"], "vehicle_name": ctx.canon.name(e["target"]),
                         "verb": e["relationship_canonical"], "edge_id": e["edge_id"], "role": e.get("role", ""),
                         "tier": e.get("tier", "")})
    n = len({r["holder"] for r in rows})
    head = f"{n} holder{'' if n == 1 else 's'} across sets {', '.join(held_sets)}" + (f" since {since}" if since else "")
    if lead_hits:
        note.append("through lead members, not counted: " + "; ".join(lead_hits))
    return answers(rows, SHARED_HOLDER_COLUMNS, "; ".join([head] + note))


def shared_organization(ctx: Context, q: dict) -> Verdict:
    """`shared_holder` with an organization as the holder: one company node that is the source of an edge into two
    different sets. Two nodes that share a name are two holders, so a name match alone returns nothing. A verb
    labelled with a set's name counts only into that set, as in `shared_holder`."""
    return shared_holder(ctx, q, holder_schema="Organization")


GENERIC = {"shared_holder": shared_holder, "shared_organization": shared_organization}


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #
def render(verdicts, fmt="text") -> str:
    if fmt == "md":
        out = ["| id | verdict | detail |", "|---|---|---|"]
        for v in verdicts:
            detail = v.detail.replace("|", "/")
            if v.kind == "answers" and v.rows:
                detail += "; rows: " + "; ".join(
                    " ".join(str(r.get(c, "")) for c in ("holder", "set", "vehicle", "verb", "edge_id") if c in r)
                    or str(r) for r in v.rows)
            out.append(f"| {v.qid} | {v.head()} | {detail} |")
        return "\n".join(out) + "\n"
    out = []
    for v in verdicts:
        out.append(f"{v.qid}  {v.head()}" + (f"  [{v.detail}]" if v.detail else ""))
        for r in v.rows:
            out.append("    " + "  ".join(f"{c}={r.get(c, '')}" for c in v.columns))
    return "\n".join(out) + "\n"
