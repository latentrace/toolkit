"""Entity pages beside the corpus map: identifiers found literally in held records.

Brief the job brief, from an earlier job's proposal P10 (CorpusMap, arXiv
2609.37226). Leg A (2026-10-28) built the extractor and its canary, tests/test_corpus_map_entities.py. Leg B
(2026-10-28, on the maintainer's go with the brief's Findings items 1 to 4) added the register kinds and URL forms the
probe corpora print, courts printed abbreviated, the docket lookup and the pages.

    python3 -m tools.corpus_map entities <name>      # work/corpus_map/<name>/entities/

extract(text) returns every identifier printed on one page: CIK, LEI, a company register number (UK
Companies House, China's USCC, a Louisiana charter, or a register an OpenCorporates URL names), EIN, a US
district court docket number with its court, a CourtListener docket id, OGRN and INN. A kind is the anchor
key of wt/graph/anchor_taxonomy.py, whose normalize, masked and check-digit validators are imported here and
never copied or edited. A mention is FOUND when its value passes its scheme's own check, or UNRESOLVED with
its reason: masked, checksum, unreadable (no comparable value), register_unknown (a company
number whose register the page does not name) or court_unknown (a docket number whose court neither its
line nor its page settles). An UNRESOLVED mention links nothing, and a name alone is never a mention.

Matching runs on a scan form of the page. Format characters (Unicode category Cf: the zero-width joiner
and space, the soft hyphen, direction marks) are dropped, and fullwidth ASCII folds one character to one.
Every scan offset maps back to the page as printed, so a mention's start and end slice the original text.
Nothing is casefolded or normalized before slicing, because a Turkish dotted capital I casefolds to two
characters and NFC composes two into one. Digits are ASCII [0-9] only. Edges are ASCII lookarounds and
never the word-boundary escape, which sees no edge between a Chinese label and the digits after it, and a
number inside a longer number is never read. A value with no check digit (CIK, EIN, a register number)
rests on its printed label, its URL or its register's page; only an LEI is found bare, on its checksum.

build_pages(corpus, nodes) looks each FOUND value up in canon read-only (data/nodes_v2.csv through
wt.paths, explicit UTF-8) and writes one page per node that holds one: the node as canon holds it, the
identifiers found, every linked mention with its document, page, line and a 120-character context, and as
UNRESOLVED every line printing the node's name on a page that carries none of its identifiers. Beside the
pages: unmatched.md (found, held by no node: a lead list), collisions.md (two nodes holding one identifier:
a lead for the entity-resolution procedure, never a merge), unresolved.md and index.md.

NAVIGATION ONLY: a page routes reading. It is never a citation and never a source_id.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from tools.corpus_map.query import NAV
from wt.graph import anchor_taxonomy as at
from wt.sources._base import fold as fd

FOUND, UNRESOLVED = "FOUND", "UNRESOLVED"
LEGAL = "LegalEntity"
FORMAT = "entity-pages-1"
CONTEXT = 120

_MASK = "*•●…"                             # the mask characters anchor_taxonomy.masked reads
_D = "[0-9%s]" % _MASK                     # a digit or a mask character
_DX = "[0-9Xx%s]" % _MASK                  # and a run of X, which masks only a digit-type number
_LETTER_BEFORE = r"(?<![^\W\d_])"          # a label starts a word in any script
_EDGE_BEFORE, _EDGE_AFTER = r"(?<![0-9A-Za-z])", r"(?![0-9A-Za-z])"
_SEP = r"[ \t]*[:#.\-№]?[ \t]*"
_PAREN = r"(?:[ \t]*\([^)\n]{0,40}\))?"    # CIK (Filer ID Number): ...
_NO = r"(?:[ \t]*(?:[Nn]o\.?|[Nn]umber|#))?"

# kind, scheme, the label, the value. A short Latin label is matched in capitals only (EIN is a German
# article and Inn an English word); the long forms and the Cyrillic labels in any case. A scheme ending in
# "?" holds only on a page that names its register (_REGISTER_CUES); elsewhere the number is register_unknown.
_LABELLED = (
    ("cik", "", r"(?:(?i:central index key)|CIK)" + _PAREN + _NO, r"%s{1,10}" % _DX),
    ("tax", "EIN", r"(?:(?i:employer identification (?:number|no\.?))|F?EIN|(?i:i\.r\.s\. (?:no\.|number)))",
     r"%s{2}-?%s{7}" % (_DX, _DX)),
    ("reg_company", "CH?", r"(?i:company (?:registration )?(?:number|no\.?)|registered (?:number|no\.?))",
     r"[A-Z]{2}[0-9]{6}|%s{6,8}" % _D),
    ("reg_company", "LA-SOS?", r"(?i:charter)" + _NO, r"[0-9]{8}[A-Z]"),
    ("reg_company", "USCC", r"(?:统一社会信用代码|(?i:unified social credit code)|USCC)",
     r"[0-9A-HJ-NP-RTUWXY]{18}"),
    ("ogrn", "", r"(?:(?i:огрн(?:ип)?)|OGRN(?:IP)?)", r"%s{15}|%s{13}" % (_DX, _DX)),
    ("inn", "", r"(?:(?i:инн)|INN)", r"%s{12}|%s{10}" % (_DX, _DX)),
)
_LABELLED_RX = tuple((kind, scheme, re.compile(
    _LETTER_BEFORE + "(?:" + label + ")" + _SEP + _EDGE_BEFORE + "(?P<v>" + value + ")" + _EDGE_AFTER))
    for kind, scheme, label, value in _LABELLED)
_REGISTER_CUES = {
    "CH": (re.compile(r"(?i:companies house|england and wales|registered in (?:england|scotland|wales|northern ireland))"),),
    # the Louisiana Secretary of State prints a charter number as eight digits and a letter; on a page that
    # names Louisiana and a charter, every such token is one, so a table column headed "Charter number" reads
    "LA-SOS": (re.compile(r"(?i:louisiana)"), re.compile(r"(?i:(?<![A-Za-z])charter(?![A-Za-z]))")),
}
_LA_CHARTER = re.compile(_EDGE_BEFORE + r"(?P<v>[0-9]{8}[A-Z])" + _EDGE_AFTER)

_LEI = re.compile(_EDGE_BEFORE + r"(?P<v>[A-Z0-9]{18}[0-9]{2})" + _EDGE_AFTER)
_LEI_LABEL = re.compile(_LETTER_BEFORE + r"(?:(?i:legal entity identifier)|LE[Iİ])" + _SEP + r"\Z")

# URLs whose path names the scheme. OpenCorporates' jurisdiction codes map to the registers canon holds
# (anchor_taxonomy.COMPANY_REGISTERS); any other jurisdiction is register_unknown and links nothing.
_OC = re.compile(r"(?i:opencorporates\.com/companies/)(?P<j>[a-z]{2}(?:_[a-z]{2})?)/(?P<v>[A-Za-z0-9]+)" + _EDGE_AFTER)
_OC_SCHEME = {"us_la": "LA-SOS", "us_ms": "MS-SOS", "us_fl": "FL-SOS", "us_tx": "TX_SOS_FILE", "gb": "CH",
              "ie": "CRO", "nl": "KVK"}
_EDGAR = re.compile(r"(?i:sec\.gov/(?:cgi-bin/browse-edgar\?[^\s)\]]*?(?<![A-Za-z])cik=|archives/edgar/data/))"
                    r"(?P<v>[0-9]{1,10})(?![0-9])")
_COURTLISTENER = re.compile(r"(?i:courtlistener\.com/docket/)(?P<v>[0-9]{1,10})(?![0-9])")

_DOCKET = re.compile(_EDGE_BEFORE + r"(?P<v>(?P<o>[0-9]{1,2}):(?P<y>[0-9]{2})-(?P<t>[A-Za-z]{2,4})-(?P<n>[0-9]{1,6})"
                     r"(?:-[A-Z]{1,4})*)" + _EDGE_AFTER)
_STATES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|"
           "Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|"
           "Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|"
           "New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|"
           "South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|"
           "Wisconsin|Wyoming|Columbia|Puerto Rico|Guam|the Virgin Islands|the Northern Mariana Islands")
_COURT = re.compile(r"(?i:(?<![A-Za-z])(?:(northern|southern|eastern|western|central|middle)[ \t]+)?"
                    r"district[ \t]+of[ \t]+(%s)(?![A-Za-z]))" % _STATES.replace(" ", r"[ \t]+"))
# a district court printed abbreviated, Bluebook style: W.D. La., S.D.N.Y., D. Del., D.D.C.
_STATE_ABBR = {
    "Ala.": "Alabama", "Alaska": "Alaska", "Ariz.": "Arizona", "Ark.": "Arkansas", "Cal.": "California",
    "Colo.": "Colorado", "Conn.": "Connecticut", "Del.": "Delaware", "D.C.": "Columbia", "Fla.": "Florida",
    "Ga.": "Georgia", "Haw.": "Hawaii", "Idaho": "Idaho", "Ill.": "Illinois", "Ind.": "Indiana", "Iowa": "Iowa",
    "Kan.": "Kansas", "Ky.": "Kentucky", "La.": "Louisiana", "Me.": "Maine", "Md.": "Maryland",
    "Mass.": "Massachusetts", "Mich.": "Michigan", "Minn.": "Minnesota", "Miss.": "Mississippi",
    "Mo.": "Missouri", "Mont.": "Montana", "Neb.": "Nebraska", "Nev.": "Nevada", "N.H.": "New Hampshire",
    "N.J.": "New Jersey", "N.M.": "New Mexico", "N.Y.": "New York", "N.C.": "North Carolina",
    "N.D.": "North Dakota", "Ohio": "Ohio", "Okla.": "Oklahoma", "Or.": "Oregon", "Pa.": "Pennsylvania",
    "P.R.": "Puerto Rico", "R.I.": "Rhode Island", "S.C.": "South Carolina", "S.D.": "South Dakota",
    "Tenn.": "Tennessee", "Tex.": "Texas", "Utah": "Utah", "Vt.": "Vermont", "Va.": "Virginia",
    "Wash.": "Washington", "W.Va.": "West Virginia", "Wis.": "Wisconsin", "Wyo.": "Wyoming", "Guam": "Guam",
    "V.I.": "the Virgin Islands",
}
_DIRECTION = {"N": "NORTHERN", "S": "SOUTHERN", "E": "EASTERN", "W": "WESTERN", "C": "CENTRAL", "M": "MIDDLE"}
_COURT_ABBR = re.compile(r"(?<![A-Za-z.])(?:(?P<d>[NSEWCM])\.\s?)?D\.\s?(?P<st>%s)(?![A-Za-z])" % "|".join(
    re.escape(a).replace(r"\.", r"\.\s?") for a in sorted(_STATE_ABBR, key=len, reverse=True)))
_COURT_NEAR = 60                           # how far along its line a docket's own court may sit

# the canon column each kind is normalized as (anchor_taxonomy.COLUMNS / TOKEN_COLUMNS)
_PROP = {"cik": "cikCode", "lei": "leiCode", "tax": "taxNumber", "ogrn": "ogrnCode", "inn": "innCode",
         "reg_company": "registrationNumber", "aggregator": "external_ids"}
_CANON_COLUMNS = ("leiCode", "cikCode", "taxNumber", "innCode", "ogrnCode")
# where an Event node states its own docket. Notes and aliases are left out: an Event's notes cite litigation
# about it without being that case (a review found one, a 2019 hunt, that cites two FOIA suits).
_CASE_FIELDS = ("key_identifier", "name")


@dataclass(frozen=True)
class Mention:
    """One identifier printed on one page. raw is the page's own text from start to end."""
    kind: str
    scheme: str
    status: str
    raw: str
    value: str
    note: str
    start: int
    end: int


