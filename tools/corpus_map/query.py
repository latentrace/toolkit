"""The corpus map's tools, as text: orient, expand_topic, topic_card, search_within, doc_card,
read_pages, read_window, and coverage.

Every navigation response opens NAVIGATION ONLY; only the two readers return text to quote, in the
house capture form with the record's SHA-256. Three properties hold in code, not in a prompt:

- search_within needs a scope (a topic id, or one record's id). The whole corpus is scope "T", and
  the response says it was asked for.
- A zero is printed with what was searched, and pages with no text layer in the scope are named:
  a scan nobody OCR'd cannot return a hit, so its zero is void, not an absence (the house rule that
  a zero is a hypothesis until a probe hits, applied to the extraction).
- The ledger counts what was surfaced, what was opened and which pages were read, and coverage
  prints it in the search record's Read-column form ("2 of 40 (1 in full)"), so the breadth a
  narrowed read gave up is visible (Hagar's finding: selective reading cost lead quality).

Every search_within call is one row in the search log (wt/sources/_base/searchlog.py).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from tools import page_map as pm
from tools.corpus_map import index as ix
from tools.quote_check import _norm_map, norm
from wt.sources._base.searchlog import SearchLog

NAV = "NAVIGATION ONLY. This routes reading; it is not evidence. Quote from read_pages or read_window."
CARD_WARN = ("A topic card is an extractive navigation aid built from word counts. It is not a summary "
             "of its records and its labels are not findings.")
SEARCH_DEFAULT, SEARCH_CAP = 15, 50
SNIP = 220
K1, B = 1.5, 0.75


class IndexedDoc(pm.Doc):
    """A record from the index, readable by page_map's card and readers without touching the file."""

    def __init__(self, rec):
        self.path, self.method, self.front_chars = Path(rec["path"]), rec["method"], rec["front_chars"]
        self.pages = [(int(n), t) for n, t in rec["pages"]]
        self.sha256, self.bytes = rec["sha256"], rec["bytes"]


