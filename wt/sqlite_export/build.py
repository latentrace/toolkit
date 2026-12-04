"""CSV -> SQLite projection of canon. Rebuild IS the sync model: the CSVs
are canonical, work/canon.db is a disposable projection, and at this scale a full
rebuild is a second, so there is no incremental path to get wrong.

    python3 -m wt.sqlite_export.build                      # live canon -> work/canon.db, reconcile, schema
    python3 -m wt.sqlite_export.build --out work/x.db     # a throwaway path (dry runs never touch the live file)
    python3 -m wt.sqlite_export.build --canon <dir>       # a fixture canon in CanonSource.from_dir shape
    python3 -m wt.sqlite_export.build --probe <id>        # known-answer probe; a miss exits 3 (the zero is void)

What the file holds: one table per CSV, every column TEXT, column names the header
verbatim (quoted, so Q, R, F, C and `type` survive); indexes on the id, endpoint,
verb, schema and tier columns; `edge_sources`, the source_ids lists exploded one
row per (edge, S-id, layer) so a citation is a join; `node_aliases`, the alias
lists exploded; three FTS5 tables over names and notes; `dated_facts`, one row per
dated cell (an edge's start and end, a node's own date, a deal's date) read to one
sortable day with its grain, the unread ones kept, and `node_timeline`, the view that
gives each fact to both of its endpoints; `name_keys`, one row per reading of each
node name, node alias and document name from the one fold (wt.sources._base.fold), so
a name typed in ASCII meets one written with a mark, a dash, an apostrophe or another
script (below); `build_log`, one row per
CSV with its SHA-256 and row count, so a query result can be tied to the exact
canon bytes it was run on.

Matching a name in raw SQL is brittle even though storage is exact: this SQLite has no
ICU, so LIKE, lower() and upper() fold ASCII only, and `name = 'Ashgrove-Kiln LLC'` misses
a name written with an en dash. Every handle `connect_ro` returns carries `fold(text)`,
the one fold's primary reading of the text (NULL for NULL), so the lookup is

    SELECT id FROM name_keys WHERE tbl = 'nodes' AND reading = fold('Skerrowmere Terminals')
    SELECT id FROM name_keys WHERE reading LIKE '%' || fold('Lindqvist') || '%'

and a term typed in the name's own script reads the same way. `name_keys` stores every
reading of the NAME but `fold()` gives the TERM one, so a term in another script whose
primary reading is not the stored one (Cyrillic x is kh by default and h in an
alternate table) needs `folds(text)`, the JSON array of every reading the fold gives it,
the set `search` queries:

    SELECT id FROM name_keys WHERE reading IN (SELECT value FROM json_each(folds(?)))

(the plan still searches ix_name_keys_reading). `raw_name_match` is the one
test for SQL that still matches a name raw: the MCP server notes it and the screens
registry refuses it.

Readers open it through `connect_ro` (a `mode=ro` URI): the model side of any
query job cannot write the projection, and canon is never written outside the
gate in any case. Exit codes: 0 built and reconciled;
2 a table's row count differs from its CSV's data rows (do not read it); 3 the
probe missed. Stdlib only, so it runs under `py -3.13` on a local machine unchanged.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from wt import paths
from wt.sources._base.fold import fold, variants
from wt.sqlite_export import dates

LIVE = {
    "nodes": paths.NODES,
    "edges_core": paths.EDGES,
    "edges_leaf": paths.EDGES_LEAF,
    "documents": paths.DOCUMENTS,
    "deals": paths.DEALS,
}
INDEX_COLS = {
    "nodes": ("id", "schema", "tier", "status", "canonical_node_id", "leiCode", "cikCode"),
    "edges_core": ("edge_id", "source", "target", "relationship_canonical", "tier", "status"),
    "edges_leaf": ("edge_id", "source", "target", "relationship_canonical", "tier", "status"),
    "documents": ("id", "doc_type", "tier", "date"),
    "deals": ("id", "deal_type", "tier", "date"),
    "lead_ledger": ("lead_id", "action", "actor", "review_state"),
    "screen_runs": ("screen",),
}
# (fts table, source table, indexed columns, unindexed key column)
FTS = (
    ("nodes_fts", "nodes", ("name", "alias", "notes"), "id"),
    ("documents_fts", "documents", ("name", "notes"), "id"),
    ("edges_fts", "edges_core", ("notes",), "edge_id"),
)
# fts table -> the name columns also indexed in a last column, `folded`, read to Latin by the one
# fold (wt.sources._base.fold). FTS5's tokenizer strips accents and nothing else: it
# keeps a dotless i, and a Cyrillic name shares no token with its Latin spelling, so a search in
# one script returned a zero for a name held in another. `search` queries through the same fold.
FOLDED = {"nodes_fts": ("name", "alias"), "documents_fts": ("name",)}
DEFAULT_OUT = paths.WORK / "canon.db"
# The desk's committed ledgers, loaded beside canon when they exist so the last fifteen
# dispositions and the per-actor overturn rate are one query away.
# They are inputs, not canon: never reconciled as canon, and absent from a fixture build
# unless a test hands in its own inputs directory.
EXTRAS = {
    "lead_ledger": ("leads", "lead_ledger.csv"),
    "screens": ("screens", "screens.csv"),
    "screen_runs": ("screens", "runs.csv"),
}


def extras(inputs_dir) -> dict:
    """Table name -> ledger CSV path, for the ledgers present under inputs_dir."""
    if inputs_dir is None:
        return {}
    d = Path(inputs_dir)
    return {t: d / sub / name for t, (sub, name) in EXTRAS.items() if (d / sub / name).is_file()}


def sources(canon_dir=None) -> dict:
    """Table name -> CSV path. Live canon by default; a directory in the
    CanonSource.from_dir shape (nodes.csv, edges_core.csv, ...) for fixtures."""
    if canon_dir is None:
        return dict(LIVE)
    d = Path(canon_dir)
    return {t: d / f"{t}.csv" for t in LIVE}


def split_semi(s) -> list:
    return [t.strip() for t in str(s or "").split(";") if t.strip()]


def split_pipe(s) -> list:
    return [t.strip() for t in str(s or "").split("|") if t.strip()]


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _read(path: Path):
    with open(path, encoding="utf-8", newline="") as f:
        r = csv.reader(f)
        header = next(r)
        rows = [row + [""] * (len(header) - len(row)) for row in r]
    if len(set(header)) != len(header):
        raise ValueError(f"{path.name}: duplicate column names in header")
    return header, rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_table(con, table, header, rows):
    cols = ", ".join(f"{_q(c)} TEXT" for c in header)
    con.execute(f"CREATE TABLE {_q(table)} ({cols})")
    marks = ", ".join("?" * len(header))
    con.executemany(f"INSERT INTO {_q(table)} VALUES ({marks})", rows)
    for c in INDEX_COLS.get(table, ()):
        if c in header:
            con.execute(f"CREATE INDEX {_q(f'ix_{table}_{c}')} ON {_q(table)} ({_q(c)})")


def _derived(con, tables):
    con.execute("CREATE TABLE edge_sources (edge_id TEXT, source_id TEXT, layer TEXT)")
    for table, layer in (("edges_core", "core"), ("edges_leaf", "leaf")):
        header, rows = tables[table]
        if "source_ids" not in header or "edge_id" not in header:
            continue
        ei, si = header.index("edge_id"), header.index("source_ids")
        con.executemany("INSERT INTO edge_sources VALUES (?, ?, ?)",
                        [(r[ei], s, layer) for r in rows for s in split_semi(r[si])])
    con.execute("CREATE INDEX ix_edge_sources_edge ON edge_sources (edge_id)")
    con.execute("CREATE INDEX ix_edge_sources_source ON edge_sources (source_id)")
    con.execute("CREATE TABLE node_aliases (id TEXT, alias TEXT)")
    header, rows = tables["nodes"]
    if "alias" in header and "id" in header:
        ii, ai = header.index("id"), header.index("alias")
        con.executemany("INSERT INTO node_aliases VALUES (?, ?)",
                        [(r[ii], a) for r in rows for a in split_pipe(r[ai])])
    con.execute("CREATE INDEX ix_node_aliases_id ON node_aliases (id)")


DATED_COLS = ("fact_id", "day", "grain", "raw", "kind", "verb", "subject_id", "object_id",
              "ref_table", "ref_id", "tier", "source_ids")


def _dated(con, tables):
    """`dated_facts`: one row per dated cell in canon, and `node_timeline` over it.

    An edge's startDate and endDate are the kinds `start` and `end`, with the edge's verb and both
    endpoints; a node's incorporationDate is `node_date` (the verb reads EVENT_DATE on an Event
    node, where canon keeps the event's own date in that column, and INCORPORATED elsewhere); a
    deal's date is `deal_date`. `day` is the date as one sortable YYYY-MM-DD and `grain` says how
    much of it canon wrote (day, month, year), so a year never reads as January 1; a date the
    reader cannot parse keeps its row with grain `unread` and an empty day. A document's date is
    the record's date and is reached through `edge_sources`, so it has no row here."""
    con.execute("CREATE TABLE dated_facts (%s)" % ", ".join(f"{c} TEXT" for c in DATED_COLS))
    out = []

    def add(table, ref_id, kind, raw, verb, subject, obj, tier, source_ids):
        got = dates.parse(raw)
        if got is not None:
            out.append((f"{table}:{ref_id}:{kind}", got[0], got[1], raw, kind, verb, subject, obj,
                        table, ref_id, tier, source_ids))

    for table in ("edges_core", "edges_leaf"):
        header, rows = tables[table]
        at = {c: i for i, c in enumerate(header)}
        if "edge_id" not in at:
            continue

        def cell(r, c):
            return r[at[c]] if c in at else ""
        for kind, col in (("start", "startDate"), ("end", "endDate")):
            if col not in at:
                continue
            for r in rows:
                add(table, r[at["edge_id"]], kind, r[at[col]], cell(r, "relationship_canonical"),
                    cell(r, "source"), cell(r, "target"), cell(r, "tier"), cell(r, "source_ids"))
    header, rows = tables["nodes"]
    at = {c: i for i, c in enumerate(header)}
    if "id" in at and "incorporationDate" in at:
        for r in rows:
            verb = "EVENT_DATE" if "schema" in at and r[at["schema"]] == "Event" else "INCORPORATED"
            add("nodes", r[at["id"]], "node_date", r[at["incorporationDate"]], verb, r[at["id"]], "",
                r[at["tier"]] if "tier" in at else "", "")
    header, rows = tables["deals"]
    at = {c: i for i, c in enumerate(header)}
    if "id" in at and "date" in at:
        for r in rows:
            add("deals", r[at["id"]], "deal_date", r[at["date"]], "DEAL", r[at["id"]], "",
                r[at["tier"]] if "tier" in at else "", "")
    con.executemany("INSERT INTO dated_facts VALUES (%s)" % ", ".join("?" * len(DATED_COLS)), out)
    for c in ("day", "subject_id", "object_id", "verb", "ref_id"):
        con.execute(f"CREATE INDEX ix_dated_facts_{c} ON dated_facts ({c})")
    rest = ", ".join(c for c in DATED_COLS if c not in ("subject_id", "object_id"))
    con.execute(
        "CREATE VIEW node_timeline AS "
        f"SELECT subject_id AS node_id, object_id AS other_id, 'subject' AS side, {rest} "
        "FROM dated_facts WHERE subject_id <> '' "
        "UNION ALL "
        f"SELECT object_id AS node_id, subject_id AS other_id, 'object' AS side, {rest} "
        "FROM dated_facts WHERE object_id <> ''")


