"""tools/corpus_map: FieldGuide's orient, narrow and read stages over a folder of held records, in the
standard library (on the maintainer's "take a look at the poster and proceed").

A synthetic corpus under tmp_path: three families of six records with disjoint vocabularies, one odd
record, a page-marked capture whose second page has no text layer, a house capture naming its
source, a byte-identical copy, an image, and one long record that splits into many chunks. The
properties held: the tree is deterministic and never mixes families; an odd record is listed, not
dropped; a search needs a scope, spreads its hits across records, prints its zero and names the
pages it could not see; the readers are capped; the ledger counts a record read in full only when
every page was read whole; every search is one search-log row. no live data (no live canon)."""
import csv
import json

import pytest

from tools.corpus_map import index as ix
from tools.corpus_map import query as qy

FAMILIES = {
    "registry": "secretary state charter registered agent annual report domicile officer limited liability filing "
                "status active articles organization incorporator",
    "procure": "procurement contract bid vendor affidavit invoice payment purchase order award solicitation "
               "quote specification tender buyer",
    "email": "reply forwarded message subject meeting schedule camera footage request thanks regards sent "
             "inbox attachment cc",
}


def _text(words, n, seed):
    """n words cycling through the whole family vocabulary (a step coprime to its length)."""
    ws = words.split()
    return " ".join(ws[(seed + k * 7) % len(ws)] for k in range(n))


