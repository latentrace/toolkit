"""Drafting open-format claims from a delivered package (wt/dossier/ledger_claims.py).

Frozen fixture only: tests/fixtures/ledger_claims/ holds a fictional briefing, the
.quotes.json that wt.checkers.quotes.bind wrote for it, and the three source texts it binds to.
"""
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from wt.dossier import ledger_claims as lc

FIX = Path(__file__).resolve().parent / "fixtures" / "ledger_claims"
BRIEF = FIX / "brief.md"
TOOL = Path(__file__).resolve().parents[1] / "tools" / "ledger_claims.py"
NOW = "2026-10-24T12:00:00+00:00"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture()
def built():
    return lc.build(BRIEF, now=NOW)


# ---------------------------------------------------------------- parsing

def test_ledger_rows():
    rows = lc.parse_ledger(BRIEF.read_text(encoding="utf-8"))
    assert sorted(rows) == ["X1-14", "X1-21", "X1-30"]
    r = rows["X1-21"]
    assert r.record == "Board of Commissioners minutes, June 14, 2022"
    assert r.url == "https://example.org/minutes/2022-06-14.pdf"
    assert r.custodian == "Example County Board of Commissioners" and r.date == "June 14, 2022"


def test_sentences_skip_structure_and_keep_abbreviations():
    sents = lc.iter_sentences(BRIEF.read_text(encoding="utf-8"))
    texts = [s.text for s in sents]
    assert not any(t.startswith("|") or t.startswith("#") or "meta:" in t for t in texts)
    assert any(t.startswith("Jorgen Doe Jr. joined the firm") for t in texts)        # "Jr." is not a stop
    tail = [t for t in texts if t.startswith("The contract ran")][0]
    assert tail.endswith("[Primary, X1-21]")                       # a chip after the stop moves back
    assert all(s.section for s in sents if "[" in s.text)


def test_chips_split_on_semicolons_and_keep_descriptors():
    ledger = lc.parse_ledger(BRIEF.read_text(encoding="utf-8"))
    cites, raws = lc.parse_chips("x [Primary, X1-14; Secondary, X1-30] y [Secondary, Example Ledger, X1-30]", ledger)
    assert [(c.label, c.ids, c.descriptors) for c in cites] == [
        ("Primary", ["X1-14"], []), ("Secondary", ["X1-30"], []),
        ("Secondary", ["X1-30"], ["Example Ledger"])]
    assert len(raws) == 2


@pytest.mark.parametrize("text,iso", [
    ("June 14, 2022", "2022-06-14"), ("March 2021", "2021-03"), ("2021", "2021"),
    ("2021-03-02", "2021-03-02"), ("undated", None), ("Sept. 9, 2025", None),
    ("September 11 and 15, 2025", "2025-09-15"), ("read October 7 and 8, 2026", "2026-10-08"),
    ("October 1 to November 12, 2025", "2025-11-12"), ("May 3 and June 9, 2024", "2024-06-09"),
    ("sold January 14 and January 28, 2026", "2026-01-28"), ("November 2024 to March 2025", "2025-03")])
def test_iso_date(text, iso):
    assert lc.iso_date(text) == iso


def test_statement_drops_chips_and_markdown():
    s = lc.statement_of('The *board* voted "to award" [Primary, X1-21] per [the minutes](https://x.org).')
    assert s == 'The board voted "to award" per the minutes.'


# ---------------------------------------------------------------- build

def test_build_converts_only_what_the_inputs_support(built):
    assert built.chipped == 11
    assert [c["claim_id"] for c in built.claims] == ["X1-CLM0001", "X1-CLM0002", "X1-CLM0003", "X1-CLM0004"]
    reasons = " | ".join(t.reasons for t in built.todo)
    for needle in ("a cite has no source id", "cites 2 sources", "inference", "allegation",
                   "absence wording", "no bound quote", "not in the source ledger: X1-99"):
        assert needle in reasons
    assert len(built.todo) == 7