def dated_summary(con) -> dict:
    """How many dated facts the projection holds and how many of their dates it could not read."""
    facts, unread = con.execute(
        "SELECT count(*), coalesce(sum(grain = 'unread'), 0) FROM dated_facts").fetchone()
    return {"facts": facts, "unread": unread}


def _readings(values) -> str:
    """Every Latin reading of the given cells, once each, as one searchable string."""
    out = []
    for value in values:
        for reading in variants(value or ""):
            if reading and reading not in out:
                out.append(reading)
    return " ".join(out)


def _key(reading) -> str:
    """A reading as a lookup key: outer whitespace dropped and each run of whitespace one space. The FTS
    tokenizer and fold_query's quoted phrase already ignore both, so `reading = fold(term)` holds for a
    name stored with a doubled or no-break space exactly where `search` finds it."""
    return " ".join(reading.split())


def primary_reading(text) -> str:
    """The key of the reading a term is looked up by: the fold's default reading of the whole text, which is
    the first of the readings fold_query searches (the alternates are stored on the name's side, in
    `name_keys`). "" when the text holds nothing the fold keeps."""
    return _key(fold(text or ""))


def term_readings(text) -> list:
    """Every reading a term is looked up by: each of the readings fold_query ORs (the fold's default reading
    first, then the alternates), as lookup keys, once each. [] when the fold keeps nothing. A term in another
    script can need more than the primary reading: Cyrillic x is kh by default and h in an alternate table, so
    a Latin "Holding" is met only by the second."""
    return [k for k in dict.fromkeys(_key(r) for r in variants(text or "")) if k]