def scan_form(text):
    """(scan text, where): format characters dropped and fullwidth ASCII folded, one character to one;
    where[i] is the page offset of scan character i, with len(text) appended."""
    chars, where = [], []
    for i, c in enumerate(text):
        o = ord(c)
        if unicodedata.category(c) == "Cf":
            continue
        if 0xFF01 <= o <= 0xFF5E:
            c = chr(o - 0xFEE0)
        elif o == 0x3000:
            c = " "
        chars.append(c)
        where.append(i)
    where.append(len(text))
    return "".join(chars), where


def escape(s):
    """Printable ASCII as is; every other character as <U+XXXX>, so a joiner or a fullwidth digit shows."""
    return "".join(c if 0x20 <= ord(c) < 0x7F else "<U+%04X>" % ord(c) for c in s)


def _flags(raw):
    out = []
    if any(unicodedata.category(c) == "Cf" for c in raw):
        out.append("cf_removed")
    if any(0xFF01 <= ord(c) <= 0xFF5E or ord(c) == 0x3000 for c in raw):
        out.append("fullwidth")
    return out


def _court_cues(scan):
    """(start, end, court) for every district court the page names, spelled out or abbreviated."""
    cues = [(m.start(), m.end(), " ".join(([d] if d else []) + ["DISTRICT", "OF"] + s.split()).upper())
            for m in _COURT.finditer(scan) for d, s in [m.groups()]]
    for m in _COURT_ABBR.finditer(scan):
        state = _STATE_ABBR[re.sub(r"\s", "", m.group("st"))]
        cues.append((m.start(), m.end(), " ".join(([_DIRECTION[m.group("d")]] if m.group("d") else [])
                                                  + ["DISTRICT", "OF", state.upper()])))
    return cues


