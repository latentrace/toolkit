#!/usr/bin/env python3
"""media_meta.py -- read the embedded metadata of one image or video file, locally, and print it.

The maintainer asked for a way to read the metadata of found images and social
videos, without uploading the file to a
third-party viewer. This reads one file with Pillow (images) or ffprobe (video and audio) and
prints what the file itself says: capture time, device, software, GPS, serial numbers, encoder.

    python3 tools/media_meta.py PATH                  # full JSON on stdout
    python3 tools/media_meta.py PATH --row            # one CSV ledger line, with a header
    python3 tools/media_meta.py PATH --source-url URL # the URL the file came from, kept in the row
    python3 tools/media_meta.py PATH --save           # also write work/media_meta/<sha12>.json

What a result is worth. Embedded metadata is the file's own claim and anyone can edit it. Meta,
X, Telegram, TikTok and YouTube strip or rewrite it on upload, so an empty result on a platform
copy is expected and shows nothing about whether the file was altered. A result is a lead, or
[Secondary] where the file came from an identified outlet; [Primary] only when the file itself
came from its custodian. The ledger row records the file's SHA-256 so the read can be repeated.

Safety. The file is untrusted data, and so is every string in it: control characters are dropped
from tag values, tag names, the file name and error text, and a CSV cell that starts with =, +, -
or @ gets a leading quote, so a hostile tag cannot drive a terminal or a spreadsheet. It is parsed, never executed, and nothing is fetched: Pillow
is limited to six image formats and opens lazily (no pixel decode); ffprobe runs with the
protocol whitelist set to local files, so a playlist inside the file cannot make it open a URL.
Run it on a copy held in its own directory. No network, no new dependency (Pillow is pinned in
requirements-render.txt and ffprobe is already on the container; a missing one is reported, not guessed around).
"""
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import subprocess
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wt.paths import WORK  # noqa

IMAGE_FORMATS = ["JPEG", "PNG", "GIF", "WEBP", "TIFF", "BMP"]
FFPROBE_TIMEOUT = 30
VALUE_CAP = 300
EXIF_IFD, GPS_IFD = 0x8769, 0x8825
# Raw maker-note and thumbnail blobs say nothing a reader can use; report their size only.
BLOB_TAGS = {"MakerNote", "UserComment", "PrintImageMatching", "InteroperabilityIndex"}

CAUTION = ("Embedded metadata is the file's own claim and is editable. Platform uploads strip or "
           "rewrite it; an empty result there is expected and shows nothing about alteration. "
           "A lead, or [Secondary] from an identified outlet; [Primary] only if the file came "
           "from its custodian.")

ROW_FIELDS = ["read_date", "source_url", "file", "sha256", "bytes", "kind", "format",
              "capture_time", "device", "software", "gps", "serials", "embedded_fields", "tool",
              "caution"]


def _safe_text(text):
    """Untrusted text with line breaks folded to spaces and every control or format character
    dropped (C0 and C1 controls, so no ESC sequence reaches a terminal; bidi overrides, so a file
    name or tag cannot reorder what a reader sees)."""
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf"))


def _cell(value):
    """One CSV cell from untrusted text: controls dropped, and a leading =, +, - or @ is defused
    with a single quote so a spreadsheet does not read a tag value as a formula."""
    text = "" if value is None else _safe_text(str(value))
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _clean(value):
    """A JSON-safe, length-capped view of one metadata value."""
    if isinstance(value, bytes):
        if len(value) <= 64:
            text = _safe_text(value.decode("utf-8", errors="replace").strip("\x00 "))
            if text and text.isprintable():
                return text
        return f"<{len(value)} bytes>"
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {_safe_text(str(k)): _clean(v) for k, v in value.items()}
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    try:
        if hasattr(value, "numerator") and hasattr(value, "denominator"):
            return float(value) if value.denominator else None
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    text = _safe_text(str(value))
    return text if len(text) <= VALUE_CAP else text[:VALUE_CAP] + f"... <{len(text)} chars>"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dms(dms, ref):
    """Degrees, minutes, seconds and a hemisphere letter to signed decimal degrees."""
    try:
        d, m, s = (float(x) for x in dms)
    except (TypeError, ValueError):
        return None
    value = d + m / 60 + s / 3600
    return round(-value if str(ref).upper() in ("S", "W") else value, 6)