def _text_of(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _sql_fold(value):
    """`fold(text)` in SQL: primary_reading, with NULL kept as NULL and any other type read as its text."""
    return None if value is None else primary_reading(_text_of(value))


def _sql_folds(value):
    """`folds(text)` in SQL: term_readings as a JSON array in a string, primary reading first, `[]` for nothing
    to read and NULL for NULL, so `reading IN (SELECT value FROM json_each(folds(?)))` meets the name under any
    reading of the term."""
    if value is None:
        return None
    return json.dumps(term_readings(_text_of(value)), ensure_ascii=False, separators=(",", ":"))


def register_functions(con):
    """Give a handle the projection's SQL functions: `fold(text)`, the primary reading, and `folds(text)`, every
    reading as a JSON array. Both are flagged deterministic so SQLite may use them as constants in an index
    lookup and in an index expression. connect_ro calls this, so every reader of the projection has them; a plain
    sqlite3.connect does not."""
    con.create_function("fold", 1, _sql_fold, deterministic=True)
    con.create_function("folds", 1, _sql_folds, deterministic=True)
    return con


def _fts(con, tables):
    for fts, src, cols, key in FTS:
        header, rows = tables[src]
        cols = tuple(c for c in cols if c in header)
        if not cols or key not in header:
            continue
        fold_cols = tuple(c for c in FOLDED.get(fts, ()) if c in cols)
        spec = ", ".join(_q(c) for c in cols) + f", {_q(key)} UNINDEXED"
        if not fold_cols:
            con.execute(f"CREATE VIRTUAL TABLE {_q(fts)} USING fts5({spec})")
            sel = ", ".join(_q(c) for c in cols + (key,))
            con.execute(f"INSERT INTO {_q(fts)} ({sel}) SELECT {sel} FROM {_q(src)}")
            continue
        con.execute(f"CREATE VIRTUAL TABLE {_q(fts)} USING fts5({spec}, folded)")
        take = [header.index(c) for c in cols + (key,)]
        fold_at = [header.index(c) for c in fold_cols]
        marks = ", ".join("?" * (len(take) + 1))
        con.executemany(f"INSERT INTO {_q(fts)} VALUES ({marks})",
                        [[r[i] for i in take] + [_readings(r[i] for i in fold_at)] for r in rows])


def _name_keys(con, tables):
    """`name_keys` (B10): one row per reading of each node name (kind `name`), each node alias (kind
    `alias`, the split `node_aliases` uses) and each document name, as (tbl, id, kind, name, reading).
    `name` is the cell as stored and `reading` is one of the readings the one fold gives for it, the same
    set `_readings` feeds the FTS `folded` column, each as a lookup key and once per cell. An empty cell
    or a reading with nothing in it leaves no row. Matching is `reading = fold(<term>)`."""
    con.execute("CREATE TABLE name_keys (tbl TEXT, id TEXT, kind TEXT, name TEXT, reading TEXT)")
    out = []

    def add(tbl, ident, kind, text):
        for key in term_readings(text):
            out.append((tbl, ident, kind, text, key))

    header, rows = tables["nodes"]
    if "id" in header and "name" in header:
        ii, ni = header.index("id"), header.index("name")
        ai = header.index("alias") if "alias" in header else None
        for r in rows:
            add("nodes", r[ii], "name", r[ni])
            if ai is not None:
                for alias in split_pipe(r[ai]):
                    add("nodes", r[ii], "alias", alias)
    header, rows = tables["documents"]
    if "id" in header and "name" in header:
        ii, ni = header.index("id"), header.index("name")
        for r in rows:
            add("documents", r[ii], "name", r[ni])
    con.executemany("INSERT INTO name_keys VALUES (?, ?, ?, ?, ?)", dict.fromkeys(out))
    # reading first, then tbl: a lookup that also says tbl = 'nodes' stays on this index (with reading
    # alone the planner took ix_name_keys_id and scanned every node name, about a millisecond a lookup)
    con.execute("CREATE INDEX ix_name_keys_reading ON name_keys (reading, tbl)")
    con.execute("CREATE INDEX ix_name_keys_id ON name_keys (tbl, id)")


def name_keys_summary(con) -> dict:
    """How many readings `name_keys` holds and how many name cells (names, aliases, document names) they read."""
    readings = con.execute("SELECT count(*) FROM name_keys").fetchone()[0]
    names = con.execute("SELECT count(*) FROM (SELECT DISTINCT tbl, id, kind, name FROM name_keys)").fetchone()[0]
    return {"readings": readings, "names": names}


def build(out_path=DEFAULT_OUT, canon_dir=None, inputs_dir=None) -> list:
    """Write the projection to out_path (atomically, via a .tmp sibling). Returns the
    build_log rows: (table, source_file, sha256, rows, built_at). A live build (no canon_dir)
    also loads the desk ledgers under inputs/ (EXTRAS); a fixture build loads only the ledgers
    under an inputs_dir handed in explicitly."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    srcs = sources(canon_dir)
    if canon_dir is None and inputs_dir is None:
        inputs_dir = paths.INPUTS
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    con = sqlite3.connect(tmp)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    tables, log = {}, []
    for table, path in srcs.items():
        header, rows = _read(path)
        tables[table] = (header, rows)
        _load_table(con, table, header, rows)
        log.append((table, path.name, _sha256(path), len(rows), built_at))
    _derived(con, tables)
    _dated(con, tables)
    _fts(con, tables)
    _name_keys(con, tables)
    for table, path in extras(inputs_dir).items():
        header, rows = _read(path)
        _load_table(con, table, header, rows)
        log.append((table, path.name, _sha256(path), len(rows), built_at))
    con.execute('CREATE TABLE build_log ("table" TEXT, source_file TEXT, sha256 TEXT, '
                "rows INTEGER, built_at TEXT)")
    con.executemany("INSERT INTO build_log VALUES (?, ?, ?, ?, ?)", log)
    con.commit()
    con.close()
    os.replace(tmp, out_path)
    return log


def connect_ro(path) -> sqlite3.Connection:
    """A read-only handle: the one every reader (a subagent, a tool, Datasette's
    --immutable flag is the same idea) uses. A write raises OperationalError. The handle carries
    `fold(text)` (register_functions), so every reader can match a name through `name_keys`."""
    return register_functions(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True))


def reconcile(con, srcs) -> list:
    """Table row counts against CSV data-row counts. [] means the projection says
    exactly what the CSVs say; anything else is a list of (table, db_rows, csv_rows)."""
    bad = []
    for table, path in srcs.items():
        n_db = con.execute(f"SELECT count(*) FROM {_q(table)}").fetchone()[0]
        n_csv = len(_read(path)[1])
        if n_db != n_csv:
            bad.append((table, n_db, n_csv))
    return bad


def cell_mismatches(con, srcs, limit=20) -> list:
    """Every canon cell in the projection against the same cell in its CSV, compared as text and
    as UTF-8 bytes. [] means no character changed on the way in: no normalization, no trimmed
    space, no number where an identifier's leading zero was. Otherwise up to `limit` entries of
    (table, CSV record number with the header as 1, column). A row-count reconcile cannot see
    any of this."""
    bad = []
    for table, path in srcs.items():
        header, rows = _read(path)
        stored = con.execute(f"SELECT * FROM {_q(table)} ORDER BY rowid")
        for line, (want, got) in enumerate(zip(rows, stored), start=2):
            if list(got) == want:
                continue
            for col, a, b in zip(header, want, got):
                if a != b or not isinstance(b, str) or a.encode("utf-8") != b.encode("utf-8"):
                    bad.append((table, line, col))
                    if len(bad) >= limit:
                        return bad
    return bad


def dangling_endpoints(con) -> dict:
    """Edges whose source or target is neither a node nor a deal, per layer.
    Reported, never dropped: a dangling endpoint is a canon defect to surface
    (the known debt is listed in PROJECT_INSTRUCTIONS, graph invariants)."""
    out = {}
    for table in ("edges_core", "edges_leaf"):
        out[table] = con.execute(
            f"SELECT count(*) FROM {_q(table)} e WHERE "
            "NOT EXISTS (SELECT 1 FROM nodes n WHERE n.id = e.source) AND "
            "NOT EXISTS (SELECT 1 FROM deals d WHERE d.id = e.source) OR "
            "NOT EXISTS (SELECT 1 FROM nodes n WHERE n.id = e.target) AND "
            "NOT EXISTS (SELECT 1 FROM deals d WHERE d.id = e.target)").fetchone()[0]
    return out


def probe(con, canon_id: str) -> bool:
    """Known-answer probe: is this id present in nodes, documents or deals?
    A cheap sweep over the projection is void until its planted probe hits."""
    for table in ("nodes", "documents", "deals"):
        if con.execute(f"SELECT 1 FROM {_q(table)} WHERE id = ? LIMIT 1", (canon_id,)).fetchone():
            return True
    return False


def fold_query(term: str) -> str:
    """The FTS5 query for a term in any script the fold reads: each Latin reading as a quoted
    phrase, joined by OR. The string is what was searched, so a zero can be stated exactly."""
    readings = [v for v in variants(term or "") if v.strip()]
    if not readings:
        raise ValueError("search term is empty")
    return " OR ".join('"%s"' % v.strip().replace('"', '""') for v in readings)


def search(con, term: str, table: str = "nodes") -> list:
    """Ids of the rows in `table` (nodes or documents) whose name, alias, notes or folded name
    hold the term, in whichever script either side is written. A hit is a candidate and never
    identity, and a zero is tested on a row that must be found before it is read as an absence.
    The readings are the fold's: Turkish ş is searched as s and as sh, so Şahin meets Shahin; an
    ASCII term is searched as written, so Skerrowmere does not."""
    fts = f"{table}_fts"
    if fts not in FOLDED:
        raise ValueError(f"search covers {sorted(t[:-4] for t in FOLDED)}, not {table!r}")
    return [r[0] for r in con.execute(
        f"SELECT id FROM {_q(fts)} WHERE {_q(fts)} MATCH ? ORDER BY rowid", (fold_query(term),))]


# A string literal or a comment, read first so a word inside either never counts as SQL: the literal's text is
# dropped (its quotes stay) and a comment becomes a space. One pass, so a "--" inside a literal is no comment.
_SQL_NOISE = re.compile(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", re.S)
# A name or alias column, bare, qualified (n.name) or quoted ("name", [name], `name`).
_NAME_COL = r"""(?:\w+\.)?["`\[]?(?:name|alias)\b["`\]]?"""
# SQL that matches a name column raw: the column compared with =, ==, LIKE, GLOB, IN or MATCH (NOT in front
# of the last four too; either side of an =, though not <= >= !=), wrapped in lower() or upper(), or a MATCH
# on an FTS table that holds names.
_RAW_NAME = re.compile("|".join((
    r"(?<![\w.])" + _NAME_COL + r"\s*(?:==?|\b(?:NOT\s+)?(?:LIKE|GLOB|MATCH|IN)\b)",
    r"(?<![<>!=])==?\s*" + _NAME_COL,
    r"\b(?:lower|upper)\s*\(\s*" + _NAME_COL,
    r"\b(?:%s)\b.*?\bMATCH\b" % "|".join(map(re.escape, FOLDED)),
)), re.I | re.S)


def raw_name_match(sql) -> bool:
    """True when the SQL matches a NAME column in raw SQL: `name` or `alias` compared with =, ==, LIKE, GLOB,
    IN or MATCH (or NOT LIKE, NOT GLOB, NOT IN), wrapped in lower() or upper(), or an FTS MATCH on the node or
    document names. Each of these is exact or ASCII-only in this SQLite (no ICU), so it meets no row whose name
    differs from the term by a mark, a dash, an apostrophe or a script. A match on any other column (source_id
    LIKE 'CL:%', id = 'O1') and a lookup through `name_keys` and `fold()` are not name matches. One definition
    for the MCP server's note and the screens registry's refusal."""
    body = _SQL_NOISE.sub(lambda m: "''" if m.group(0)[0] == "'" else " ", sql or "")
    return _RAW_NAME.search(body) is not None


def schema(con) -> dict:
    """table -> {"rows": n, "columns": [...]} for every table (FTS included) and view."""
    out = {}
    names = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
        "AND name NOT LIKE '%_fts_%' ORDER BY name")]
    for t in names:
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({_q(t)})")]
        n = con.execute(f"SELECT count(*) FROM {_q(t)}").fetchone()[0]
        out[t] = {"rows": n, "columns": cols}
    return out


def print_schema(con):
    for t, info in schema(con).items():
        print(f"{t}: {info['rows']} rows; {', '.join(info['columns'])}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--canon", help="a canon directory in CanonSource.from_dir shape "
                                    "(default: the live CSVs under data/)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="output path (default work/canon.db)")
    ap.add_argument("--probe", help="a canon id that must be found; a miss exits 3")
    ap.add_argument("--quiet", action="store_true", help="suppress the schema listing")
    ap.add_argument("--search", help="a name in any script the fold reads; prints the query and "
                                     "the node ids it hit")
    a = ap.parse_args(argv)
    out = Path(a.out)
    log = build(out, canon_dir=a.canon)
    con = connect_ro(out)
    bad = reconcile(con, sources(a.canon))
    for table, source_file, sha, n, _ in log:
        kind = "" if table in LIVE else " (ledger, not canon)"
        print(f"{table}: {n} rows from {source_file} sha256 {sha[:12]}{kind}")
    dangling = dangling_endpoints(con)
    print(f"dangling endpoints: core {dangling['edges_core']}, leaf {dangling['edges_leaf']}"
          " (reported, not dropped)")
    dated = dated_summary(con)
    print(f"dated facts: {dated['facts']}, of which {dated['unread']} carry a date the reader could not "
          "parse (grain = 'unread', kept with their raw text)")
    keys = name_keys_summary(con)
    print(f"name keys: {keys['readings']} readings of {keys['names']} names, aliases and document names "
          "(match with reading = fold(<term>))")
    if not a.quiet:
        print_schema(con)
    cells = [] if bad else cell_mismatches(con, sources(a.canon))
    if bad or cells:
        print(f"RECONCILE FAIL: {bad or cells} (the projection is not the canon; do not read it)")
        con.close()
        return 2
    print("cells: every canon cell equals its CSV cell, character for character")
    if a.probe:
        if probe(con, a.probe):
            print(f"PROBE HIT: {a.probe}")
        else:
            print(f"PROBE MISS: {a.probe} not in nodes, documents or deals; the zero is void")
            con.close()
            return 3
    if a.search:
        hits = search(con, a.search)
        print(f"SEARCH nodes {fold_query(a.search)}: {len(hits)} hit{'' if len(hits) == 1 else 's'}"
              f"{': ' + ', '.join(hits[:50]) if hits else ' (test the zero on a row that must be found)'}")
    con.close()
    print(f"BUILT {out} (read it through wt.sqlite_export.connect_ro, mode=ro)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