def _court_for(scan, s, e, cues):
    """The docket's own court: the nearest one on its line within _COURT_NEAR characters, else the page's
    only court; '' when two courts sit equally near or the page names more than one."""
    line_start, line_end = scan.rfind("\n", 0, s) + 1, scan.find("\n", e)
    line_end = len(scan) if line_end < 0 else line_end
    near = sorted((cs - e if cs >= e else s - ce, court) for cs, ce, court in cues
                  if line_start <= cs and ce <= line_end and (cs - e if cs >= e else s - ce) <= _COURT_NEAR)
    if near:
        tied = {court for gap, court in near if gap == near[0][0]}
        return near[0][1] if len(tied) == 1 else ""
    courts = {court for _, _, court in cues}
    return next(iter(courts)) if len(courts) == 1 else ""


def _register(scheme, scan):
    """A '?' scheme holds only on a page that names its register."""
    if not scheme.endswith("?"):
        return scheme
    scheme = scheme[:-1]
    return scheme if all(cue.search(scan) for cue in _REGISTER_CUES[scheme]) else ""


def _settle(kind, scheme, v):
    """(status, scheme, value, reason) for one printed value in scan form."""
    family = "Event" if kind == "aggregator" else LEGAL
    a = at.anchor(family, kind)
    if at.masked(a, v):
        return UNRESOLVED, scheme, "", "masked"
    if kind == "reg_company" and not scheme:
        return UNRESOLVED, "", v, "register_unknown"
    norm = at.normalize(at.Obs(prop=_PROP[kind], value=v, scheme=scheme), family)
    if norm is None:
        return UNRESOLVED, scheme, v, "unreadable"
    key, scheme, value = norm
    if kind == "reg_company" and scheme == "CH":
        value = value.zfill(8) if value.isdigit() else value      # Companies House numbers are eight characters
        ok = bool(re.fullmatch(r"[0-9]{8}|[A-Z]{2}[0-9]{6}", value))
    else:
        ok = at.valid(key, scheme, value)
    return (FOUND, scheme, value, "") if ok else (UNRESOLVED, scheme, value, "checksum")