class Corpus:
    def __init__(self, index, index_path=None):
        self.ix, self.path = index, Path(index_path) if index_path else None
        self.docs = {d["doc_id"]: d for d in index["docs"]}
        self.topics = index["topics"]
        self.chunks = [tuple(c) for c in index["chunks"]]
        self.by_doc = {}
        for k, ch in enumerate(self.chunks):
            self.by_doc.setdefault(ch[0], []).append(k)
        self._terms = None
        self.ledger_path = self.path.parent / "ledger.json" if self.path else None
        self.ledger = self._load_ledger()
        self.log = SearchLog(self.path.parent / "search_log.csv") if self.path else None

    @classmethod
    def open(cls, path):
        return cls(ix.load_index(path), path)

    # -- the ledger ------------------------------------------------------------------
    def _load_ledger(self):
        empty = {"surfaced": [], "opened": [], "pages": {}, "windows": {}}
        if self.ledger_path and self.ledger_path.exists():
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            if data.get("fingerprint") == self.ix["fingerprint"] and data.get("built") == self.ix["built"]:
                return {k: data.get(k, empty[k]) for k in empty}
        return empty

    def _save_ledger(self):
        if self.ledger_path:
            self.ledger_path.write_text(json.dumps(dict(self.ledger, fingerprint=self.ix["fingerprint"],
                                                        built=self.ix["built"]), indent=1), encoding="utf-8")

    def note(self, surfaced=(), opened=(), pages=None, windows=None):
        """``pages``: {record: [page numbers read whole]}; ``windows``: {record: [[page, start, end]]}."""
        for d in surfaced:
            if d not in self.ledger["surfaced"]:
                self.ledger["surfaced"].append(d)
        for d in opened:
            if d not in self.ledger["opened"]:
                self.ledger["opened"].append(d)
        for d, nums in (pages or {}).items():
            got = set(self.ledger["pages"].get(d, [])) | set(nums)
            self.ledger["pages"][d] = sorted(got)
        for d, spans in (windows or {}).items():
            have = self.ledger["windows"].setdefault(d, [])
            have += [list(x) for x in spans if list(x) not in have]
        self._save_ledger()

    def reset_ledger(self):
        self.ledger = {"surfaced": [], "opened": [], "pages": {}, "windows": {}}
        self._save_ledger()

    # -- helpers ---------------------------------------------------------------------
    def doc(self, did):
        if did not in self.docs:
            raise KeyError("no record %s in this index (ids look like doc-0a1b2c3d4e)" % did)
        return self.docs[did]

    def topic(self, tid):
        if tid not in self.topics:
            raise KeyError("no topic %s; orient lists the top topics, and ids run T, T.1, T.1.2" % tid)
        return self.topics[tid]

    def topics_of(self, did):
        return [t for t in sorted(self.topics) if did in self.topics[t]["docs"]]

    def chunk_terms(self):
        if self._terms is None:
            pages = {d["doc_id"]: dict((int(n), t) for n, t in d["pages"]) for d in self.ix["docs"]}
            self._terms = [Counter(ix.search_terms(pages[did][p][a:b])) for did, p, a, b in self.chunks]
        return self._terms

    def page_text(self, did, page):
        return dict((int(n), t) for n, t in self.doc(did)["pages"])[page]

    def fresh(self, did):
        """'' when the source still hashes to the indexed bytes, else the warning line."""
        d = self.doc(did)
        p = Path(d["path"]) if Path(d["path"]).is_absolute() else ix.ROOT / d["path"]
        if not p.exists():
            return "warning: %s is no longer at %s; the text below is the index's copy" % (d["name"], d["path"])
        if hashlib.sha256(p.read_bytes()).hexdigest() != d["sha256"]:
            return "warning: %s changed since the index was built; rebuild before quoting" % d["name"]
        return ""

    def blank_pages(self, dids):
        out = {}
        for did in dids:
            nums = [int(n) for n, t in self.doc(did)["pages"] if len("".join(t.split())) < pm.EMPTY_PAGE]
            if nums:
                out[did] = nums
        return out


def _line(d):
    return "%s  %s  (%d p.)  %s" % (d["doc_id"], d["name"], len(d["pages"]), d["title"][:70])


def _scope_docs(c, scope):
    if scope in c.topics:
        return c.topics[scope]["docs"], "topic %s" % scope
    if scope in c.docs:
        return [scope], "record %s" % scope
    raise KeyError("scope %r is neither a topic id (T, T.1, ...) nor a record id (doc-...); "
                   "orient lists the topics" % scope)


def _topic_line(c, tid):
    t = c.topic(tid)
    pages = sum(len(c.doc(d)["pages"]) for d in t["docs"])
    bits = ["%s  %d records, %d pages" % (tid, len(t["docs"]), pages),
            "terms: " + ", ".join(t["label"])]
    if t["phrases"]:
        bits.append("phrases: " + "; ".join(t["phrases"]))
    if t["children"]:
        bits.append("%d subtopics" % len(t["children"]))
    if t["unplaced"]:
        bits.append("%d unplaced" % len(t["unplaced"]))
    return " | ".join(bits)


def _names(c, dids, keep=8):
    by_docs = Counter()
    for d in dids:
        by_docs.update({n for n, _ in c.doc(d)["names"]})
    floor = 2 if len(dids) > 1 else 1
    return [n for n, k in sorted(by_docs.items(), key=lambda kv: (-kv[1], kv[0])) if k >= floor][:keep]


# --------------------------------------------------------------------------- orient ----

