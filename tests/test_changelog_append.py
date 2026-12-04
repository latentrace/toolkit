"""receipt_writers.append_changelog writes its entry in the CHANGELOG's own newline
convention. no live data: tmp_path only."""
import importlib.util as _ilu
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(relpath, name):
    spec = _ilu.spec_from_file_location(name, _ROOT / relpath)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rw = _load("tools/loops/receipt_writers.py", "receipt_writers_cl")

RECEIPT = {"job_id": "T", "ts": "2026-09-09T12:00:00", "applied": True, "gate": "GREEN",
           "bak_suffix": ".bak.t", "tier_a_changes": [],
           "files": {"nodes_v2.csv": {"rows_before": 1, "rows_after": 2, "delta": 1,
                                      "sha256_after": "ab" * 32}}}


def test_entry_follows_a_crlf_changelog(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    prior = b"\xef\xbb\xbf# CHANGELOG\r\n\r\n## [2026-01-01] old\r\nbody\r\n"
    p.write_bytes(prior)
    rw.append_changelog(p, RECEIPT, "T: title", "body text", "2026-09-09")
    b = p.read_bytes()
    assert b.startswith(prior)
    tail = b[len(prior):]
    assert b"\r\n" in tail and tail.count(b"\n") == tail.count(b"\r\n")
    assert tail.decode("utf-8").replace("\r\n", "\n").startswith("\n## [2026-09-09] T: title\n")


def test_entry_follows_an_lf_changelog(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_bytes(b"# CHANGELOG\n")
    rw.append_changelog(p, RECEIPT, "T", "b", "2026-09-09")
    assert b"\r\n" not in p.read_bytes()