@pytest.fixture
def corpus(tmp_path):
    d = tmp_path / "records"
    d.mkdir()
    for fam, words in FAMILIES.items():
        for i in range(1, 7):
            body = _text(words, 90, i) + " " + "%s-entity-%d" % (fam, i)
            if fam == "procure" and i == 3:
                body += ". The blue heron easement was never disclosed."
            (d / ("%s-%d.txt" % (fam, i))).write_text("%s record %d\n%s\n" % (fam.title(), i, body), encoding="utf-8")
    (d / "odd-astronomy.txt").write_text("Telescope nebula galaxy quasar orbit comet asteroid " * 12, encoding="utf-8")
    (d / "scan-capture.txt").write_text("[page 1]\n" + _text(FAMILIES["registry"], 60, 9) +
                                        "\n[page 2]\n\n[page 3]\nfootage turbine footage turbine footage turbine\n", encoding="utf-8")
    (d / "capture-of-procure-1.txt").write_text(
        "RETRIEVAL CAPTURE (text layer of the companion record)\nsource: procure-1.txt (same folder)\n---\n"
        + _text(FAMILIES["procure"], 40, 1), encoding="utf-8")
    (d / "copy-of-email-2.txt").write_bytes((d / "email-2.txt").read_bytes())
    (d / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    para = "The turbine contract turbine schedule turbine invoice. " * 34
    (d / "long-turbine.txt").write_text("Turbine file\n" + "\n\n".join([para] * 4), encoding="utf-8")
    data = ix.build([d], "probe")
    path = ix.save(data, tmp_path / "work" / "probe" / "index.json")
    return qy.Corpus.open(path), data, d


def _family(c, did):
    return c.doc(did)["name"].split("-")[0]


def test_the_tree_is_deterministic_and_never_mixes_families(corpus, tmp_path):
    c, data, d = corpus
    again = ix.build([d], "probe")
    assert again["fingerprint"] == data["fingerprint"] and again["topics"] == data["topics"]
    for tid in data["topics"]["T"]["children"]:
        fams = {_family(c, x) for x in c.topic(tid)["docs"]} & set(FAMILIES)
        assert len(fams) <= 1, (tid, fams)


def test_an_odd_record_is_listed_not_dropped(corpus):
    c, data, _ = corpus
    odd = next(x["doc_id"] for x in data["docs"] if x["name"] == "odd-astronomy.txt")
    placed = {x for tid in data["topics"]["T"]["children"] for x in c.topic(tid)["docs"]}
    assert odd in data["topics"]["T"]["unplaced"] and odd not in placed
    out = qy.orient(c)
    assert out.startswith(qy.NAV) and "UNPLACED at the root" in out and "odd-astronomy.txt" in out


def test_orient_names_skipped_files_copies_captures_and_textless_pages(corpus):
    c, data, _ = corpus
    out = qy.orient(c)
    assert "not indexed: 1 files (photo.png" in out
    assert "byte-identical copies, indexed once: 1" in out
    assert "captures beside their source record" in out
    assert "no text layer: 1 pages in 1 records" in out and "scan-capture.txt" in out
    assert data["fingerprint"] in out


def test_search_needs_a_known_scope(corpus):
    c, _, _ = corpus
    with pytest.raises(KeyError, match="neither a topic id"):
        qy.search_within(c, "everything", "turbine")
    assert "a whole-corpus search was asked for" in qy.search_within(c, "T", "turbine")


def test_a_known_answer_ranks_first_and_a_scope_excludes_it(corpus):
    c, data, _ = corpus
    out = qy.search_within(c, "T", "blue heron easement")
    first = next(ln for ln in out.splitlines() if ln.startswith(" 1. "))
    assert "procure-3.txt" in first and "exact phrase" in first
    reg = next(t for t in data["topics"]["T"]["children"]
               if {_family(c, x) for x in c.topic(t)["docs"]} & {"registry"})
    miss = qy.search_within(c, reg, "blue heron easement")
    assert "hits in 0 of" in miss and "no hit in" in miss


def test_hits_spread_across_records(corpus):
    c, _, _ = corpus
    out = qy.search_within(c, "T", "turbine", limit=2)
    ranks = [ln for ln in out.splitlines() if ln[:3].strip().rstrip(".").isdigit()]
    assert len(ranks) == 2
    assert "long-turbine.txt" in ranks[0] and "scan-capture.txt" in ranks[1]
    assert len([k for k in c.by_doc[next(x for x in c.docs if c.doc(x)["name"] == "long-turbine.txt")]]) > 2


def test_a_zero_names_the_pages_the_search_could_not_see(corpus):
    c, _, _ = corpus
    out = qy.search_within(c, "T", "zeppelin")
    assert "hits in 0 of" in out
    assert "VOID ZERO: 1 pages in 1 records" in out and "scan-capture.txt p. 2" in out


def test_every_search_is_one_search_log_row(corpus):
    c, _, _ = corpus
    qy.search_within(c, "T", "turbine")
    qy.search_within(c, "T", "zeppelin")
    with open(c.log.path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["query"] for r in rows] == ["scope=T | turbine", "scope=T | zeppelin"]
    assert rows[0]["source"] == "corpus_map:probe" and rows[1]["verdict"] == "empty"


def test_the_window_is_capped_even_when_the_span_is_wider(corpus):
    c, _, _ = corpus
    did = next(x for x in c.docs if c.doc(x)["name"] == "long-turbine.txt")
    out = qy.read_window(c, did, 1, 0, 5000, max_chars=900)
    assert "[window: 900 characters" in out and out.splitlines()[1] == "[page 1]"
    assert "sha256 " + c.doc(did)["sha256"] in out.splitlines()[0]


def test_the_ledger_counts_in_full_only_for_whole_pages(corpus):
    c, _, _ = corpus
    scan = next(x for x in c.docs if c.doc(x)["name"] == "scan-capture.txt")
    long = next(x for x in c.docs if c.doc(x)["name"] == "long-turbine.txt")
    qy.read_window(c, long, 1, 0, 400)
    assert "Read: 1 of %d (0 in full)" % len(c.docs) in qy.coverage(c)
    qy.read_pages(c, scan, "1-3")
    cov = qy.coverage(c)
    assert "Read: 2 of %d (1 in full)" % len(c.docs) in cov
    assert "never surfaced:" in cov
    again = qy.Corpus.open(c.path)                      # the ledger survives a new process
    assert "Read: 2 of" in qy.coverage(again)
    again.reset_ledger()
    assert "Read: 0 of" in qy.coverage(again)


def test_a_cut_page_is_not_read_whole(corpus):
    c, _, _ = corpus
    long = next(x for x in c.docs if c.doc(x)["name"] == "long-turbine.txt")
    out = qy.read_pages(c, long, "1", max_chars=500)
    assert "read_pages %s 1-1" % long in out
    assert "(0 in full)" in qy.coverage(c)


def test_doc_card_names_the_capture_pair_topics_and_a_changed_source(corpus):
    c, _, d = corpus
    cap = next(x for x in c.docs if c.doc(x)["name"] == "capture-of-procure-1.txt")
    src = next(x for x in c.docs if c.doc(x)["name"] == "procure-1.txt")
    assert "capture of: %s procure-1.txt" % src in qy.doc_card(c, cap)
    card = qy.doc_card(c, src)
    assert card.startswith(qy.NAV) and "captured as: %s" % cap in card and "topics: T" in card
    (d / "procure-1.txt").write_text("edited after the build", encoding="utf-8")
    assert "changed since the index was built" in qy.doc_card(c, src)


def test_a_provenance_note_that_lists_files_is_not_a_capture(tmp_path):
    d = tmp_path / "r"
    d.mkdir()
    (d / "a.txt").write_text("alpha record", encoding="utf-8")
    (d / "notes.md").write_text("# provenance\n| a.txt | the alpha record |\n", encoding="utf-8")
    assert ix.build([d], "x")["companions"] == []


def test_topic_cards_carry_the_interpretation_warning(corpus):
    c, data, _ = corpus
    tid = data["topics"]["T"]["children"][0]
    card = qy.topic_card(c, tid)
    assert qy.CARD_WARN in card and "representative records" in card
    assert qy.CARD_WARN in qy.expand_topic(c, "T")
    with pytest.raises(KeyError, match="no topic"):
        qy.topic_card(c, "T.9.9")


def test_the_index_is_json_and_versioned(corpus, tmp_path):
    _, data, _ = corpus
    raw = json.loads((tmp_path / "work" / "probe" / "index.json").read_text(encoding="utf-8"))
    assert raw["format"] == ix.FORMAT and raw["fingerprint"] == data["fingerprint"]
    raw["format"] = "something-else"
    (tmp_path / "bad.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(SystemExit, match="rebuild"):
        ix.load_index(tmp_path / "bad.json")


def test_a_link_in_an_indexed_folder_is_listed_as_skipped_and_never_read(tmp_path):
    """is_file() follows a link, so a link in a held folder put its target's text,
    from outside the folder, into the index. A link is skipped by name; a Windows junction counts."""
    import os
    import subprocess
    d, outside = tmp_path / "records", tmp_path / "outside"
    d.mkdir()
    (outside / "deep").mkdir(parents=True)
    (d / "kept.txt").write_text("Registry record\nsecretary state charter registered agent\n", encoding="utf-8")
    (outside / "creds.txt").write_text("zanzibarquokka private note\n", encoding="utf-8")
    (outside / "deep" / "more.txt").write_text("zanzibarquokka again\n", encoding="utf-8")
    made = []
    try:
        (d / "file_link.txt").symlink_to(outside / "creds.txt")
        (d / "dir_link").symlink_to(outside, target_is_directory=True)
        made += ["file_link.txt", "dir_link"]
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt" and subprocess.run(["cmd", "/c", "mklink", "/J", str(d / "junction"), str(outside)],
                                          capture_output=True).returncode == 0:
        made.append("junction")
    if not made:
        pytest.skip("this platform can make neither a symlink nor a junction")
    try:
        data = ix.build([d], "links")
        assert [x["name"] for x in data["docs"]] == ["kept.txt"]
        assert "zanzibarquokka" not in json.dumps(data)
        skipped = {x["path"].rsplit("/", 1)[-1]: x["reason"] for x in data["skipped"]}
        assert set(skipped) == set(made) and all("link" in r for r in skipped.values())
    finally:
        if "junction" in made:
            os.rmdir(d / "junction")