def test_claims_carry_the_binding(built):
    receipt = json.loads((FIX / "brief.quotes.json").read_text(encoding="utf-8"))
    by_quote = {r["quote"]: r for r in receipt["rows"]}
    c = built.claims[0]
    ev = c["evidence"][0]
    row = by_quote[ev["excerpt"]]
    assert ev["span"] == {"start": row["start"], "end": row["end"], "text_sha256": row["source_sha256"],
                          "span_hash": row["span_hash"], "provenance": "native"}
    assert ev["sha256"] == row["source_sha256"] and ev["held"] is True
    assert ev["relation"] == "originating" and c["source_strength"] == "primary"
    assert ev["record_date"] == "2022-06-14" and c["time"]["as_of"] == "2022-06-14"
    assert "[" not in c["statement"]


def test_secondary_claim_names_the_outlet(built):
    c = built.claims[1]
    assert c["source_strength"] == "secondary" and c["evidence"][0]["relation"] == "reporting"
    assert c["attributed_to"]["party"] == "Example Ledger"


def test_nothing_is_approved_and_every_claim_is_stamped(built):
    for c in built.claims:
        assert c["review"]["human_review"] == {"status": "pending"}
        lt = c["ext"]["latent_trace"]
        assert lt["batch"] == "brief@" + NOW and lt["hash_basis"] == "bound text capture"


def test_source_map_points_at_the_bound_files(built):
    assert {k: Path(v).name for k, v in built.source_map.items()} == {
        "X1-14": "X1-14_registration.txt", "X1-21": "X1-21_minutes.txt", "X1-30": "X1-30_ledger.txt"}
    assert built.conflicts == []


def test_build_is_read_only(tmp_path):
    before = {p: _sha(p) for p in FIX.rglob("*") if p.is_file()}
    res = lc.build(BRIEF, now=NOW)
    lc.write(res, tmp_path, "brief")
    assert before == {p: _sha(p) for p in FIX.rglob("*") if p.is_file()}


def test_write_outputs(tmp_path, built):
    paths = lc.write(built, tmp_path, "brief")
    lines = paths["claims"].read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4 and all(json.loads(x)["type"] == "claim" for x in lines)
    todo = list(csv.DictReader(paths["todo"].open(encoding="utf-8")))
    assert len(todo) == 7 and todo[0]["line"] == "12"
    mapping = json.loads(paths["map"].read_text(encoding="utf-8"))
    for sid, rel in mapping.items():
        assert (tmp_path / rel).resolve().is_file(), sid


def test_previous_keeps_delivered_ids(built):
    prev = [dict(c) for c in built.claims]
    prev[0] = dict(prev[0], claim_id="X1-CLM0040")
    prev = prev[:1]                                   # only the first was delivered
    res = lc.build(BRIEF, previous=prev, now=NOW)
    ids = [c["claim_id"] for c in res.claims]
    assert ids[0] == "X1-CLM0040" and ids[1:] == ["X1-CLM0041", "X1-CLM0042", "X1-CLM0043"]


# ---------------------------------------------------------------- decisions

def test_approve_records_who_and_when(built):
    new, log = lc.approve(built.claims, ["X1-CLM0001"], "evidence", "the maintainer", now=NOW)
    hr = new[0]["review"]["human_review"]
    assert hr["status"] == "approved"
    assert hr["gates"] == [{"gate": "evidence", "status": "approved", "reviewer": "the maintainer", "timestamp": NOW}]
    assert new[1]["review"]["human_review"]["status"] == "pending"
    assert log[0]["claim_id"] == "X1-CLM0001" and log[0]["batch"] == "brief@" + NOW
    with pytest.raises(ValueError):
        lc.approve(built.claims, None, "evidence", " ")


def test_reject_needs_a_reason_and_wins(built):
    with pytest.raises(ValueError):
        lc.reject(built.claims, ["X1-CLM0002"], "evidence", "the maintainer", "because")
    new, log = lc.reject(built.claims, ["X1-CLM0002"], "evidence", "the maintainer", "unreliable_source", now=NOW)
    c = new[1]
    assert c["review"]["human_review"]["status"] == "rejected"
    assert c["ext"]["latent_trace"]["rejection"] == {"gate": "evidence", "reason": "unreliable_source"}
    again, _ = lc.approve(new, ["X1-CLM0002"], "identity", "the maintainer", now=NOW)
    assert again[1]["review"]["human_review"]["status"] == "rejected"   # a rejected gate holds


