"""Build and load a corpus map: records as pages and chunks, and a deterministic topic tree over them.

The tree follows FieldGuide's settings as its README and api.py state them (read as text,
2026-10-03): TF-IDF document vectors, k-means top down with furthest-first seeding, k from the
square root of the topic's size between 2 and 8, a topic split only at six records or more, a child
kept only at two records or more, four levels at most. Two departures, both for the reporter: a
record no child kept is listed on its parent as UNPLACED rather than dropped, because the odd record
is where the anomaly lane starts (lt-investigation-scoping); and the tree's fingerprint is
printed, so "the same corpus gives the same tree" is a check, not a promise.

Pure standard library. Extraction is tools/page_map.py's (pypdf, else pdftotext, else a STOP).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from tools import page_map as pm

ROOT = Path(__file__).resolve().parents[2]
FORMAT = "corpus-map-1"
INDEXED = {".pdf", ".txt", ".md", ".csv", ".json", ".html", ".htm", ".xml"}
CONFIG = {"chunk_target": 1800, "chunk_min": 500, "chunk_max": 3500,
          "branch_min": 2, "branch_max": 8, "min_docs_to_split": 6, "min_docs_per_topic": 2,
          "max_depth": 3, "kmeans_iterations": 12, "vector_terms": 300, "vector_text_chars": 60000}

STOP = frozenset("""a about above after again against all also am an and any are as at be because been before
being below between both but by can could did do does doing down during each either else ever every few for
from further had has have having he her here hers herself him himself his how however i if in into is it its
itself just may me might more most must my myself no nor not now of off on once only or other our ours
ourselves out over own per same shall she should since so some such than that the their theirs them themselves
then there these they this those through thus to too under until up upon us very via was we were what when
where whether which while who whom whose why will with within without would yet you your yours yourself
yourselves page pages http https www com org gov html pdf one two three also said say says""".split())
WORD = re.compile(r"[a-z0-9](?:[a-z0-9'’_-]*[a-z0-9])?")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
PHONE = re.compile(r"\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b")
NAME = re.compile(r"\b(?:[A-Z][a-z]+|[A-Z]\.)(?:[ \t]+(?:[A-Z][a-z]+|[A-Z]\.|of|and|de|la)){1,3}(?:[ \t]+[A-Z][a-z]+)?\b")
# A capitalized run ending in one of these is a form's field label ("Domicile Address", "Last Report
# Filed" on every Secretary of State page), not a name.
LABEL_TAIL = frozenset("""address addresses agent agents appointment box business date dates filed information name
names number numbers officer officers report reports status type""".split())


def words(text):
    return WORD.findall(text.lower())


def topic_terms(text):
    """The terms a topic is built from: three letters or more, a letter in it, not a stopword. A
    hyphenated compound counts as its parts, so a file name's dashes do not make one long term."""
    return [w for w in words(re.sub(r"[-_]", " ", text)) if len(w) >= 3 and not w.isdigit()
            and w not in STOP and any(c.isalpha() for c in w)]


def search_terms(text):
    """The terms a search matches: numbers and short identifiers kept, stopwords dropped unless the
    query is nothing but stopwords."""
    ws = words(text)
    kept = [w for w in ws if w not in STOP]
    return kept or ws


def rel(path):
    p = Path(path).resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def doc_id(sha256):
    return "doc-" + sha256[:10]


# ------------------------------------------------------------------------- chunks ----

