"""Canaries for the kill list's reason and lift.

A kill records why, so a wrong kill (the Skerrowmere proceeds claim, killed as unsourced and recovered as
Primary once the statute was read) is lifted with its reason on the record rather than from memory.

What was tried and not kept: a fuzzy match of each line against the kill list, as a warn beside the
exact fail (SCMP's proofreader applies edits by fuzzy sentence matching, Cao et al., C+J '26). Over
the committed deliverables it raised 15 warns at 0.8 similarity and every one was the correction
itself ("three searches" killed, "two searches" shipped; "Eight of Ostrom's lines" killed, "Nine"
shipped). A kill here usually fixes one meaning-bearing word, so the fixed sentence sits next to the
killed one, and word similarity cannot tell a correction from a paraphrase. Inline strings only."""
import subprocess
import sys
from pathlib import Path

import pytest

from wt.checkers import judge as jd

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "judge_receipt.py"
DOC = "# A memo\n\nThe deed was recorded in August.\n"


def test_a_kill_records_its_reason_and_a_lift_needs_one(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    assert jd.add_kills(md, ["the proceeds go to a named fund"], why="round 1: no record names the fund",
                        day="2026-10-03") == 1
    text = jd.kill_path(md).read_text(encoding="utf-8")
    assert "# 2026-10-03: round 1: no record names the fund\nthe proceeds go to a named fund\n" in text
    assert jd.add_kills(md, ["the proceeds go to a named fund"], why="again") == 0     # no duplicate
    assert jd.killed(md, DOC + "\nThe proceeds go to a named fund.\n")                 # the fail still reads it
    with pytest.raises(ValueError, match="reason"):
        jd.lift_kill(md, "the proceeds go to a named fund", why="")
    with pytest.raises(ValueError, match="not on the kill list"):
        jd.lift_kill(md, "a claim never killed", why="x")
    jd.lift_kill(md, "the proceeds go to a named fund", why="Art. 7 names the fund", day="2026-10-04")
    assert jd.load_killed(md) == []
    after = jd.kill_path(md).read_text(encoding="utf-8")
    assert "# lifted 2026-10-04: the proceeds go to a named fund (Art. 7 names the fund)" in after


def test_the_cli_refuses_a_kill_without_its_reason_and_lifts_with_one(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    run = lambda *a: subprocess.run([sys.executable, str(TOOL), str(md), *a],
                                    capture_output=True, text=True, timeout=60)
    bare = run("--kill", "the proceeds go to a named fund")
    assert bare.returncode == 2 and "records why" in bare.stdout and jd.load_killed(md) == []
    k = run("--kill", "the proceeds go to a named fund", "--why", "round 1: unsourced")
    assert k.returncode == 0 and "+1" in k.stdout, k.stdout + k.stderr
    no_why = run("--lift", "the proceeds go to a named fund")
    assert no_why.returncode == 2 and "reason" in no_why.stdout
    ok = run("--lift", "the proceeds go to a named fund", "--why", "the statute names it")
    assert ok.returncode == 0 and jd.load_killed(md) == []


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["LF", "CRLF"])
def test_kill_file_keeps_its_line_terminator_and_only_the_block_is_added(tmp_path, eol):
    """--kill keeps the file's newline: an LF kill list is not rewritten as CRLF.
    The prior bytes stay a byte-identical prefix and the new block carries the file's own terminator."""
    md = tmp_path / "doc.md"
    md.write_text(DOC, encoding="utf-8")
    prior = eol.join(["# 2026-10-06: round 1: unsourced", "claim one", "claim two"]) + eol
    kp = jd.kill_path(md)
    kp.write_bytes(prior.encode("utf-8"))

    assert jd.add_kills(md, ["claim three", "claim four"], why="round 2: no record", day="2026-10-07") == 2
    after = kp.read_bytes()
    block = eol.join(["# 2026-10-07: round 2: no record", "claim three", "claim four"]) + eol
    assert after[:len(prior)] == prior.encode("utf-8")           # untouched prefix, byte for byte
    assert after[len(prior):] == block.encode("utf-8")           # only the block was added
    assert (b"\r\n" in after) == (eol == "\r\n")                 # no other terminator crept in

    # a new file is written with LF
    fresh = tmp_path / "fresh.md"
    fresh.write_text(DOC, encoding="utf-8")
    assert jd.add_kills(fresh, ["a claim"], why="round 1: x", day="2026-10-07") == 1
    assert jd.kill_path(fresh).read_bytes() == b"# 2026-10-07: round 1: x\na claim\n"

    # a file with no trailing terminator gets one of its own kind before the block
    kp.write_bytes(prior.rstrip("\r\n").encode("utf-8"))
    assert jd.add_kills(md, ["claim five"], day="2026-10-07") == 1
    assert kp.read_bytes() == (prior + "claim five" + eol).encode("utf-8")

    # a lift rewrites the file, in the same terminator
    jd.lift_kill(md, "claim one", why="the record names it", day="2026-10-08")
    lifted = kp.read_bytes()
    assert lifted == eol.join(["# 2026-10-06: round 1: unsourced", "claim two", "claim five",
                               "# lifted 2026-10-08: claim one (the record names it)"]).encode("utf-8") + eol.encode()
    assert (b"\r\n" in lifted) == (eol == "\r\n")
