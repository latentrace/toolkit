"""wt/line_endings.py -- append to a text file in the file's OWN newline convention
(a hand append or a read_text/write_text pair would rewrite a CRLF file as LF, so the diff
would show every line changed and the file would lose its convention).

no live data: tmp_path for the helper; the one canary reads docs/CHANGELOG_v1_to_v2.md,
a docs file, never canon.
"""
import pathlib

from wt import line_endings as le

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_profile_counts_crlf_bare_lf_and_bom():
    p = le.profile(b"\xef\xbb\xbfa\r\nb\r\nc\nd\r\n")
    assert (p.crlf, p.bare_lf, p.bom) == (3, 1, True)


def test_dominant_newline_follows_the_majority():
    assert le.dominant_newline(b"a\r\nb\r\nc\n") == "\r\n"
    assert le.dominant_newline(b"a\nb\nc\r\n") == "\n"
    assert le.dominant_newline(b"") == "\n"          # an empty or new file is LF


def test_append_text_keeps_prior_bytes_and_uses_the_files_newline(tmp_path):
    p = tmp_path / "log.md"
    prior = b"\xef\xbb\xbf# log\r\n\r\nfirst\r\n"
    p.write_bytes(prior)
    le.append_text(p, "\n## second\nbody line\n")
    b = p.read_bytes()
    assert b.startswith(prior)
    assert b[len(prior):] == b"\r\n## second\r\nbody line\r\n"
    assert le.profile(b).bare_lf == 0


def test_append_text_on_an_lf_file_stays_lf(tmp_path):
    p = tmp_path / "log.md"
    p.write_bytes(b"a\nb\n")
    le.append_text(p, "c\n")
    assert p.read_bytes() == b"a\nb\nc\n"


def test_append_text_creates_a_missing_file_as_lf(tmp_path):
    p = tmp_path / "new.md"
    le.append_text(p, "x\ny\n")
    assert p.read_bytes() == b"x\ny\n"


def test_append_text_heals_a_missing_final_newline_before_appending(tmp_path):
    p = tmp_path / "log.md"
    p.write_bytes(b"a\r\nb")
    le.append_text(p, "c\n")
    assert p.read_bytes() == b"a\r\nb\r\nc\r\n"