def extract(text):
    """Every identifier mention on one page, in page order."""
    scan, where = scan_form(text)
    cues = _court_cues(scan)
    found = {}

    def add(kind, status, scheme, value, reason, s, e):
        start, end = where[s], where[e - 1] + 1
        raw = text[start:end]
        note = ";".join(_flags(raw) + ([reason] if reason else []))
        found[(start, end, kind)] = Mention(kind, scheme, status, raw, value, note, start, end)

    for kind, scheme, rx in _LABELLED_RX:
        for m in rx.finditer(scan):
            v = m.group("v")
            if not re.search(r"[0-9]", v):
                continue
            add(kind, *_settle(kind, _register(scheme, scan), v), *m.span("v"))
    if _register("LA-SOS?", scan):
        for m in _LA_CHARTER.finditer(scan):
            add("reg_company", *_settle("reg_company", "LA-SOS", m.group("v")), *m.span("v"))
    for m in _OC.finditer(scan):
        j, v = m.group("j").lower(), m.group("v")
        if j in _OC_SCHEME:
            add("reg_company", *_settle("reg_company", _OC_SCHEME[j], v), *m.span("v"))
        else:
            add("reg_company", UNRESOLVED, "", "%s/%s" % (j, v), "register_unknown", *m.span("v"))
    for m in _EDGAR.finditer(scan):
        add("cik", *_settle("cik", "", m.group("v")), *m.span("v"))
    for m in _COURTLISTENER.finditer(scan):
        add("aggregator", *_settle("aggregator", "COURTLISTENER", "docket:" + m.group("v")), *m.span("v"))
    for m in _LEI.finditer(scan):
        status, _, value, reason = _settle("lei", "", m.group("v"))
        if status == FOUND or _LEI_LABEL.search(scan[max(0, m.start() - 60):m.start()]):
            add("lei", status, "", value, reason, *m.span("v"))
    for m in _DOCKET.finditer(scan):
        value = "%d:%s-%s-%05d" % (int(m.group("o")), m.group("y"), m.group("t").lower(), int(m.group("n")))
        court = _court_for(scan, m.start("v"), m.end("v"), cues)
        add("docket", FOUND if court else UNRESOLVED, court, value, "" if court else "court_unknown",
            *m.span("v"))
    return [found[k] for k in sorted(found)]