def orient(c, top=10):
    ixd, root = c.ix, c.topics.get("T")
    pages = sum(len(d["pages"]) for d in ixd["docs"])
    methods = Counter(d["method"] for d in ixd["docs"])
    blank = c.blank_pages(c.docs)
    out = [NAV, "corpus %s | built %s from %s | tree fingerprint %s" % (
        ixd["name"], ixd["built"], ", ".join(ixd["roots"]), ixd["fingerprint"]),
        "%d records, %d pages, %d chunks | text layer via %s" % (
            len(ixd["docs"]), pages, len(c.chunks), ", ".join("%s %d" % kv for kv in sorted(methods.items())))]
    if blank:
        n = sum(len(v) for v in blank.values())
        out.append("no text layer: %d pages in %d records (a search cannot see them; card each before "
                   "trusting a zero): %s" % (n, len(blank), ", ".join(c.doc(d)["name"] for d in sorted(blank))[:400]))
    if ixd["skipped"]:
        out.append("not indexed: %d files (%s)" % (len(ixd["skipped"]), "; ".join(
            "%s, %s" % (Path(s["path"]).name, s["reason"]) for s in ixd["skipped"][:6])))
    if ixd["duplicates"]:
        out.append("byte-identical copies, indexed once: %d" % len(ixd["duplicates"]))
    if ixd.get("companions"):
        out.append("captures beside their source record (reading both reads one record twice; doc_card "
                   "names the partner): %d" % len(ixd["companions"]))
    if not root:
        out.append("no topic tree: no record had text to build one from")
        return "\n".join(out)
    names = _names(c, root["docs"])
    if names:
        out.append("capitalized names in two records or more (heuristic, not identity): " + ", ".join(names))
    out.append("")
    if root["children"]:
        out.append("top topics (%s):" % root["split_note"] if root["split_note"] else "top topics:")
        out += ["  " + _topic_line(c, t) for t in root["children"][:top]]
    else:
        out.append("one topic (%s); search scope T or card the records" % root["split_note"])
    if root["unplaced"]:
        out.append("")
        out.append("UNPLACED at the root: %d records no topic kept. Odd records are where the anomaly lane "
                   "starts; open them on purpose:" % len(root["unplaced"]))
        out += ["  " + _line(c.doc(d)) for d in root["unplaced"][:12]]
        if len(root["unplaced"]) > 12:
            out.append("  (+%d more: topic_card T)" % (len(root["unplaced"]) - 12))
    out += ["", "next: topic_card <id> to see a topic; search_within <id> <query> to narrow; coverage at "
            "any time for what has been opened"]
    return "\n".join(out)


# --------------------------------------------------------------------------- topics ----

def _best_chunk(c, did, terms):
    """(page, start, end) of the record's chunk holding the most of ``terms``; ties go to the first."""
    best, score = None, -1
    for k in c.by_doc.get(did, []):
        s = sum(c.chunk_terms()[k].get(t, 0) for t in terms)
        if s > score:
            best, score = c.chunks[k][1:], s
    return best


