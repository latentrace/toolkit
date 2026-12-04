"""Canaries for tools/media_meta.py: the known-answer fixtures are built
in tmp_path from constants below, so a changed reader fails against values written by the test.
Frozen and synthetic only; no network, no canon."""
import csv
import importlib.util
import io
import os
import shutil
import subprocess
from pathlib import Path

import pytest
# Pillow comes with requirements-render.txt, which the quickstart does not install. A test that builds
# an image skips at its first use of it, and the tests that need no image still run.
class _PillowOrSkip:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(pytest.importorskip("PIL.Image"), name)


Image = _PillowOrSkip()

ROOT = Path(__file__).resolve().parents[1]

KNOWN_TIME = "2023:04:05 12:34:56"
KNOWN_MAKE, KNOWN_MODEL = "TestCam", "KA-1"
KNOWN_SERIAL = "SN-0042"
# 48 deg 51' 30" N, 2 deg 21' 7" E
KNOWN_GPS = [48.858333, 2.351944]
KNOWN_VIDEO_TIME = "2022-08-09T10:11:12.000000Z"


def _mm():
    spec = importlib.util.spec_from_file_location("media_meta", ROOT / "tools" / "media_meta.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jpeg_with_exif(path):
    # The sub-IFDs go in as dicts. Pillow 9.4 (the keyboard's) drops an IFD filled through
    # get_ifd() on a new Exif and 12.3 writes it; both write a dict-valued IFD tag.
    exif = Image.Exif()
    exif[0x010F], exif[0x0110], exif[0x0131] = KNOWN_MAKE, KNOWN_MODEL, "TestSoft 1.0"
    exif[0x8769] = {0x9003: KNOWN_TIME, 0xA431: KNOWN_SERIAL}
    exif[0x8825] = {1: "N", 2: (48.0, 51.0, 30.0), 3: "E", 4: (2.0, 21.0, 7.0)}
    Image.new("RGB", (8, 6), "white").save(path, format="JPEG", exif=exif)


def test_exif_known_answer(tmp_path):
    f = tmp_path / "a.jpg"
    _jpeg_with_exif(f)
    r = _mm().inspect(f, today=__import__("datetime").date(2026, 10, 21))
    assert r["kind"] == "image" and r["format"] == "JPEG"
    sig = r["signals"]
    assert sig["capture_time"] == f"{KNOWN_TIME} (no time zone recorded)"
    assert sig["device"] == f"{KNOWN_MAKE} {KNOWN_MODEL}"
    assert sig["software"] == "TestSoft 1.0"
    assert sig["gps"] == KNOWN_GPS
    assert sig["serials"] == {"BodySerialNumber": KNOWN_SERIAL}
    assert r["read_date"] == "2026-10-21"
    assert len(r["sha256"]) == 64 and r["bytes"] == f.stat().st_size


def test_southern_and_western_hemispheres_are_negative():
    assert _mm()._dms((10.0, 30.0, 0.0), "S") == -10.5
    assert _mm()._dms((10.0, 30.0, 0.0), "W") == -10.5
    assert _mm()._dms((10.0, 30.0, 0.0), "N") == 10.5


def test_a_stripped_image_reports_nothing_and_does_not_claim_alteration(tmp_path):
    f = tmp_path / "b.png"
    Image.new("RGB", (4, 4), "black").save(f)
    r = _mm().inspect(f)
    assert r["kind"] == "image"
    assert r["signals"] == {"capture_time": None, "device": None, "software": None,
                            "gps": None, "serials": None}
    assert r["embedded_fields"]["exif"] == 0
    assert "shows nothing about alteration" in r["caution"]
    for banned in ("tamper", "doctored", "fake"):
        assert banned not in str(r).lower()


def test_the_file_is_identified_by_content_not_extension(tmp_path):
    f = tmp_path / "pic.mp4"
    _jpeg_with_exif(f)
    assert _mm().inspect(f)["kind"] == "image"


def test_text_posing_as_media_is_unreadable_not_a_crash(tmp_path):
    f = tmp_path / "x.jpg"
    f.write_text("not an image at all", encoding="utf-8")
    r = _mm().inspect(f)
    assert r["kind"] == "unreadable" and r["error"] and r["sha256"]


def test_a_missing_path_is_reported(tmp_path):
    assert _mm().inspect(tmp_path / "nope.jpg")["error"] == "not a file"


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                    reason="ffmpeg and ffprobe needed to build the video fixture")
def test_video_known_answer(tmp_path):
    f = tmp_path / "v.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
                    "-c:v", "mpeg4", "-movflags", "use_metadata_tags",
                    "-metadata", f"creation_time={KNOWN_VIDEO_TIME}",
                    "-metadata", "com.apple.quicktime.make=Acme",
                    "-metadata", "com.apple.quicktime.model=KA-V", str(f)], check=True)
    r = _mm().inspect(f)
    assert r["kind"] == "video"
    assert r["signals"]["capture_time"] == KNOWN_VIDEO_TIME
    assert r["signals"]["device"] == "Acme KA-V"
    assert r["signals"]["software"].startswith("Lavf")
    assert r["facts"]["streams"][0]["width"] == 64