# --- the canon lookup ----------------------------------------------------------------------------------------

def _key(m):
    return (m.kind, m.scheme, m.value)


def canon_index(nodes_path=None):
    """({identifier key: {node id: [fields]}}, {node id: row}, the file's SHA-256) from canon's identifier
    columns and register tokens, and, for Event nodes only, the docket each states with its court in its
    key_identifier or name.
    A redirect tombstone holds nothing."""
    if nodes_path is None:
        from wt import paths
        nodes_path = paths.NODES
    data = Path(nodes_path).read_bytes()
    keys, nodes = {}, {}
    with open(nodes_path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r.get("status") == "redirect" or r.get("tier") == "redirect":
                continue
            family = at.SCHEMA_FAMILY.get(r.get("schema", ""))
            if not family:
                continue
            nodes[r["id"]] = r
            obs = [at.Obs(prop=c, value=r[c]) for c in _CANON_COLUMNS if (r.get(c) or "").strip()]
            for c in at.TOKEN_COLUMNS:
                for tok in at.split_tokens(r.get(c, "")):
                    scheme, val = at.parse_token(tok)
                    if scheme:
                        obs.append(at.Obs(prop=c, value=val, scheme=scheme))
            for o in obs:
                n = at.normalize(o, family)
                if n is None or not isinstance(n[2], str) or n[0] not in _PROP:
                    continue
                key, scheme, value = n
                if key == "reg_company" and scheme == "CH" and value.isdigit():
                    value = value.zfill(8)
                keys.setdefault((key, scheme, value), {}).setdefault(r["id"], []).append(o.prop)
            if family == "Event":
                for field in _CASE_FIELDS:
                    for m in extract(r.get(field) or ""):
                        if m.kind == "docket" and m.status == FOUND:
                            keys.setdefault(_key(m), {}).setdefault(r["id"], []).append(field)
    return keys, nodes, hashlib.sha256(data).hexdigest()


# --- the pages -----------------------------------------------------------------------------------------------

def _cell(s):
    """One table cell: on one line, a pipe escaped, an invisible or control character shown as <U+XXXX>."""
    s = re.sub(r"\s+", " ", s).strip()
    s = "".join("<U+%04X>" % ord(c) if unicodedata.category(c) in ("Cf", "Cc") else c for c in s)
    return s.replace("|", r"\|")


def _context(text, start, end):
    """Up to CONTEXT characters of the mention's own line, centred on it; a neighbouring line never shows."""
    lo, hi = text.rfind("\n", 0, start) + 1, text.find("\n", end)
    hi = len(text) if hi < 0 else hi
    a = max(lo, min(start - max(0, CONTEXT - (end - start)) // 2, hi - CONTEXT))
    return _cell(text[a:min(hi, a + max(CONTEXT, end - start))])


def _names(row):
    """The node's name and aliases, folded; one shorter than five characters would match too much."""
    out = []
    for n in [row.get("name", "")] + re.split(r"[|;]", row.get("alias") or ""):
        f = fd.fold(n).strip()
        if len(f) >= 5 and f not in out:
            out.append(f)
    return out


def _table(head, rows):
    return ["| %s |" % " | ".join(head), "|" + "---|" * len(head)] + ["| %s |" % " | ".join(r) for r in rows]


def _write(path, lines):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def build_pages(corpus, nodes_path=None, out_dir=None):
    """Write the pages for one record set; returns the build's counts and fingerprint. Deterministic: the
    same index and the same canon file give the same bytes, and a page from an earlier build that this one
    does not write is removed."""
    keys, nodes, canon_sha = canon_index(nodes_path)
    out = Path(out_dir) if out_dir else corpus.path.parent / "entities"
    out.mkdir(parents=True, exist_ok=True)
    docs = sorted(corpus.docs.values(), key=lambda d: d["path"])
    fp = hashlib.sha256(json.dumps([FORMAT, corpus.ix["fingerprint"], [d["sha256"] for d in docs], canon_sha])
                        .encode("utf-8")).hexdigest()[:12]
    head = [NAV, "A page is a pointer back into the records, never a citation and never a source_id.",
            "build %s | record set %s, index tree %s | canon nodes sha256 %s" % (
                fp, corpus.ix.get("name", ""), corpus.ix["fingerprint"], canon_sha[:12]), ""]

    linked, unmatched, unresolved, pages_text = {}, {}, [], {}
    for d in docs:
        for n, text in d["pages"]:
            pages_text[(d["doc_id"], int(n))] = (d, text)
            for m in extract(text):
                line = text.count("\n", 0, m.start) + 1
                where = (d["path"], str(n), str(line), d["doc_id"], _context(text, m.start, m.end))
                if m.status == UNRESOLVED:
                    unresolved.append(where + (m,))
                elif _key(m) in keys:
                    for nid in keys[_key(m)]:
                        linked.setdefault(nid, []).append(where + (m,))
                else:
                    unmatched.setdefault(_key(m), []).append(where)

    collisions = sorted({_key(w[-1]) for ws in linked.values() for w in ws if len(keys[_key(w[-1])]) > 1})
    written, folded_lines = set(), {}
    for nid in sorted(linked):
        row, ws = nodes[nid], linked[nid]
        on_pages = {(w[3], int(w[1])) for w in ws}
        held = {}
        for w in ws:
            held.setdefault(_key(w[-1]), []).append(w)
        idrows, notes = [], []
        for k in sorted(held):
            idrows.append([k[0], k[1], k[2], ", ".join(dict.fromkeys(keys[k][nid])), str(len(held[k])),
                           str(len({w[0] for w in held[k]}))])
            others = sorted(set(keys[k]) - {nid})
            if others:
                notes.append("%s %s is also held by %s: listed in collisions.md, never merged." % (
                    k[0], k[2], ", ".join("%s %s" % (o, nodes[o]["name"]) for o in others)))
        names, loose = _names(row), []
        for (did, n), (d, text) in sorted(pages_text.items(), key=lambda x: (x[1][0]["path"], x[0][1])):
            if (did, n) in on_pages:
                continue
            if (did, n) not in folded_lines:
                folded_lines[(did, n)] = [fd.fold(line) for line in text.split("\n")]
            hits = [(i, name, line) for i, (line, folded) in enumerate(zip(text.split("\n"), folded_lines[(did, n)]), 1)
                    for name in names if re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(name), folded)]
            seen = {}
            for i, name, line in hits:
                seen.setdefault(i, (name, line))
            if seen:                               # one row per page: its first such line and how many there are
                i = min(seen)
                loose.append(([d["path"], str(n), str(i), str(len(seen)), _cell(seen[i][0]), d["doc_id"],
                               _cell(seen[i][1][:CONTEXT])], len(seen)))
        lines = head + ["# %s %s" % (nid, _cell(row["name"])), "",
                        "canon holds: %s | %s | %s" % (nid, _cell(row["name"]), row["schema"]), "",
                        "## Identifiers found", ""] + _table(
            ["kind", "scheme", "value", "held in canon as", "mentions", "documents"], idrows)
        lines += ([""] + notes if notes else []) + [
            "", "## Linked mentions (%d in %d documents)" % (len(ws), len({w[0] for w in ws})), ""] + _table(
            ["document", "page", "line", "identifier", "as printed", "doc id", "context"],
            [[w[0], w[1], w[2], "%s %s" % (w[-1].kind, w[-1].value), _cell(w[-1].raw), w[3], w[4]]
             for w in sorted(ws, key=lambda w: (w[0], int(w[1]), int(w[2]), w[-1].start))])
        lines += ["", "## UNRESOLVED (%d lines on %d pages): the name printed on a page with no identifier of "
                  "this node; linked to nothing" % (sum(c for _, c in loose), len(loose)), ""] + _table(
            ["document", "page", "first line", "lines", "name matched (folded)", "doc id", "first line as printed"],
            [r for r, _ in loose])
        _write(out / ("%s.md" % nid), lines)
        written.add("%s.md" % nid)

    _write(out / "unmatched.md", head + [
        "# Identifiers found in the records and held by no canon node (%d)" % len(unmatched), "",
        "A lead list for the desk: a value here is what the record prints, not a node.", ""] + _table(
        ["kind", "scheme", "value", "mentions", "documents", "first printed at", "context"],
        [[k[0], k[1], k[2], str(len(ws)), str(len({w[0] for w in ws})), "%s p.%s l.%s" % ws[0][:3], ws[0][4]]
         for k, ws in sorted(unmatched.items())]))
    crows = []
    for k in collisions:
        holders = sorted(keys[k])
        names = [nodes[h]["name"] for h in holders]
        crows.append([k[0], k[1], k[2], "; ".join("%s %s" % (h, _cell(nm)) for h, nm in zip(holders, names)),
                      ""])
    _write(out / "collisions.md", head + [
        "# Two or more canon nodes holding one identifier found in the records (%d)" % len(collisions), "",
        "A lead for the lt-entity-resolution procedure. Nothing here merges or proposes a merge, and "
        "every holder keeps its page.", ""] + _table(["kind", "scheme", "value", "held by", "note"], crows))
    _write(out / "unresolved.md", head + [
        "# Identifiers printed but not resolved (%d): each links nothing" % len(unresolved), ""] + _table(
        ["document", "page", "line", "kind", "reason", "as printed", "context"],
        [[w[0], w[1], w[2], w[-1].kind, w[-1].note.split(";")[-1], _cell(w[-1].raw), w[4]]
         for w in sorted(unresolved, key=lambda w: (w[0], int(w[1]), int(w[2]), w[-1].start))]))
    _write(out / "index.md", head + [
        "# Entity pages: %d nodes" % len(linked), "",
        "A page exists for a canon node that holds an identifier printed in these records. A name alone links "
        "nothing; each page lists its node's name printed without one as UNRESOLVED. Canon holds docket "
        "numbers in no column, so a docket links only to an Event node that states it with its court in its "
        "key_identifier or name, and the page names the field. A docket an Event's notes cite keys nothing: "
        "notes cite litigation about a node without being that case. Redirect tombstones hold nothing.",
        "", "unmatched.md: %d identifiers held by no node. collisions.md: %d held by two or more nodes. "
        "unresolved.md: %d mentions masked, failing their check, or without a register or court." % (
            len(unmatched), len(collisions), len(unresolved)), ""] + _table(
        ["node", "name", "identifiers", "mentions", "documents"],
        [[nid, _cell(nodes[nid]["name"]), ", ".join(sorted({"%s %s" % (w[-1].kind, w[-1].value) for w in ws})),
          str(len(ws)), str(len({w[0] for w in ws}))] for nid, ws in sorted(linked.items())]))
    written |= {"unmatched.md", "collisions.md", "unresolved.md", "index.md"}
    for stale in out.glob("*.md"):
        if stale.name not in written:
            stale.unlink()
    return {"pages": len(linked), "unmatched": len(unmatched), "collisions": len(collisions),
            "unresolved": len(unresolved), "fingerprint": fp, "out": str(out)}