def _snippet(text, terms=(), width=SNIP):
    low = text.lower()
    hits = [low.find(t) for t in terms if low.find(t) >= 0]
    at = min(hits) if hits else 0
    a = max(0, at - width // 3)
    return " ".join(text[a:a + width].split())


def _representatives(c, t):
    """(central, diverse, outlier) record ids by each record's similarity to the topic's centre,
    recorded at build: the two closest, up to three spread across the middle, and the furthest."""
    sc = t.get("scores", {})
    ranked = sorted(t["docs"], key=lambda d: (-sc.get(d, 0.0), d))
    if len(ranked) <= 3:
        return ranked, [], []
    middle = ranked[2:-1]
    return ranked[:2], middle[::max(1, len(middle) // 3)][:3], [ranked[-1]]


def topic_card(c, tid):
    t = c.topic(tid)
    parts = tid.split(".")
    out = [NAV, CARD_WARN, _topic_line(c, tid),
           "path: " + " > ".join(".".join(parts[:k]) for k in range(1, len(parts) + 1))
           + " | coherence %.2f" % t["coherence"]]
    if t["contrast"]:
        out.append("sets it apart from its siblings: " + ", ".join(t["contrast"]))
    names = _names(c, t["docs"])
    if names:
        out.append("capitalized names (heuristic, not identity): " + ", ".join(names))
    if t["children"]:
        out += ["", "subtopics:"] + ["  " + _topic_line(c, ch) for ch in t["children"]]
    central, diverse, outlier = _representatives(c, t)
    out.append("")
    out.append("representative records (open with doc_card):")
    for why, ids in (("central", central), ("diverse", diverse), ("outlier", outlier)):
        for d in ids:
            out.append("  [%s] %s" % (why, _line(c.doc(d))))
            spot = _best_chunk(c, d, t["label"])
            if spot:
                p, a, b = spot
                out.append("      p. %d: \"%s\"" % (p, _snippet(c.page_text(d, p)[a:b], t["label"], 160)))
    if t["unplaced"]:
        out += ["", "UNPLACED here (no subtopic kept them; open them on purpose):"]
        out += ["  " + _line(c.doc(d)) for d in t["unplaced"][:10]]
    rest = [d for d in t["docs"] if d not in central + diverse + outlier + t["unplaced"]]
    if rest and not t["children"]:
        out += ["", "the other %d records in this topic:" % len(rest)] + ["  " + _line(c.doc(d)) for d in rest[:25]]
        if len(rest) > 25:
            out.append("  (+%d more: search_within %s <query>)" % (len(rest) - 25, tid))
    c.note(surfaced=central + diverse + outlier)
    return "\n".join(out)


def expand_topic(c, tid):
    t = c.topic(tid)
    if not t["children"]:
        return topic_card(c, tid)
    out = [NAV, CARD_WARN, _topic_line(c, tid), ""]
    shown = []
    for ch in t["children"]:
        ct = c.topic(ch)
        central, _, _ = _representatives(c, ct)
        out.append(_topic_line(c, ch))
        if ct["contrast"]:
            out.append("  apart from its siblings by: " + ", ".join(ct["contrast"]))
        out += ["  e.g. " + _line(c.doc(d)) for d in central[:2]]
        shown += central[:2]
    if t["unplaced"]:
        out += ["", "UNPLACED here: " + ", ".join(c.doc(d)["name"] for d in t["unplaced"][:10])]
    c.note(surfaced=shown)
    return "\n".join(out)


# --------------------------------------------------------------------------- search ----

def _bm25(c, ks, q):
    tfs = c.chunk_terms()
    n = len(ks) or 1
    lens = {k: sum(tfs[k].values()) for k in ks}
    avg = (sum(lens.values()) / n) or 1.0
    df = Counter()
    for k in ks:
        df.update({t for t in q if tfs[k].get(t)})
    scores = {}
    for k in ks:
        s = 0.0
        for t in q:
            f = tfs[k].get(t, 0)
            if f:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * lens[k] / avg))
        if s > 0:
            scores[k] = s
    return scores


def _diversify(ranked, c):
    """Best chunk of each record first, in score order; then the rest. A record with ten strong
    chunks cannot crowd out the one other record that matches."""
    first, rest, seen = [], [], set()
    for k, s in ranked:
        did = c.chunks[k][0]
        (rest if did in seen else first).append((k, s))
        seen.add(did)
    return first + rest


def search_within(c, scope, query, limit=SEARCH_DEFAULT):
    limit = max(1, min(int(limit or SEARCH_DEFAULT), SEARCH_CAP))
    dids, label = _scope_docs(c, scope)
    q = list(dict.fromkeys(ix.search_terms(query)))
    want = set(dids)
    ks = [k for k, ch in enumerate(c.chunks) if ch[0] in want]
    scores = _bm25(c, ks, q)
    phrase = norm(query) if len(q) > 1 else ""
    for k in scores:                     # the whole phrase in a chunk outranks the words scattered
        did, p, a, b = c.chunks[k]
        if phrase and phrase in _norm_map(c.page_text(did, p)[a:b])[0]:
            scores[k] *= 1.5
    ranked = _diversify(sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])), c)
    hit_docs = sorted({c.chunks[k][0] for k in scores})
    out = [NAV, "search %s for \"%s\" | terms: %s | BM25 over %d chunks in %d records" % (
        label, query, ", ".join(q), len(ks), len(dids))]
    if scope == "T":
        out.append("warning: a whole-corpus search was asked for; a topic scope reads less")
    for r, (k, s) in enumerate(ranked[:limit], 1):
        did, p, a, b = c.chunks[k]
        text = c.page_text(did, p)[a:b]
        found = [t for t in q if c.chunk_terms()[k].get(t)]
        exact = " | exact phrase" if phrase and phrase in _norm_map(text)[0] else ""
        out.append("%2d. %s  %s  p. %d  chars %d-%d  score %.2f%s | matched: %s" % (
            r, did, c.doc(did)["name"], p, a, b, s, exact, ", ".join(found)))
        out.append("    \"%s\"" % _snippet(text, [phrase] + found if exact else found))
        out.append("    read_window %s %d %d %d" % (did, p, a, b))
    out.append("")
    out.append("hits in %d of %d records in scope (%d chunks matched; %d shown)" % (
        len(hit_docs), len(dids), len(scores), min(limit, len(ranked))))
    misses = sorted((d for d in dids if d not in hit_docs), key=lambda d: c.doc(d)["name"])
    if misses:
        out.append("no hit in %d records: %s" % (len(misses), ", ".join(
            c.doc(d)["name"] for d in misses[:12]) + (" (+%d more)" % (len(misses) - 12) if len(misses) > 12 else "")))
    blank = c.blank_pages(dids)
    if blank:
        out.append("VOID ZERO: %d pages in %d records in scope have no text layer, so this search could not "
                   "see them: %s. Card or OCR them before reading a zero as an absence." % (
                       sum(len(v) for v in blank.values()), len(blank),
                       "; ".join("%s %s" % (c.doc(d)["name"], pm._runs(v)[0] + ("..." if len(pm._runs(v)) > 1 else ""))
                                 for d, v in sorted(blank.items())[:6])))
    if c.log:
        c.log.record("corpus_map:%s" % c.ix["name"], "scope=%s | %s" % (scope, query), n_results=len(hit_docs),
                     match_rule="token",
                     note="%d chunks matched in %d of %d records; %d pages unsearchable" % (
                         len(scores), len(hit_docs), len(dids), sum(len(v) for v in blank.values())))
    c.note(surfaced=[c.chunks[k][0] for k, _ in ranked[:limit]])
    return "\n".join(out)


