"""closeout reads git output as UTF-8 and never drops a check's output to a decode error.

Why: a `_run` with `text=True` and no `encoding` decodes every stream as cp1252 on Windows. `git status --porcelain=v1 -z`
prints paths unquoted, so one untracked file whose UTF-8 name holds a byte cp1252 leaves
undefined (0x81, 0x8d, 0x8f, 0x90, 0x9d) makes stdout come back None under that codec, and a name
cp1252 can decode comes back as mojibake, which `classify` would file as missing. In
`run_check` an undecodable byte would drop the check's whole stdout, and a WARN line would
grade "ran". git calls decode UTF-8; the Python children keep the locale codec they write in;
both replace an undecodable byte instead of losing the stream, and the captured text is
ASCII-escaped before it is printed.

Loaded by path (standalone script). no live data: throwaway repos and scripts under tmp_path.
"""
import importlib.util
import pathlib
import subprocess
import sys

_CO = pathlib.Path(__file__).resolve().parents[1] / "tools" / "closeout.py"
_spec = importlib.util.spec_from_file_location("closeout_enc", _CO)
co = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(co)

CYRILLIC_ES = b"\xd1\x81.md".decode("utf-8")      # d1 81: 0x81 is undefined in cp1252
E_ACUTE = b"\xc3\xa9.md".decode("utf-8")          # c3 a9: cp1252 decodes it, as mojibake


def _repo_with_untracked(tmp_path, monkeypatch, name):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / name).write_text("x\n", encoding="utf-8")
    monkeypatch.setattr(co, "ROOT", tmp_path)


def test_git_status_reads_an_untracked_name_cp1252_cannot_decode(tmp_path, monkeypatch):
    _repo_with_untracked(tmp_path, monkeypatch, CYRILLIC_ES)
    assert co.git_status() == {CYRILLIC_ES: "??"}


def test_git_status_key_matches_the_named_path(tmp_path, monkeypatch):
    _repo_with_untracked(tmp_path, monkeypatch, E_ACUTE)
    untracked, tracked, missing = co.classify([E_ACUTE], co.git_status())
    assert (untracked, tracked, missing) == ([E_ACUTE], [], [])


def test_status_listing_prints_as_ascii(tmp_path, monkeypatch, capsys):
    """Decoded right, a status path can hold characters cp1252 cannot encode (U+0430 decoded as
    cp1252 was the printable mojibake 'D0 B0'); every path closeout prints is escaped."""
    cyrillic_a = b"\xd0\xb0.md".decode("utf-8")
    _repo_with_untracked(tmp_path, monkeypatch, cyrillic_a)
    monkeypatch.setattr(sys, "argv", ["closeout.py", "--no-checks"])
    assert co.main() == 0
    out = capsys.readouterr().out
    assert out.isascii() and "[??] \\u0430.md" in out


def test_run_check_keeps_a_warn_line_beside_an_undecodable_byte(tmp_path, monkeypatch):
    script = tmp_path / "fake_check.py"
    script.write_text("import sys\n"
                      "sys.stdout.buffer.write(b'  WARN  odd byte \\x8d here\\n')\n"
                      "sys.exit(0)\n", encoding="utf-8")
    monkeypatch.setattr(co, "ROOT", tmp_path)
    line, verdict = co.run_check("fake_check.py", "fake")
    assert verdict == "warn", "the check's stdout was dropped and the WARN graded 'ran'"
    assert line.isascii() and "WARN  odd byte" in line