def chunk_page(text, target, lo, hi):
    """[(start, end)] spans of one page's text, cut at paragraph, then line, then space boundaries."""
    spans, start, n = [], 0, len(text)
    while start < n:
        if n - start <= hi:
            spans.append((start, n))
            break
        cut = -1
        for sep in ("\n\n", "\n", " "):
            cut = text.rfind(sep, start + lo, start + target + (hi - target) // 2)
            if cut > start:
                break
        if cut <= start:
            cut = start + target
        spans.append((start, cut))
        start = cut
    if len(spans) > 1 and spans[-1][1] - spans[-1][0] < lo // 2:   # a scrap tail joins the chunk before it
        spans[-2:] = [(spans[-2][0], spans[-1][1])]
    return [(a, b) for a, b in spans if text[a:b].strip()]


# ------------------------------------------------------------------------ vectors ----

def _norm(vec):
    s = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {t: v / s for t, v in vec.items()}


def cosine(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(t, 0.0) for t, v in a.items())


def centroid(vectors, keep=400):
    acc = Counter()
    for v in vectors:
        acc.update(v)
    top = dict(sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[:keep])
    return _norm(top)


def doc_vectors(term_lists, keep):
    """TF-IDF vectors, (1 + log tf) * idf, top ``keep`` terms, L2-normalised. Deterministic."""
    n = len(term_lists)
    df = Counter()
    for terms in term_lists.values():
        df.update(set(terms))
    idf = {t: math.log((n + 1) / (d + 1)) + 1.0 for t, d in df.items()}
    out = {}
    for did, terms in term_lists.items():
        tf = Counter(terms)
        w = {t: (1 + math.log(c)) * idf[t] for t, c in tf.items()}
        out[did] = _norm(dict(sorted(w.items(), key=lambda kv: (-kv[1], kv[0]))[:keep]))
    return out


def kmeans(ids, vec, k, iterations):
    """Clusters of ``ids`` (sorted lists), furthest-first seeding from the most central record.
    Ties break on record id, so the same input gives the same clusters."""
    ids = sorted(ids)
    pos = {i: n for n, i in enumerate(ids)}
    c0 = centroid([vec[i] for i in ids])
    seeds = [max(ids, key=lambda i: (cosine(vec[i], c0), -pos[i]))]
    while len(seeds) < k:
        far = max((i for i in ids if i not in seeds),
                  key=lambda i: (min(1 - cosine(vec[i], vec[s]) for s in seeds), -pos[i]), default=None)
        if far is None:
            break
        seeds.append(far)
    cents = [vec[s] for s in seeds]
    assign = {}
    for _ in range(iterations):
        new = {i: max(range(len(cents)), key=lambda j: (cosine(vec[i], cents[j]), -j)) for i in ids}
        if new == assign:
            break
        assign = new
        cents = [centroid([vec[i] for i in ids if assign[i] == j]) if any(assign[i] == j for i in ids)
                 else cents[j] for j in range(len(cents))]
    groups = [[i for i in ids if assign[i] == j] for j in range(len(cents))]
    return [g for g in groups if g]


# ------------------------------------------------------------------------- topics ----

def _labels(members, vec, others, bigrams):
    """(label terms, phrases, contrast terms) for a topic: the heaviest terms on average, the word
    pairs at least two of its records share, and the terms it holds most above its siblings."""
    mean = Counter()
    for i in members:
        mean.update(vec[i])
    mean = {t: v / len(members) for t, v in mean.items()}
    label = [t for t, _ in sorted(mean.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
    pairs = Counter()
    for i in members:
        pairs.update(set(bigrams.get(i, ())))
    phrases = [p for p, c in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 2][:3]
    contrast = []
    if others:
        om = Counter()
        for i in others:
            om.update(vec[i])
        diff = {t: v - om.get(t, 0.0) / len(others) for t, v in mean.items()}
        contrast = [t for t, d in sorted(diff.items(), key=lambda kv: (-kv[1], kv[0])) if d > 0][:5]
    return label, phrases, contrast


def build_tree(vec, bigrams, cfg=CONFIG):
    """{topic id: topic} with "T" the root. A split keeps children of at least min_docs_per_topic
    records; the rest of the parent's records are UNPLACED on it."""
    topics = {}

    def grow(tid, members, depth, siblings):
        cen = centroid([vec[i] for i in members])
        sims = {i: round(cosine(vec[i], cen), 4) for i in sorted(members)}
        t = {"id": tid, "depth": depth, "docs": sorted(members), "children": [], "unplaced": [],
             "coherence": round(sum(sims.values()) / len(members), 3), "scores": sims,
             "split_note": ""}
        t["label"], t["phrases"], t["contrast"] = _labels(members, vec, siblings, bigrams)
        topics[tid] = t
        if depth >= cfg["max_depth"] or len(members) < cfg["min_docs_to_split"]:
            t["split_note"] = ("leaf: fewer than %d records" % cfg["min_docs_to_split"]
                               if len(members) < cfg["min_docs_to_split"] else "leaf: depth limit")
            return
        k = max(cfg["branch_min"], min(cfg["branch_max"], round(math.sqrt(len(members)))))
        groups = kmeans(members, vec, k, cfg["kmeans_iterations"])
        kept = [g for g in groups if len(g) >= cfg["min_docs_per_topic"]]
        if len(kept) < 2:
            t["split_note"] = "leaf: no split into two or more topics of %d records" % cfg["min_docs_per_topic"]
            return
        kept.sort(key=lambda g: (-len(g), g[0]))
        t["unplaced"] = sorted(set(members) - {i for g in kept for i in g})
        for n, g in enumerate(kept, 1):
            others = [i for h in kept if h is not g for i in h]
            cid = "%s.%d" % (tid, n)
            t["children"].append(cid)
            grow(cid, g, depth + 1, others)

    if vec:
        grow("T", list(vec), 0, [])
    return topics


CAPTURE_SOURCE = re.compile(r"^source(?:_urls?)?:\s*(.+)$", re.M | re.I)


def companions(docs):
    """[[capture, source]]: a house retrieval capture (first line RETRIEVAL CAPTURE) whose header
    ``source:`` or ``source_url:`` line names another indexed record's file. Exact, not a similarity:
    on one probe (2026-10-03) word-shingle overlap put a capture and its PDF (0.685) level with
    one letter sent to two agencies (0.687), and in this house a form letter to a second agency is a
    second record. A file that merely lists other files (a provenance note) is not a capture."""
    names = {d["name"]: d["doc_id"] for d in docs}
    out = []
    for d in docs:
        text = "\n".join(t for _, t in d["pages"])
        if not text.lstrip().upper().startswith("RETRIEVAL CAPTURE"):
            continue
        head = text.split("\n---", 1)[0][:2000]
        for line in CAPTURE_SOURCE.findall(head):
            for name, other in sorted(names.items()):
                if other != d["doc_id"] and name in line and [d["doc_id"], other] not in out:
                    out.append([d["doc_id"], other])
    return out


def fingerprint(topics):
    blob = json.dumps({k: {"docs": v["docs"], "children": v["children"], "unplaced": v["unplaced"]}
                       for k, v in sorted(topics.items())}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


# -------------------------------------------------------------------------- build ----

def _bigrams(text, keep=40):
    ws = [w for w in words(text)]
    pairs = Counter("%s %s" % (a, b) for a, b in zip(ws, ws[1:])
                    if a not in STOP and b not in STOP and len(a) > 2 and len(b) > 2
                    and not a.isdigit() and not b.isdigit())
    return [p for p, _ in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))[:keep]]


def _name(run):
    """A capitalized run as a name, or None: trailing connectors trimmed, two words at least, not
    opening on a stopword, not ending on a form label."""
    ws = run.split()
    while ws and ws[-1] in ("of", "and", "de", "la"):
        ws.pop()
    if len(ws) < 2 or ws[0].lower() in STOP or ws[-1].lower() in LABEL_TAIL:
        return None
    return " ".join(ws)


def _names(text, keep=15):
    c = Counter(n for n in (_name(m.group(0)) for m in NAME.finditer(text)) if n)
    return [[n, k] for n, k in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:keep]]


def _title(doc):
    for _, text in doc.pages:
        for ln in text.splitlines():
            ln = re.sub(r"\s+", " ", ln).strip()
            if len(ln) >= 4 and any(c.isalpha() for c in ln):
                return ln[:100]
    return doc.path.stem


_JUNCTION = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def is_link(path):
    """A symlink, or on Windows a junction (os.path.islink answers False for one)."""
    if os.path.islink(path):
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return getattr(st, "st_reparse_tag", 0) == _JUNCTION


def files_under(paths, links=None):
    """The regular files under the paths given. A link is never read or entered: is_file() follows one, and its
    target can sit outside the folder being indexed. Each link met is appended to
    `links`, so build() lists it as skipped."""
    out, links = [], links if links is not None else []
    for p in paths:
        p = Path(p)
        if is_link(p):
            links.append(p)
        elif not p.is_dir():
            out.append(p)
        else:
            for folder, dirs, names in os.walk(p):
                here = Path(folder)
                links += [here / n for n in sorted(dirs + names) if is_link(here / n)]
                dirs[:] = [d for d in dirs if not is_link(here / d)]
                out += [here / n for n in names if not is_link(here / n) and (here / n).is_file()]
    return sorted(set(out), key=lambda x: rel(x))


def build(paths, name, cfg=CONFIG):
    """The index as a dict. Records are taken in path order; a byte-identical second copy is listed
    as a duplicate, not indexed twice; a file with no text extractor is listed as skipped."""
    docs, skipped, dups, seen, chunks, links = [], [], [], {}, [], []
    files = files_under(paths, links)
    for ln in sorted(set(links), key=lambda x: x.as_posix()):
        skipped.append({"path": Path(os.path.abspath(ln)).as_posix(), "reason": "a link, not followed"})
    for f in files:
        if f.suffix.lower() not in INDEXED:
            skipped.append({"path": rel(f), "reason": "no text extractor for %s files" % (f.suffix or "extensionless")})
            continue
        d = pm.load(f)
        did = doc_id(d.sha256)
        if did in seen:
            dups.append({"path": rel(f), "same_as": did})
            continue
        seen[did] = rel(f)
        text = "\n\n".join(t for _, t in d.pages)
        docs.append({"doc_id": did, "path": rel(f), "name": f.name, "folder": f.parent.name,
                     "kind": f.suffix.lower().lstrip("."), "title": _title(d), "sha256": d.sha256,
                     "bytes": d.bytes, "method": d.method, "front_chars": d.front_chars,
                     "pages": [[n, t] for n, t in d.pages], "warnings": d.warnings(),
                     "chars": len(text), "names": _names(text),
                     "dates": pm._uniq(pm.DATE.findall(text))[:10],
                     "amounts": pm._uniq(m.group(0) for m in pm.AMOUNT.finditer(text))[:10],
                     "emails": sorted(set(EMAIL.findall(text)))[:10],
                     "bigrams": _bigrams(text)})
        for n, t in d.pages:
            for a, b in chunk_page(t, cfg["chunk_target"], cfg["chunk_min"], cfg["chunk_max"]):
                chunks.append([did, n, a, b])
    term_lists = {}
    for d in docs:
        text = " ".join(t for _, t in d["pages"])[:cfg["vector_text_chars"]]
        head = " ".join([d["title"], Path(d["name"]).stem.replace("-", " ").replace("_", " ")])
        term_lists[d["doc_id"]] = topic_terms(head) * 2 + topic_terms(text)
    vec = {k: v for k, v in doc_vectors(term_lists, cfg["vector_terms"]).items() if v}
    topics = build_tree(vec, {d["doc_id"]: d["bigrams"] for d in docs}, cfg)
    pairs = companions(docs)
    textless = sorted(set(term_lists) - set(vec))
    if topics and textless:
        topics["T"]["unplaced"] = sorted(set(topics["T"]["unplaced"]) | set(textless))
        topics["T"]["docs"] = sorted(set(topics["T"]["docs"]) | set(textless))
    return {"format": FORMAT, "name": name, "built": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "roots": [rel(p) for p in paths], "config": dict(cfg), "docs": docs, "skipped": skipped,
            "duplicates": dups, "companions": pairs, "chunks": chunks, "topics": topics, "textless": textless,
            "fingerprint": fingerprint(topics)}


def index_dir(name):
    return ROOT / "work" / "corpus_map" / name


def save(index, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return path


def load_index(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise SystemExit("%s is not a %s index; rebuild it" % (path, FORMAT))
    return data