# ------------------------------------------------------------------- cards and reads ----

def doc_card(c, did, terms=(), max_rows=60):
    d = c.doc(did)
    out = [NAV]
    warn = c.fresh(did)
    if warn:
        out.append(warn)
    out.append("record %s | topics: %s | path %s" % (did, " > ".join(c.topics_of(did)) or "(none)", d["path"]))
    dups = [x["path"] for x in c.ix["duplicates"] if x["same_as"] == did]
    if dups:
        out.append("byte-identical copies: " + ", ".join(dups))
    for cap, src in c.ix.get("companions", []):
        if did == cap:
            out.append("capture of: %s %s" % (src, c.doc(src)["name"]))
        elif did == src:
            out.append("captured as: %s %s" % (cap, c.doc(cap)["name"]))
    sig = []
    for label, key in (("dates", "dates"), ("amounts", "amounts"), ("emails", "emails")):
        if d[key]:
            sig.append("%s: %s" % (label, ", ".join(d[key][:6])))
    if d["names"]:
        sig.append("capitalized names (heuristic): " + ", ".join(n for n, _ in d["names"][:8]))
    out += sig
    out.append(pm.card(IndexedDoc(d), list(terms), max_rows))
    out.append("next: read_pages %s <pages> | read_window %s <page> <start> <end>" % (did, did))
    c.note(surfaced=[did], opened=[did])
    return "\n".join(out)