def test_decision_log_is_append_only(tmp_path, built):
    log_path = tmp_path / "decisions.csv"
    _, log1 = lc.approve(built.claims, ["X1-CLM0001"], "evidence", "the maintainer", now=NOW)
    _, log2 = lc.reject(built.claims, ["X1-CLM0002"], "evidence", "the maintainer", "duplicate", now=NOW)
    lc.append_log(log_path, log1, "a.jsonl")
    first = log_path.read_text(encoding="utf-8")
    lc.append_log(log_path, log2, "b.jsonl")
    text = log_path.read_text(encoding="utf-8")
    assert text.startswith(first)
    rows = list(csv.DictReader(text.splitlines()))
    assert [(r["claim_id"], r["decision"], r["reason"], r["file"]) for r in rows] == [
        ("X1-CLM0001", "approved", "", "a.jsonl"), ("X1-CLM0002", "rejected", "duplicate", "b.jsonl")]


# ---------------------------------------------------------------- the command

def _run(*args):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True)


def test_cli_build_approve_reject(tmp_path):
    out = tmp_path / "out"
    p = _run("build", str(BRIEF), "--out-dir", str(out))
    assert p.returncode == 0
    p.stdout.decode("ascii")                                       # ASCII-only stdout
    assert b"BUILT  4 of 11" in p.stdout
    claims = out / "brief.claims.jsonl"
    approved = tmp_path / "approved.jsonl"
    log_path = out / "decisions.csv"
    assert _run("approve", str(claims), "--by", "the maintainer", "--ids", "X1-CLM0001", "--out", str(approved),
                "--log", str(log_path)).returncode == 0
    assert _run("approve", str(claims), "--by", "the maintainer", "--all", "--out", str(claims)).returncode == 2
    assert _run("approve", str(claims), "--by", "the maintainer", "--ids", "X1-CLM9999", "--out",
                str(tmp_path / "x.jsonl")).returncode == 2
    assert _run("reject", str(approved), "--by", "the maintainer", "--ids", "X1-CLM0002", "--out",
                str(tmp_path / "r.jsonl")).returncode == 2               # no reason
    assert _run("reject", str(approved), "--by", "the maintainer", "--ids", "X1-CLM0002", "--reason", "wrong",
                "--out", str(tmp_path / "r.jsonl"), "--log", str(log_path)).returncode == 0
    log = list(csv.DictReader(log_path.open(encoding="utf-8")))
    assert [r["decision"] for r in log] == ["approved", "rejected"]


def test_extra_ledger_defines_ids_cited_elsewhere(tmp_path):
    annex = tmp_path / "annex.md"
    annex.write_text("| ID | Record | Custodian | Date | Establishes | Status | Location |\n"
                     "| --- | --- | --- | --- | --- | --- | --- |\n"
                     "| X1-99 | [Retainer filing](https://example.org/r.pdf) | Example County Ethics Board "
                     "| April 1, 2021 | The retainer | Reviewed | file 09 |\n"
                     "| X1-21 | Wrong title that must not win | Nobody | 1999 | - | - | - |\n", encoding="utf-8")
    plain_build = lc.build(BRIEF, now=NOW)
    res = lc.build(BRIEF, now=NOW, extra_ledgers=[annex])
    assert not any("not in the source ledger" in t.reasons for t in res.todo)
    first = [c for c in res.claims if c["claim_id"] == "X1-CLM0001"][0]
    assert first["evidence"][0]["title"] == "Board of Commissioners minutes, June 14, 2022"
    # X1-99's quote is bound to the X1-14 registration text: one file, two ids. Neither claim is
    # attributed by rule; both go back to a person, and X1-14's file leaves the source map.
    held = [t for t in res.todo if "the bound file also backs" in t.reasons]
    assert sorted(t.source_ids for t in held) == ["X1-14", "X1-99"]
    assert len(res.claims) == len(plain_build.claims) - 1
    assert "X1-14" not in res.source_map and "X1-99" not in res.source_map


# ---------------------------------------------------------------- bindings read from the record

def _copy_package(tmp_path):
    import shutil
    pkg = tmp_path / "pkg"
    shutil.copytree(FIX, pkg)
    return pkg


def _rewrite_receipt(pkg, edit):
    p = pkg / "brief.quotes.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    edit(data["rows"])
    p.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


