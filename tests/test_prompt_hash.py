"""prompt_hash canaries: sha256 over exact raw
bytes, the sha12 short form, the blank-tolerant cell validator, the CLI contract.
tmp_path only."""
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "loops"))

import prompt_hash  # noqa


def test_sha256_file_hashes_raw_bytes(tmp_path):
    p = tmp_path / "doctrine.md"
    p.write_bytes(b"tier caps at corroborated\r\n")  # bytes, not text: CRLF must count
    assert prompt_hash.sha256_file(p) == hashlib.sha256(
        b"tier caps at corroborated\r\n").hexdigest()


def test_prompt_sha_is_the_first_twelve_hex(tmp_path):
    p = tmp_path / "w.workflow.js"
    p.write_text("export const meta = {}\n", encoding="utf-8")
    full = prompt_hash.sha256_file(p)
    assert prompt_hash.prompt_sha(p) == full[:12]
    assert len(prompt_hash.prompt_sha(p)) == prompt_hash.SHA12_LEN == 12


def test_sha256_text_encodes_utf8():
    assert prompt_hash.sha256_text("café") == hashlib.sha256(
        "café".encode("utf-8")).hexdigest()


def test_missing_file_fails_closed(tmp_path):
    with pytest.raises(OSError):
        prompt_hash.sha256_file(tmp_path / "absent.md")


def test_prompt_sha_ok_blank_valid_invalid():
    assert prompt_hash.prompt_sha_ok("")
    assert prompt_hash.prompt_sha_ok(None)
    assert prompt_hash.prompt_sha_ok("0123456789ab")
    for bad in ("0123456789AB", "0123456789a", "0123456789abc", "ghijklmnopqr"):
        assert not prompt_hash.prompt_sha_ok(bad), bad


def test_cli_prints_sha12_sha256_path(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("hello\n", encoding="utf-8")
    out = subprocess.run([sys.executable, str(Path(prompt_hash.__file__)), str(p)],
                         capture_output=True, text=True)
    assert out.returncode == 0
    sha12, sha256, path = out.stdout.split()
    assert sha256 == prompt_hash.sha256_file(p)
    assert sha12 == sha256[:12] and path == str(p)


def test_cli_missing_file_exits_2(tmp_path):
    out = subprocess.run(
        [sys.executable, str(Path(prompt_hash.__file__)), str(tmp_path / "no.md")],
        capture_output=True, text=True)
    assert out.returncode == 2 and "prompt_hash" in out.stderr