def read_pages(c, did, spec, max_chars=None):
    doc = IndexedDoc(c.doc(did))
    text, err = pm.read_pages(doc, spec, pm.clamp(max_chars or pm.PAGE_DEFAULT, pm.PAGE_CAP))
    if err:
        raise KeyError(err)
    text = text.replace("read --pages ", "read_pages %s " % did)
    warn = c.fresh(did)
    cut = re.search(r"\[cut at [\d,]+ characters in p\. (\d+);", text)
    whole = [n for n in pm.parse_pages(spec) if "[page %d]" % n in text and not (cut and int(cut.group(1)) == n)]
    c.note(opened=[did], pages={did: whole},
           windows={did: [[int(cut.group(1)), 0, -1]]} if cut else None)
    return (warn + "\n" if warn else "") + text


def read_window(c, did, page, start, end, max_chars=None):
    doc = IndexedDoc(c.doc(did))
    max_chars = pm.clamp(max_chars or pm.WINDOW_DEFAULT, pm.WINDOW_CAP)
    _, starts = doc.joined()
    off = dict((n, o) for o, n in starts)
    if int(page) not in off:
        raise KeyError("%s has no p. %s" % (did, page))
    plen = len(c.page_text(did, int(page)))
    start, end = max(0, int(start)), min(plen, int(end))
    if end <= start:
        raise KeyError("an empty span: chars %s-%s on p. %s" % (start, end, page))
    end = min(end, start + max_chars)            # a span wider than the cap is cut to it
    body, at, width = pm.window(doc, off[int(page)] + start, off[int(page)] + end, max_chars)
    warn = c.fresh(did)
    c.note(opened=[did], windows={did: [[int(page), start, end]]})
    return ((warn + "\n" if warn else "") + "%s | p. %d chars %d-%d | text layer via %s | sha256 %s\n%s\n"
            "[window: %s characters; widen with max_chars up to %s, or read_pages %s %d]" % (
                doc.path.name, at, start, end, doc.method, doc.sha256, body, format(width, ","),
                format(pm.WINDOW_CAP, ","), did, at))


def coverage(c):
    led, total = c.ledger, len(c.docs)
    full = [d for d in led["opened"] if set(led["pages"].get(d, [])) >= {int(n) for n, _ in c.doc(d)["pages"]}]
    out = ["coverage of corpus %s (tree %s)" % (c.ix["name"], c.ix["fingerprint"]),
           "Read: %d of %d (%d in full)" % (len(led["opened"]), total, len(full)),
           "surfaced in a card or a search: %d of %d records" % (len(led["surfaced"]), total)]
    never = [d for d in c.docs if d not in led["surfaced"] and d not in led["opened"]]
    if never:
        out.append("never surfaced: %d records%s" % (len(never), (": " + ", ".join(c.doc(d)["name"] for d in never[:10])
                                                                    + (" (+%d)" % (len(never) - 10) if len(never) > 10 else ""))))
    seen = [d for d in led["surfaced"] if d not in led["opened"]]
    if seen:
        out.append("surfaced, never opened: " + ", ".join(c.doc(d)["name"] for d in seen[:10])
                   + (" (+%d)" % (len(seen) - 10) if len(seen) > 10 else ""))
    for d in led["opened"]:
        nums, wins = led["pages"].get(d, []), led.get("windows", {}).get(d, [])
        bits = ["pages read whole %s of %d" % (", ".join(pm._runs(nums)) or "none", len(c.doc(d)["pages"]))]
        if wins:
            bits.append("%d window(s) on %s" % (len(wins), ", ".join(pm._runs(sorted({w[0] for w in wins})))))
        out.append("  opened %s: %s" % (c.doc(d)["name"], "; ".join(bits)))
    out.append("the Read figure is the search record's Read column (lt-research-triage)")
    return "\n".join(out)