def test_excerpt_is_the_records_text_not_the_briefings(tmp_path):
    pkg = _copy_package(tmp_path)
    md = pkg / "brief.md"
    md.write_text(md.read_text(encoding="utf-8").replace(
        '"to award Contract 22-117, road resurfacing, to Bluegate Paving LLC"',
        '"To Award Contract 22-117, road resurfacing, to Bluegate Paving LLC"'), encoding="utf-8")

    def recase(rows):
        for r in rows:
            if r["quote"].startswith("to award"):
                r["quote"] = "To Award Contract 22-117, road resurfacing, to Bluegate Paving LLC"
    _rewrite_receipt(pkg, recase)
    res = lc.build(md, now=NOW)
    ev = res.claims[0]["evidence"][0]
    assert ev["excerpt"] == "to award Contract 22-117, road resurfacing, to Bluegate Paving LLC"
    assert '"To Award Contract' in res.claims[0]["statement"]       # the briefing's words stay its own


def test_stale_binding_goes_to_the_todo_list(tmp_path):
    pkg = _copy_package(tmp_path)
    src = pkg / "sources" / "X1-21_minutes.txt"
    src.write_text("Edited after binding.\n" + src.read_text(encoding="utf-8"), encoding="utf-8")
    res = lc.build(pkg / "brief.md", now=NOW)
    stale = [t for t in res.todo if t.reasons.startswith("binding is stale")]
    assert {t.source_ids for t in stale} == {"X1-21"} and len(stale) == 2
    assert all(e["source_id"] != "X1-21" for c in res.claims for e in c["evidence"])


def test_one_source_bound_to_two_files_is_held(tmp_path):
    pkg = _copy_package(tmp_path)
    extra = pkg / "sources" / "X1-21_copy.txt"
    extra.write_text("Copy. The contract runs for two full construction seasons.\n", encoding="utf-8")
    raw = extra.read_bytes().decode("utf-8")
    phrase = "for two full construction seasons"
    start = raw.index(phrase)
    end = start + len(phrase)

    def move(rows):
        for r in rows:
            if r["quote"] == phrase:
                r.update(source="X1-21_copy.txt", source_path="sources/X1-21_copy.txt",
                         source_sha256=_sha(extra), start=start, end=end,
                         span_hash=lc.spans_hash(start, end, raw[start:end]))
    _rewrite_receipt(pkg, move)
    res = lc.build(pkg / "brief.md", now=NOW)
    held = [t for t in res.todo if "bound to 2 different files" in t.reasons]
    assert len(held) == 2 and {t.source_ids for t in held} == {"X1-21"}
    assert "X1-21" not in res.source_map


def test_prefix_comes_from_the_documents_own_ledger(tmp_path):
    other = tmp_path / "other.md"
    other.write_text("| ID | Record | Custodian | Date | Establishes | Status | Location |\n"
                     "| --- | --- | --- | --- | --- | --- | --- |\n"
                     "| Q7-1 | Other record | Someone | 2020 | x | y | z |\n", encoding="utf-8")
    res = lc.build(BRIEF, now=NOW, extra_ledgers=[other])
    assert all(c["claim_id"].startswith("X1-CLM") for c in res.claims)


def test_span_hash_matches_the_binder():
    from wt.checkers import quotes
    assert lc.spans_hash(3, 9, "abcdef") == quotes.span_hash(3, 9, "abcdef")


# ---------------------------------------------------------------- line endings, bindings and edge cases

def _crlf_package(tmp_path):
    """The fixture with every source text in CRLF line endings, rebound by the real binder, as a
    held text written by Python's text mode on Windows would be."""
    from wt.checkers import quotes
    pkg = _copy_package(tmp_path)
    for p in sorted((pkg / "sources").glob("*.txt")):
        p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    md = pkg / "brief.md"
    quotes.write(md, quotes.bind(md, sorted((pkg / "sources").glob("*.txt"))))
    return pkg, md


