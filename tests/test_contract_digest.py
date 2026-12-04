"""Canaries for the kickoff contract digest-freeze (PHOENIX Stint B / P2).

The card's Given/When/Then, verbatim: Given a signed kickoff whose expected-delta
block was edited after signing, When safe_apply (or commit_canon --kickoff) runs,
Then it refuses closed naming the digest mismatch. Frozen fixtures only;
no live canon, no live kickoffs.
"""
import sys
from pathlib import Path

import pytest

from wt.security import contract_digest as cd
from wt.security.safe_apply import SafeApplyRefused, safe_apply

KICKOFF = """# Kickoff — TEST run

## 1. Scope
one batch, two files.

## 7. Expected-delta assertions (asserted in memory BEFORE write)
- nodes_v2.csv: +2 rows (O99001, O99002), zero mutations
- edges_v2.csv: +1 row (E99001), zero mutations

## 8. Completion
pending.
"""


def signed(text=KICKOFF):
    new, digest = cd.sign_text(text)
    return new, digest


# --- block extraction + digest stability ---

def test_block_is_heading_through_next_heading():
    block = cd.extract_expected_block(KICKOFF)
    assert block.startswith("## 7. Expected-delta assertions")
    assert "+2 rows" in block and "## 8" not in block


def test_missing_block_fails_closed():
    with pytest.raises(cd.ContractDigestError, match="no .* heading"):
        cd.extract_expected_block("# doc\n\n## 1. Scope\nnothing here\n")


def test_two_blocks_fail_closed():
    with pytest.raises(cd.ContractDigestError, match="ambiguous"):
        cd.extract_expected_block(KICKOFF + "\n## 9. Expected-delta assertions again\nx\n")


def test_digest_survives_trailing_whitespace_and_crlf():
    base = cd.digest_of_text(KICKOFF)
    assert cd.digest_of_text(KICKOFF.replace("\n", "\r\n")) == base
    assert cd.digest_of_text(KICKOFF.replace("zero mutations", "zero mutations   ")) == base


def test_digest_changes_on_content_change():
    assert cd.digest_of_text(KICKOFF) != cd.digest_of_text(KICKOFF.replace("+2 rows", "+3 rows"))


# --- sign / verify round trip ---

def test_sign_then_verify_ok():
    text, digest = signed()
    assert cd.verify_text(text) == digest
    assert text.count("Contract-Digest:") == 1


def test_sign_is_idempotent_and_updates_in_place():
    once, d1 = signed()
    twice, d2 = cd.sign_text(once)
    assert d1 == d2 and twice.count("Contract-Digest:") == 1


def test_edited_block_after_signing_is_named_mismatch():
    text, _ = signed()
    tampered = text.replace("+2 rows", "+9 rows")
    with pytest.raises(cd.ContractDigestError, match="MISMATCH.*re-scope|re-scope"):
        cd.verify_text(tampered)


def test_unsigned_kickoff_cannot_verify():
    with pytest.raises(cd.ContractDigestError, match="no Contract-Digest line"):
        cd.verify_text(KICKOFF)


def test_edit_outside_the_block_does_not_trip():
    text, digest = signed()
    assert cd.verify_text(text.replace("pending.", "complete.")) == digest


# --- structure canaries ---

FENCED = KICKOFF.replace(
    "- nodes_v2.csv: +2 rows (O99001, O99002), zero mutations\n",
    "- nodes_v2.csv: +2 rows (O99001, O99002), zero mutations\n"
    "```\n"
    "## comment inside a pasted probe snippet\n"
    "Contract-Digest: sha256:" + "0" * 64 + "\n"
    "```\n")


def test_fenced_heading_does_not_terminate_the_block():
    # A '## ' line inside a fence is DATA;
    # everything after the fence stays frozen.
    block = cd.extract_expected_block(FENCED)
    assert "edges_v2.csv: +1 row" in block


def test_tamper_after_a_fence_is_still_caught():
    text, _ = cd.sign_text(FENCED)[0], None
    tampered = text.replace("+1 row", "+999 rows")
    with pytest.raises(cd.ContractDigestError, match="MISMATCH"):
        cd.verify_text(tampered)


def test_fenced_digest_format_line_is_data_not_signature():
    text, digest = cd.sign_text(FENCED)
    assert cd.verify_text(text) == digest
    assert "sha256:" + "0" * 64 in text          # the quoted example survives signing


def test_digest_line_inserted_outside_any_fence():
    text, digest = cd.sign_text(FENCED)
    lines = text.splitlines()
    i = next(n for n, ln in enumerate(lines)
             if ln == "Contract-Digest: %s" % digest)
    assert lines[i - 1] != "```" or lines[i + 1].startswith("## ")
    fences_before = sum(1 for ln in lines[:i] if ln.strip().startswith("```"))
    assert fences_before % 2 == 0                # even = we are outside fences


def test_sign_refuses_two_existing_digest_lines():
    doubled = KICKOFF + ("Contract-Digest: sha256:%s\nContract-Digest: sha256:%s\n"
                         % ("1" * 64, "2" * 64))
    with pytest.raises(cd.ContractDigestError, match="ambiguous"):
        cd.sign_text(doubled)


def test_sign_text_accepts_crlf_input_without_raw_valueerror():
    text, digest = cd.sign_text(KICKOFF.replace("\n", "\r\n"))
    assert cd.verify_text(text) == digest


