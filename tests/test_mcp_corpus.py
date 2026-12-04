"""The corpus map's MCP server (tools/corpus_map/server.py): the canon server's stdio transport, the seven
FieldGuide tools plus coverage, refusals as tool errors, every search logged, the index path set at
start and never by the agent. A small corpus under tmp_path; no live data."""
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.corpus_map import index as ix
from tools.corpus_map import query as qy
from tools.corpus_map import server as sv

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def corpus(tmp_path):
    d = tmp_path / "records"
    d.mkdir()
    for i in range(1, 4):
        (d / ("letter-%d.txt" % i)).write_text("Procurement letter %d. The vendor affidavit was missing; "
                                                "the contract is void. Vendor %d." % (i, i), encoding="utf-8")
    path = ix.save(ix.build([d], "mcp"), tmp_path / "work" / "mcp" / "index.json")
    return qy.Corpus.open(path), path


def _call(c, name, args=None, mid=1):
    return sv.handle({"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                      "params": {"name": name, "arguments": args or {}}}, c)["result"]


def test_initialize_and_the_tool_list(corpus):
    c, _ = corpus
    init = sv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "2025-03-26"}}, c)["result"]
    assert init["protocolVersion"] == "2025-03-26" and init["serverInfo"]["name"] == "latent-trace-corpus-map"
    assert "not evidence" in init["instructions"] and "coverage" in init["instructions"]
    names = [t["name"] for t in sv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, c)["result"]["tools"]]
    assert names == ["orient", "expand_topic", "topic_card", "search_within", "doc_card", "read_pages",
                     "read_window", "coverage"]


def test_navigation_says_so_and_evidence_carries_its_hash(corpus):
    c, _ = corpus
    assert _call(c, "orient")["content"][0]["text"].startswith(qy.NAV)
    hit = _call(c, "search_within", {"scope": "T", "query": "vendor affidavit"})["content"][0]["text"]
    assert hit.startswith(qy.NAV) and "read_window doc-" in hit
    did = next(iter(c.docs))
    page = _call(c, "read_pages", {"doc_id": did, "pages": "1"})["content"][0]["text"]
    assert "sha256 " + c.doc(did)["sha256"] in page and "[page 1]" in page


def test_refusals_are_tool_errors_not_crashes(corpus):
    c, _ = corpus
    for name, args, cue in (("search_within", {"scope": "nowhere", "query": "x"}, "neither a topic id"),
                            ("doc_card", {"doc_id": "doc-0000000000"}, "no record"),
                            ("read_pages", {"doc_id": next(iter(c.docs)), "pages": "9"}, "has no p. 9"),
                            ("teleport", {}, "unknown tool")):
        r = _call(c, name, args)
        assert r["isError"] is True and cue in r["content"][0]["text"], name


def test_every_search_is_logged(corpus):
    c, _ = corpus
    _call(c, "search_within", {"scope": "T", "query": "affidavit"})
    rows = c.log.rows()
    assert len(rows) == 1 and rows[0]["query"] == "scope=T | affidavit" and rows[0]["verdict"] == "ok"


def test_protocol_edges(corpus):
    c, _ = corpus
    assert sv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, c) is None
    assert sv.handle({"jsonrpc": "1.0", "id": 3, "method": "ping"}, c)["error"]["code"] == -32600
    assert sv.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"}, c)["error"]["code"] == -32601
    out = io.StringIO()
    sv.serve(c, stdin=io.StringIO("not json\n"), stdout=out, stderr=io.StringIO())
    assert json.loads(out.getvalue())["error"]["code"] == -32700


def test_the_server_runs_over_stdio(corpus):
    _, path = corpus
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "coverage", "arguments": {}}}]
    r = subprocess.run([sys.executable, "-m", "tools.corpus_map.server", "--index", str(path)], cwd=ROOT,
                       input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True,
                       timeout=60)
    lines = [json.loads(ln) for ln in r.stdout.splitlines()]
    assert [x["id"] for x in lines] == [1, 2]
    assert "Read: 0 of 3 (0 in full)" in lines[1]["result"]["content"][0]["text"]
    assert "serving mcp" in r.stderr


def test_the_windows_code_page_cannot_end_the_server(corpus):
    """With UTF-8 mode off a Windows pipe takes the code page, which has no U+021B, and the reply to this id
    raised UnicodeEncodeError and ended the process. The raw line pins stdin's encoding, the lone surrogate
    stdout's error handler."""
    _, path = corpus
    letter, surrogate = chr(0x21B), chr(0xD800)
    ping = lambda mid: {"jsonrpc": "2.0", "id": mid, "method": "ping"}  # noqa
    lines = [json.dumps(ping(letter)).encode("ascii"),
             json.dumps(ping(letter), ensure_ascii=False).encode("utf-8"),
             json.dumps(ping(surrogate)).encode("ascii")]
    env = {k: v for k, v in os.environ.items() if k != "PYTHONIOENCODING"}
    env["PYTHONUTF8"] = "0"
    r = subprocess.run([sys.executable, "-m", "tools.corpus_map.server", "--index", str(path)], cwd=ROOT,
                       input=b"\n".join(lines) + b"\n", capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert b"\r\n" not in r.stdout
    assert [json.loads(ln)["id"] for ln in r.stdout.decode("utf-8").splitlines()] == [letter, letter, surrogate]


def test_no_index_is_a_stop(tmp_path, capsys):
    assert sv.main(["--index", str(tmp_path / "missing.json")]) == 3
    assert "no index" in capsys.readouterr().err