def test_a_crlf_source_binds_as_the_binder_reads_it(tmp_path):
    from wt.checkers import quotes
    pkg, md = _crlf_package(tmp_path)
    bound = [r for r in quotes.audit(md) if r.get("source")]
    assert bound and all(r["status"] == "verified" for r in bound)      # the binder's own check holds
    lf = lc.build(BRIEF, now=NOW)
    res = lc.build(md, now=NOW)
    assert not any(t.reasons.startswith("binding is stale") for t in res.todo)
    assert [c["statement"] for c in res.claims] == [c["statement"] for c in lf.claims]
    lf_spans = [e["span"]["start"] for c in lf.claims for e in c["evidence"]]
    crlf_spans = []
    for c in res.claims:
        for e in c["evidence"]:
            sp = e["span"]
            raw = Path(res.source_map[e["source_id"]]).read_bytes().decode("utf-8")
            piece = raw[sp["start"]:sp["end"]]
            # the open format's span indexes the raw decoded file, with the binder's hash formula
            assert lc.spans_hash(sp["start"], sp["end"], piece) == sp["span_hash"]
            assert " ".join(piece.split()) == " ".join(e["excerpt"].split())
            assert "\r" not in e["excerpt"]
            crlf_spans.append(sp["start"])
    # each passage sits below a line break, so its raw offset is past the LF one by one per break
    assert all(c > l for c, l in zip(crlf_spans, lf_spans))


def test_universal_newlines_match_read_text(tmp_path):
    p = tmp_path / "t.txt"
    p.write_bytes(b"a\r\nb\rc\n\r\nd\r")
    raw = p.read_bytes().decode("utf-8")
    text, idx = lc._universal(raw)
    assert text == p.read_text(encoding="utf-8")
    assert len(idx) == len(text) and all(raw[i] in (ch, "\r") for i, ch in zip(idx, text))


def test_a_repeated_sentence_keeps_one_id_per_occurrence(tmp_path):
    pkg = _copy_package(tmp_path)
    md = pkg / "brief.md"
    lines = md.read_text(encoding="utf-8").split("\n")
    at = lines.index("## Source ledger")
    repeat = 'Jorgen Doe Jr. joined the firm "as a paid consultant in early 2023" [Primary, X1-14].'
    lines[at:at] = [repeat, ""]
    md.write_text("\n".join(lines), encoding="utf-8")

    def add(rows):
        src = [r for r in rows if r["quote"] == "as a paid consultant in early 2023"][0]
        rows.append(dict(src, line=at + 1))
    _rewrite_receipt(pkg, add)
    first = lc.build(md, now=NOW)
    ids = [c["claim_id"] for c in first.claims if "paid consultant" in c["statement"]]
    assert len(ids) == 2 and len(set(ids)) == 2
    again = lc.build(md, now=NOW, previous=first.claims)
    assert [c["claim_id"] for c in again.claims] == [c["claim_id"] for c in first.claims]
    assert len({c["claim_id"] for c in again.claims}) == len(again.claims)


def test_previous_ids_follow_the_latest_version():
    prev = [{"claim_id": "X1-CLM0001", "version": 1, "statement": "Old wording."},
            {"claim_id": "X1-CLM0001", "version": 2, "statement": "New wording."},
            {"claim_id": "X1-CLM0002", "version": 1, "statement": "New wording."}]
    got = lc._previous_ids(prev)
    assert got == {lc.norm("New wording."): ["X1-CLM0001", "X1-CLM0002"]}


# ---------------------------------------------------------------- the change notice (BERKELEY-4, 2026-10-26)
# When a delivered claim changes, the partner gets the claim as delivered, the claim now and the
# reason. The Berkeley Protocol's para 35 (p. 15) asks for a standing way to issue corrections.


def _claim(cid, version, statement, sources=("X1-1",), status="current", note=None):
    c = {"type": "claim", "claim_id": cid, "version": version, "status": status, "statement": statement,
         "evidence": [{"source_id": s} for s in sources], "review": {"human_review": {"status": "approved"}}}
    if note is not None:
        c["change_note"] = note
    return c


V1 = [_claim("X1-CLM0001", 1, "Pasha Ltd was formed on March 2, 2019."),
      _claim("X1-CLM0002", 1, "Its director is Ann Roe."),
      _claim("X1-CLM0003", 1, "The filing lists one shareholder.")]