def test_write_is_byte_idempotent_and_preserves_crlf(tmp_path):
    doc = tmp_path / "Kickoff_CRLF_2026-07-23.md"
    doc.write_bytes(KICKOFF.replace("\n", "\r\n").encode("utf-8"))
    cd.main([str(doc), "--write"])
    once = doc.read_bytes()
    assert once.count(b"\r\n") >= KICKOFF.count("\n")    # EOL style preserved
    cd.main([str(doc), "--write"])
    assert doc.read_bytes() == once                       # byte-idempotent


def test_sublevel_or_glued_heading_is_not_the_contract():
    for bad in ("### Expected-delta assertions", "##Expected-delta assertions"):
        with pytest.raises(cd.ContractDigestError, match="no unfenced"):
            cd.extract_expected_block("# doc\n\n%s\nx\n" % bad)


def test_verify_kickoff_wraps_read_failures(tmp_path):
    with pytest.raises(cd.ContractDigestError, match="cannot read"):
        cd.verify_kickoff(tmp_path)                       # a directory
    bad = tmp_path / "latin1.md"
    bad.write_bytes("Contract-Digest\xff".encode("latin-1"))
    with pytest.raises(cd.ContractDigestError, match="cannot read"):
        cd.verify_kickoff(bad)


# --- the safe_apply hook (the card's Then, literally) ---
# Mini-canon fixture mirrors tests/test_rc_apply_capability.py (frozen, throwaway).

def _frames():
    return {
        "nodes_v2.csv": [["id", "schema", "name", "status", "notes"],
                         ["O1", "Organization", "A", "", ""],
                         ["O2", "Organization", "B", "", ""]],
        "edges_v2.csv": [["edge_id", "source", "target", "relationship_canonical", "source_ids", "notes"],
                         ["E1", "O1", "O2", "OWNS", "S1", ""]],
        "edges_v2_leaf.csv": [["edge_id", "source", "target", "relationship_canonical", "source_ids", "notes"],
                              ["E2", "O1", "O2", "HOLDS_ASSET", "", ""]],
        "deals_v2.csv": [["id", "notes"], ["D1", ""]],
        "documents_v2.csv": [["id", "notes"], ["S1", ""]],
    }


def _mini_canon(tmp_path):
    from wt.security import safe_apply as sa
    canon = tmp_path / "canon"
    canon.mkdir(parents=True, exist_ok=True)
    for name, rows in _frames().items():
        sa.write_rows(canon / name, rows)
    return canon


def _apply_kwargs(tmp_path, canon):
    merged = {"nodes_v2.csv": _frames()["nodes_v2.csv"] + [["O3", "Organization", "C", "", ""]]}
    return dict(canon_dir=str(canon), merged=merged,
                expected_deltas={"nodes_v2.csv": 1}, stage_dir=str(tmp_path / "stage"),
                bak_suffix=".bak.t", apply=False)


def test_safe_apply_refuses_closed_on_tampered_kickoff(tmp_path):
    text, _ = signed()
    doc = tmp_path / "Kickoff_TEST_2026-07-23.md"
    doc.write_text(text.replace("+1 row", "+7 rows"), encoding="utf-8")
    canon = _mini_canon(tmp_path)
    before = (canon / "nodes_v2.csv").read_bytes()
    with pytest.raises(SafeApplyRefused, match="contract digest"):
        safe_apply(kickoff=doc, **_apply_kwargs(tmp_path, canon))
    assert (canon / "nodes_v2.csv").read_bytes() == before


def test_safe_apply_refuses_closed_on_unsigned_kickoff(tmp_path):
    doc = tmp_path / "Kickoff_TEST_2026-07-23.md"
    doc.write_text(KICKOFF, encoding="utf-8")
    with pytest.raises(SafeApplyRefused, match="contract digest"):
        safe_apply(kickoff=doc, **_apply_kwargs(tmp_path, _mini_canon(tmp_path)))


def test_safe_apply_passes_through_on_valid_signed_contract(tmp_path):
    text, _ = signed()
    doc = tmp_path / "Kickoff_TEST_2026-07-23.md"
    doc.write_text(text, encoding="utf-8")
    res = safe_apply(kickoff=doc, **_apply_kwargs(tmp_path, _mini_canon(tmp_path)))
    assert res.ok and res.gate_green


def test_safe_apply_without_kickoff_param_is_unchanged(tmp_path):
    # Grandfather path: pre-freeze kickoffs are simply not passed; behavior identical.
    res = safe_apply(**_apply_kwargs(tmp_path, _mini_canon(tmp_path)))
    assert res.ok


# --- the commit_canon --kickoff boundary (the card's other Then) ---

def test_commit_canon_kickoff_refuses_closed_before_any_git_op(tmp_path, monkeypatch, capsys):
    import importlib.util
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("commit_canon_t", root / "tools" / "commit_canon.py")
    cc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cc)
    text, _ = signed()
    doc = tmp_path / "Kickoff_TEST_2026-07-23.md"
    doc.write_text(text.replace("+1 row", "+7 rows"), encoding="utf-8")
    monkeypatch.setattr(sys, "argv",
                        ["commit_canon.py", "--message", "m", "--add", "docs/tasks.md",
                         "--kickoff", str(doc), "--dry-run"])
    calls = []
    monkeypatch.setattr(cc, "_git", lambda *a, **k: calls.append(a) or "")
    with pytest.raises(SystemExit) as e:
        cc.main()
    assert e.value.code == 2
    assert "MISMATCH" in capsys.readouterr().out
    assert calls == []                                  # refused BEFORE any git op