def test_ffprobe_is_limited_to_local_files(monkeypatch, tmp_path):
    mm = _mm()
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, b"", b"nope")

    monkeypatch.setattr(mm.subprocess, "run", fake_run)
    mm.read_video(tmp_path / "v.mp4")
    cmd = seen["cmd"]
    assert cmd[cmd.index("-protocol_whitelist") + 1] == "file"
    assert cmd[-2] == "-i"


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="ffprobe needed")
def test_a_playlist_naming_a_url_is_not_followed(tmp_path):
    f = tmp_path / "list.m3u8"
    f.write_text("#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:9/never\n", encoding="utf-8")
    r = _mm().inspect(f)
    assert r["kind"] in ("unreadable", "video")
    if r["kind"] == "video":
        assert not any(s.get("width") for s in r["facts"]["streams"])


def test_row_has_one_line_of_the_ledger_columns(tmp_path):
    f = tmp_path / "a.jpg"
    _jpeg_with_exif(f)
    mm = _mm()
    text = mm.row_text(mm.inspect(f, source_url="https://example.org/a.jpg"))
    rows = list(csv.DictReader(io.StringIO(text)))
    assert list(rows[0]) == mm.ROW_FIELDS and len(rows) == 1
    assert rows[0]["source_url"] == "https://example.org/a.jpg"
    assert rows[0]["device"] == f"{KNOWN_MAKE} {KNOWN_MODEL}"
    assert rows[0]["sha256"] == mm.sha256_of(f)


def test_cli_prints_json_and_save_lands_under_work(tmp_path, monkeypatch, capsys):
    import json
    mm = _mm()
    monkeypatch.setattr(mm, "WORK", tmp_path / "work")
    f = tmp_path / "a.jpg"
    _jpeg_with_exif(f)
    assert mm.main([str(f), "--save"]) == 0
    out = json.loads(capsys.readouterr().out)
    saved = tmp_path / "work" / "media_meta" / f"{out['sha256'][:12]}.json"
    assert saved.is_file() and json.loads(saved.read_text(encoding="utf-8"))["sha256"] == out["sha256"]


def test_a_formula_in_a_tag_is_defused_in_the_csv_row(tmp_path):
    f = tmp_path / "f.jpg"
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = '=HYPERLINK("http://x.invalid","y")', "+1"
    exif[0x0131] = "@SUM(1)"
    Image.new("RGB", (4, 4)).save(f, format="JPEG", exif=exif)
    mm = _mm()
    row = next(csv.DictReader(io.StringIO(mm.row_text(mm.inspect(f)))))
    assert row["device"].startswith("'=HYPERLINK")
    assert row["software"] == "'@SUM(1)"
    assert all(not v.startswith(("=", "+", "-", "@")) for v in row.values())


def test_control_and_bidi_characters_never_reach_the_output(tmp_path):
    mm = _mm()
    assert mm._safe_text("a\x1b[31mb\x07c\u0085d\u202ee\nf") == "a[31mbcde f"
    assert mm._clean({"k\x1b": "v\x9b2J"}) == {"k": "v2J"}
    # NTFS refuses C0 controls in a file name, ESC included, so on Windows the name carries the
    # 8-bit CSI (U+009B, ESC [ to an 8-bit terminal) and a bidi override, which it accepts.
    f = tmp_path / ("n\x9b2J‮ame.jpg" if os.name == "nt" else "n\x1b[2Jame.jpg")
    exif = Image.Exif()
    exif[0x0131] = "ok\x1b[31mred\x07"
    Image.new("RGB", (4, 4)).save(f, format="JPEG", exif=exif)
    r = mm.inspect(f)
    text = mm.row_text(r) + __import__("json").dumps(r, ensure_ascii=False)
    assert not any(ch in text for ch in "\x1b\x07\x9b‮")
    assert r["signals"]["software"] == "ok[31mred"