def read_image(path):
    """Pillow read of one image. Returns (facts, error); facts is a dict, never raises."""
    try:
        from PIL import ExifTags, Image
    except ImportError:
        return None, "Pillow is not installed (it comes with requirements-render.txt)"
    try:
        with Image.open(path, formats=IMAGE_FORMATS) as img:
            facts = {"format": img.format, "size": list(img.size), "mode": img.mode,
                     "frames": getattr(img, "n_frames", 1)}
            exif = img.getexif()
            base = {ExifTags.TAGS.get(k, f"0x{k:04x}"): v for k, v in exif.items()
                    if k not in (EXIF_IFD, GPS_IFD, 0x8769, 0xA005)}
            exif_ifd = {ExifTags.TAGS.get(k, f"0x{k:04x}"): v
                        for k, v in exif.get_ifd(EXIF_IFD).items()}
            gps_raw = exif.get_ifd(GPS_IFD)
            gps = {ExifTags.GPSTAGS.get(k, f"0x{k:04x}"): v for k, v in gps_raw.items()}
            for table in (base, exif_ifd):
                for name in list(table):
                    if name in BLOB_TAGS and isinstance(table[name], bytes):
                        table[name] = f"<{len(table[name])} bytes>"
            facts["exif"] = _clean(base)
            facts["exif_ifd"] = _clean(exif_ifd)
            facts["gps"] = _clean(gps)
            lat = _dms(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef")) if gps else None
            lon = _dms(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef")) if gps else None
            facts["gps_decimal"] = [lat, lon] if lat is not None and lon is not None else None
            xmp = img.info.get("xmp") or img.info.get("XML:com.adobe.xmp")
            if isinstance(xmp, bytes):
                facts["xmp_bytes"] = len(xmp)
                facts["xmp_text"] = _clean(xmp.decode("utf-8", errors="replace")[:2000])
            facts["icc_profile_bytes"] = len(img.info.get("icc_profile") or b"")
            text = {k: v for k, v in img.info.items()
                    if isinstance(v, str) and k not in ("xmp", "XML:com.adobe.xmp")}
            if text:
                facts["text_chunks"] = _clean(text)
            return facts, None
    except Exception as exc:  # untrusted input: any parser failure is a result, not a crash
        return None, f"{type(exc).__name__}: {exc}"


def read_video(path):
    """ffprobe read of one video or audio container. Returns (facts, error); never raises."""
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-print_format", "json",
           "-show_format", "-show_streams", "-i", str(path)]
    try:
        run = subprocess.run(cmd, capture_output=True, timeout=FFPROBE_TIMEOUT)
    except FileNotFoundError:
        return None, "ffprobe is not installed"
    except subprocess.TimeoutExpired:
        return None, f"ffprobe timed out after {FFPROBE_TIMEOUT}s"
    if run.returncode != 0:
        return None, "ffprobe could not read the file: " + run.stderr.decode(
            "utf-8", errors="replace").strip()[:VALUE_CAP]
    try:
        probe = json.loads(run.stdout.decode("utf-8", errors="replace"))
    except ValueError:
        return None, "ffprobe returned no JSON"
    fmt = probe.get("format", {})
    facts = {"format": fmt.get("format_name"), "format_long": fmt.get("format_long_name"),
             "duration_s": fmt.get("duration"), "bit_rate": fmt.get("bit_rate"),
             "format_tags": _clean(fmt.get("tags") or {}), "streams": []}
    for s in probe.get("streams", []):
        stream = {k: s.get(k) for k in ("index", "codec_type", "codec_name", "width", "height",
                                        "r_frame_rate", "duration", "sample_rate", "channels")
                  if s.get(k) is not None}
        stream["tags"] = _clean(s.get("tags") or {})
        for side in s.get("side_data_list") or []:
            if "rotation" in side:
                stream["rotation"] = side["rotation"]
        facts["streams"].append(stream)
    if not any((s.get("codec_type") == "video" and s.get("width") and s.get("height"))
               or (s.get("codec_type") == "audio" and s.get("sample_rate"))
               for s in facts["streams"]):
        # ffprobe will label garbage by file extension (a text file named .jpg reads as a
        # zero-size mjpeg stream); a result with no real video or audio stream is not a read.
        return None, "ffprobe found no decodable video or audio stream"
    return facts, None


def _find(table, *names):
    for n in names:
        if table.get(n) not in (None, ""):
            return table[n]
    return None


def _one_value(value):
    """ffprobe 9.0.1 reports a key the container holds twice as both values joined by ';' (a .mov
    written with metadata keys carries creation_time in the movie header and again as a key).
    One value when every part agrees; the joined text, so a disagreement stays visible, when not."""
    if not isinstance(value, str) or ";" not in value:
        return value
    parts = {p.strip() for p in value.split(";")}
    return parts.pop() if len(parts) == 1 else value


def _tag_search(tags, *needles):
    """First value whose tag name contains any needle, case-insensitively."""
    for k, v in tags.items():
        if any(n in k.lower() for n in needles) and v not in (None, ""):
            return v
    return None


def signals_of(kind, facts):
    """The few fields an investigator reads first, drawn from the full result."""
    sig = {"capture_time": None, "device": None, "software": None, "gps": None, "serials": None}
    if not facts:
        return sig
    if kind == "image":
        exif, ifd = facts.get("exif", {}), facts.get("exif_ifd", {})
        both = {**exif, **ifd}
        sig["capture_time"] = _find(both, "DateTimeOriginal", "DateTimeDigitized", "DateTime")
        off = _find(ifd, "OffsetTimeOriginal", "OffsetTime")
        if sig["capture_time"] and off:
            sig["capture_time"] = f"{sig['capture_time']} {off}"
        elif sig["capture_time"]:
            sig["capture_time"] = f"{sig['capture_time']} (no time zone recorded)"
        make, model = _find(both, "Make"), _find(both, "Model")
        sig["device"] = " ".join(str(x) for x in (make, model) if x) or None
        sig["software"] = _find(both, "Software")
        sig["gps"] = facts.get("gps_decimal")
        serials = {k: v for k, v in both.items() if "serial" in k.lower() and v}
        sig["serials"] = serials or None
    else:
        tags = dict(facts.get("format_tags") or {})
        for s in facts.get("streams", []):
            for k, v in (s.get("tags") or {}).items():
                tags.setdefault(k, v)
        tags = {k: _one_value(v) for k, v in tags.items()}
        sig["capture_time"] = _tag_search(tags, "creation_time", "creationdate")
        make = _tag_search(tags, "make")
        model = _tag_search(tags, "model")
        sig["device"] = " ".join(str(x) for x in (make, model) if x) or None
        sig["software"] = _tag_search(tags, "software", "encoder")
        sig["gps"] = _tag_search(tags, "location")
    return sig


def embedded_fields(kind, facts):
    """How many metadata fields the file carries, by block; the count behind 'nothing found'."""
    if not facts:
        return {}
    if kind == "image":
        return {"exif": len(facts.get("exif", {})) + len(facts.get("exif_ifd", {})),
                "gps": len(facts.get("gps", {})), "xmp": 1 if facts.get("xmp_bytes") else 0,
                "text_chunks": len(facts.get("text_chunks", {}))}
    return {"format_tags": len(facts.get("format_tags", {})),
            "stream_tags": sum(len(s.get("tags", {})) for s in facts.get("streams", []))}


def tool_versions():
    out = {}
    try:
        import PIL
        out["pillow"] = PIL.__version__
    except ImportError:
        pass
    try:
        run = subprocess.run(["ffprobe", "-version"], capture_output=True, timeout=10)
        first = run.stdout.decode("utf-8", errors="replace").splitlines()[:1]
        if first:
            out["ffprobe"] = first[0].split("Copyright")[0].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return out


def inspect(path, source_url="", today=None):
    """The full result for one file: identity, kind, facts, signals, counts, caution."""
    path = Path(path).resolve()
    result = {"read_date": (today or dt.datetime.now(dt.timezone.utc).date()).isoformat(),
              "source_url": _safe_text(source_url), "file": _safe_text(path.name),
              "path": _safe_text(str(path))}
    if not path.is_file():
        result["error"] = "not a file"
        return result
    result["bytes"] = path.stat().st_size
    result["sha256"] = sha256_of(path)
    facts, err = read_image(path)
    kind = "image"
    if facts is None:
        facts, verr = read_video(path)
        kind = "video" if facts is not None else "unreadable"
        err = verr if facts is None else None
    result["kind"] = kind
    if err:
        result["error"] = _safe_text(err)
    result["format"] = (facts or {}).get("format")
    result["facts"] = facts
    result["signals"] = signals_of(kind, facts)
    result["embedded_fields"] = embedded_fields(kind, facts)
    result["tool"] = tool_versions()
    result["caution"] = CAUTION
    return result


def ledger_row(result):
    sig = result.get("signals", {})
    row = {
        "read_date": result["read_date"], "source_url": result.get("source_url", ""),
        "file": result["file"], "sha256": result.get("sha256", ""),
        "bytes": result.get("bytes", ""), "kind": result.get("kind", ""),
        "format": result.get("format") or "",
        "capture_time": sig.get("capture_time") or "", "device": sig.get("device") or "",
        "software": sig.get("software") or "",
        "gps": json.dumps(sig["gps"]) if sig.get("gps") else "",
        "serials": json.dumps(sig["serials"], sort_keys=True) if sig.get("serials") else "",
        "embedded_fields": json.dumps(result.get("embedded_fields", {}), sort_keys=True),
        "tool": json.dumps(result.get("tool", {}), sort_keys=True), "caution": CAUTION,
    }
    # Every cell passes through _cell: tag values, the file name and the URL come from a file or
    # a person, never from this tool, and the row is meant to be opened in a spreadsheet.
    return {k: _cell(v) for k, v in row.items()}


def row_text(result):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=ROW_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerow(ledger_row(result))
    return buf.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read the embedded metadata of one image or video.")
    ap.add_argument("path", help="the file to read (a copy, held in its own directory)")
    ap.add_argument("--source-url", default="", help="where the file came from, kept in the row")
    ap.add_argument("--row", action="store_true", help="print one CSV ledger line, not the JSON")
    ap.add_argument("--save", action="store_true",
                    help="also write the JSON to work/media_meta/<sha12>.json")
    args = ap.parse_args(argv)
    result = inspect(args.path, source_url=args.source_url)
    if args.save and result.get("sha256"):
        out_dir = WORK / "media_meta"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{result['sha256'][:12]}.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(row_text(result) if args.row else
                     json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 1 if result.get("error") and "sha256" not in result else 0


if __name__ == "__main__":
    sys.exit(main())