def test_notice_reports_a_revision_with_the_old_row_the_new_row_and_the_reason():
    v2 = [dict(V1[0], status="deprecated"),
          _claim("X1-CLM0001", 2, "Pasha Ltd was formed on March 9, 2019.", ("X1-1", "X1-4"),
                 note="The registry corrected the formation date on October 20, 2026."),
          V1[1], V1[2], _claim("X1-CLM0004", 1, "A new claim.")]
    res = lc.change_notice(V1, v2)
    assert res.problems == []
    assert res.added == ["X1-CLM0004"]
    [c] = res.changes
    assert c == {"claim_id": "X1-CLM0001", "change": "revised",
                 "old_version": 1, "old_statement": "Pasha Ltd was formed on March 2, 2019.", "old_sources": "X1-1",
                 "new_version": 2, "new_statement": "Pasha Ltd was formed on March 9, 2019.",
                 "new_sources": "X1-1, X1-4", "new_status": "current",
                 "reason": "The registry corrected the formation date on October 20, 2026."}


def test_notice_reports_a_withdrawal_by_new_version_or_by_status():
    by_version = V1 + [_claim("X1-CLM0002", 2, "Its director is Ann Roe.", status="withdrawn",
                              note="The registry entry names a different Ann Roe.")]
    [c] = lc.change_notice(V1, by_version).changes
    assert (c["claim_id"], c["change"], c["new_version"]) == ("X1-CLM0002", "withdrawn", 2)
    by_status = [V1[0], dict(V1[1], status="withdrawn", change_note="Withdrawn after the reply."), V1[2]]
    [c] = lc.change_notice(V1, by_status).changes
    assert (c["change"], c["old_version"], c["new_version"], c["reason"]) == (
        "withdrawn", 1, 1, "Withdrawn after the reply.")


def test_a_dropped_or_edited_version_or_a_change_with_no_reason_is_refused():
    dropped = [V1[0], V1[2]]
    assert any("X1-CLM0002 version 1" in p and "missing" in p for p in lc.change_notice(V1, dropped).problems)
    edited = [V1[0], dict(V1[1], statement="Its director is Ann Roe Smythe."), V1[2]]
    assert any("X1-CLM0002 version 1" in p and "edited" in p for p in lc.change_notice(V1, edited).problems)
    no_note = V1 + [_claim("X1-CLM0003", 2, "The filing lists two shareholders.")]
    res = lc.change_notice(V1, no_note)
    assert any("X1-CLM0003" in p and "change_note" in p for p in res.problems)
    blank = V1 + [_claim("X1-CLM0003", 2, "The filing lists two shareholders.", note="  ")]
    assert lc.change_notice(V1, blank).problems


def test_a_status_change_on_an_old_version_is_not_an_edit_and_review_fields_are_ignored():
    v2 = [dict(V1[0], status="deprecated", review={"human_review": {"status": "approved", "gates": []}}),
          _claim("X1-CLM0001", 2, "Pasha Ltd was formed on March 9, 2019.", note="Corrected date."),
          V1[1], V1[2]]
    assert lc.change_notice(V1, v2).problems == []


def test_no_change_means_no_notice_and_earlier_deliveries_count_together():
    res = lc.change_notice(V1, list(V1))
    assert res.changes == [] and res.added == [] and res.problems == []
    v2 = V1 + [_claim("X1-CLM0001", 2, "Pasha Ltd was formed on March 9, 2019.", note="Corrected date.")]
    v3 = v2 + [_claim("X1-CLM0005", 1, "Added in handoff 3.")]
    res = lc.change_notice(V1 + v2, v3)                  # v1 and v2 were both delivered
    assert res.changes == [] and res.added == ["X1-CLM0005"]


def test_notice_files_and_log(tmp_path):
    v2 = V1[:2] + [_claim("X1-CLM0003", 2, "The filing lists two shareholders.", ("X1-2",),
                          note="The amended filing of October 3, 2026 adds a second shareholder.")]
    v2.insert(2, dict(V1[2], status="deprecated"))
    res = lc.change_notice(V1, v2)
    paths = lc.write_notice(res, tmp_path, 2, "Pasha package", now=NOW)
    md = paths["md"].read_text(encoding="utf-8")
    assert paths["md"].name == "notice_v2.md" and paths["csv"].name == "notice_v2.csv"
    assert "Pasha package, handoff 2, October 24, 2026" in md
    assert "The filing lists one shareholder." in md and "The filing lists two shareholders." in md
    assert "The amended filing of October 3, 2026 adds a second shareholder." in md
    assert "—" not in md and "–" not in md and "Latent Trace" not in md
    rows = list(csv.DictReader(paths["csv"].open(encoding="utf-8")))
    assert [(r["claim_id"], r["change"], r["old_version"], r["new_version"]) for r in rows] == [
        ("X1-CLM0003", "revised", "1", "2")]
    with pytest.raises(FileExistsError):
        lc.write_notice(res, tmp_path, 2, "Pasha package", now=NOW)
    log = lc.notice_log(res, "the maintainer", 2, now=NOW)
    assert log == [{"timestamp": NOW, "claim_id": "X1-CLM0003", "gate": "notice", "decision": "revised",
                    "reason": "The amended filing of October 3, 2026 adds a second shareholder.",
                    "by": "the maintainer", "batch": "handoff 2"}]
    with pytest.raises(ValueError):
        lc.notice_log(res, " ", 2, now=NOW)
    with pytest.raises(ValueError):
        lc.write_notice(lc.change_notice(V1, [V1[0]]), tmp_path / "x", 3, "P", now=NOW)   # problems


def _jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_cli_notice(tmp_path):
    old = _jsonl(tmp_path / "claims_v1.partner.jsonl", V1)
    new = _jsonl(tmp_path / "claims_v2.partner.jsonl", V1 + [
        _claim("X1-CLM0002", 2, "Its directors are Ann Roe and Ben Poe.", note="A second director filed.")])
    log_path = tmp_path / "decisions.csv"
    out = tmp_path / "pkg"
    p = _run("notice", str(new), "--previous", str(old), "--by", "the maintainer", "--handoff-version", "2",
             "--package", "Pasha package", "--out-dir", str(out), "--log", str(log_path))
    assert p.returncode == 0, p.stdout + p.stderr
    p.stdout.decode("ascii")
    assert b"NOTICE  1 delivered claim(s) changed" in p.stdout
    assert (out / "notice_v2.md").is_file() and (out / "notice_v2.csv").is_file()
    log = list(csv.DictReader(log_path.open(encoding="utf-8")))
    assert [(r["claim_id"], r["gate"], r["decision"], r["by"], r["file"]) for r in log] == [
        ("X1-CLM0002", "notice", "revised", "the maintainer", "notice_v2.md")]
    again = _run("notice", str(new), "--previous", str(old), "--by", "the maintainer", "--handoff-version", "2",
                 "--out-dir", str(out), "--log", str(log_path))
    assert again.returncode == 2 and len(list(csv.DictReader(log_path.open(encoding="utf-8")))) == 1
    bad = _jsonl(tmp_path / "claims_v3.partner.jsonl", [V1[0]])
    p = _run("notice", str(bad), "--previous", str(old), "--by", "the maintainer", "--handoff-version", "3",
             "--out-dir", str(tmp_path / "pkg3"), "--log", str(log_path))
    assert p.returncode == 2 and b"REFUSED" in p.stdout and not (tmp_path / "pkg3").exists()
    same = _run("notice", str(old), "--previous", str(old), "--by", "the maintainer", "--handoff-version", "4",
                "--out-dir", str(tmp_path / "pkg4"), "--log", str(log_path))
    assert same.returncode == 0 and b"NO CHANGE" in same.stdout and not (tmp_path / "pkg4").exists()


def test_the_notice_csv_neutralises_formula_cells(tmp_path):
    v2 = V1 + [_claim("X1-CLM0002", 2, "=HYPERLINK(\"http://x.example.test\")", note="+1 correction")]
    paths = lc.write_notice(lc.change_notice(V1, v2), tmp_path, 2, "P", now=NOW)
    [row] = list(csv.DictReader(paths["csv"].open(encoding="utf-8")))
    assert row["new_statement"].startswith("'=") and row["reason"] == "'+1 correction"
    assert row["old_version"] == "1" and row["new_version"] == "2"
    md = paths["md"].read_text(encoding="utf-8")
    assert "=HYPERLINK" in md and "'=" not in md                     # the page keeps the text as written
