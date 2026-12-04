"""Job 5 -- ADV Schedule D gap-fill: cache SEC's structured Form ADV Part 1
data set (firm base + Schedule D 7.B.1 private-fund files).

STOPS at caching: no parsing into the graph, no canonical writes. The
hydration gets its own kickoff (Source_Backlog G).

Source page (located 2026-06-13 via sec.gov/foia -> Frequently Requested
Documents -> Form ADV Data; NOT hardcoded blind):
  https://www.sec.gov/foia-services/frequently-requested-documents/form-adv-data
  section "Form ADV Part 1 Data Files".

IMPORTANT dataset note: the monthly "Information About Registered Investment
Advisers and Exempt Reporting Advisers" roster (ia######.zip, ~5 MB) is a
DIFFERENT, smaller dataset with NO Schedule D -- it is the adviser roster the
Drive already holds. The structured cumulative extract below is the only SEC
source carrying the firm base + Schedule D 7.B.1 private-fund records (fund
legal names, 805- fund ids, GP/adviser links) that backlog G / lead 2d need.
Its content window ends 2024-12-31 (it is a cumulative filing-history extract,
NOT a monthly snapshot); 2025-2026 filings are not in it.

Outputs (all under work/source_cache/adv/):
  *.zip                 the two cached SEC artifacts (verbatim)
  MANIFEST.txt          filename, sha256, byte size, source URL, last-modified, as-of
  SHAPE_REPORT.txt      per CSV member: column names verbatim + first 3 data rows
  TERM_PROBE.txt    grep-level probe of IA_Schedule_D_7B1 for a word any private-fund adviser files
  CACHE_RUNLOG.txt      per-file fetch log (status, bytes, timing, retries)

Run:  py -3.13 -m wt.sources.adv.cache_adv
      py -3.13 -m wt.sources.adv.cache_adv --report-only   (skip download; re-report/probe cached zips)
"""
import csv
import datetime
import hashlib
import io
import os
import sys
import time
import zipfile

from wt.paths import WORK

# --- located, verified file set (Form ADV Part 1 Data Files) ----------------
PAGE_URL = "https://www.sec.gov/foia-services/frequently-requested-documents/form-adv-data"
DATASET = "Form ADV Part 1 Data Files (structured cumulative extract)"
CONTENT_WINDOW = "2011-11-05 to 2024-12-31"
FILES = [
    "https://www.sec.gov/files/adv-filing-data-20111105-20241231-part1.zip",
    "https://www.sec.gov/files/adv-filing-data-20111105-20241231-part2.zip",
]
CACHE = WORK / "source_cache" / "adv"

# probe target: the main private-fund file (Item 7.B.1, section A1/A1b etc.)
PROBE_MEMBER_PREFIX = "IA_Schedule_D_7B1_"
PROBE_NEEDLES = ("credit fund", "capital")
CHUNK = 1 << 20  # 1 MiB
RETRY_STATUSES = (429, 500, 502, 503, 504)


def _ua():
    ua = os.environ.get("LT_SEC_UA")
    if not ua:
        env = WORK.parent / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("LT_SEC_UA="):
                    ua = line.split("=", 1)[1].strip().strip('"')
    if not ua or "@" not in ua:
        sys.exit("Set LT_SEC_UA in env or .env ('Name (email)') -- SEC 403s without it.")
    return ua


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _ascii(s):
    """cp1252-safe stdout: collapse non-ASCII to '?'."""
    return s.encode("ascii", "replace").decode("ascii")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(CHUNK), b""):
            h.update(blk)
    return h.hexdigest()


def _log(runlog, msg):
    line = "[%s] %s" % (_utcnow(), msg)
    runlog.append(line)
    print(_ascii(line))


def download(session, url, dest, runlog):
    """Stream a file to dest. Skip if a complete copy already exists (size ==
    server Content-Length). Write to .part then rename; restart on failure."""
    import requests
    name = url.rsplit("/", 1)[-1]
    last_mod = "?"
    expected = None
    try:
        h = session.head(url, timeout=60, allow_redirects=True)
        last_mod = h.headers.get("Last-Modified", "?")
        if h.headers.get("Content-Length", "").isdigit():
            expected = int(h.headers["Content-Length"])
    except Exception as e:
        _log(runlog, "HEAD %s failed (%s); proceeding to GET" % (name, type(e).__name__))

    if dest.exists() and expected is not None and dest.stat().st_size == expected:
        _log(runlog, "SKIP %s -- already cached, size matches (%d bytes)" % (name, expected))
        return last_mod

    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(4):
        try:
            t0 = time.time()
            with session.get(url, timeout=300, stream=True) as r:
                if r.status_code != 200:
                    if r.status_code in RETRY_STATUSES and attempt < 3:
                        wait = 5 * (attempt + 1)
                        _log(runlog, "GET %s -> %d; retry in %ds" % (name, r.status_code, wait))
                        time.sleep(wait)
                        continue
                    r.raise_for_status()
                got = 0
                with open(part, "wb") as f:
                    for blk in r.iter_content(CHUNK):
                        if blk:
                            f.write(blk)
                            got += len(blk)
            if expected is not None and got != expected:
                raise IOError("size mismatch: got %d, expected %d" % (got, expected))
            part.replace(dest)
            dt = time.time() - t0
            _log(runlog, "GET %s -> 200 OK, %d bytes in %.1fs (%.1f MB/s)"
                 % (name, got, dt, got / 1024 / 1024 / max(dt, 0.001)))
            time.sleep(1.0)  # polite gap before the next file
            return last_mod
        except Exception as e:
            if attempt < 3:
                wait = 5 * (attempt + 1)
                _log(runlog, "GET %s failed (%s: %s); retry in %ds"
                     % (name, type(e).__name__, _ascii(str(e))[:120], wait))
                time.sleep(wait)
            else:
                _log(runlog, "GET %s FAILED after 4 attempts: %s" % (name, _ascii(str(e))[:160]))
                if part.exists():
                    part.unlink()
                raise
    return last_mod


def _open_text(zf, name):
    """Text stream over a zip member; tolerant decode (UTF-8 first, replace)."""
    raw = zf.open(name, "r")
    return io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")


def _sniff_delim(header_line):
    counts = {d: header_line.count(d) for d in (",", "|", "\t")}
    return max(counts, key=counts.get) if max(counts.values()) else ","


def shape_report(zip_path):
    """Per CSV member: column names verbatim + first 3 data rows (truncated)."""
    out = []
    with zipfile.ZipFile(zip_path) as zf:
        for name in sorted(zf.namelist()):
            base = name.split("/", 1)[-1]
            if not base.lower().endswith(".csv"):
                continue
            info = zf.getinfo(name)
            try:
                with _open_text(zf, name) as fh:
                    first = fh.readline()
                    delim = _sniff_delim(first)
                    fh2_header = next(csv.reader([first], delimiter=delim), [])
                    rows = []
                    reader = csv.reader(fh, delimiter=delim)
                    for i, row in enumerate(reader):
                        if i >= 3:
                            break
                        rows.append(row)
                out.append({
                    "member": base,
                    "uncompressed_mb": info.file_size / 1024 / 1024,
                    "delim": delim,
                    "ncols": len(fh2_header),
                    "columns": fh2_header,
                    "rows": rows,
                })
            except Exception as e:
                out.append({"member": base, "error": "%s: %s" % (type(e).__name__, str(e)[:160])})
    return out


def term_probe(zip_path):
    """Stream the IA_Schedule_D_7B1 member and collect rows containing the
    probe word. Returns a dict summary; never loads the file whole."""
    with zipfile.ZipFile(zip_path) as zf:
        target = None
        for name in zf.namelist():
            base = name.split("/", 1)[-1]
            if base.startswith(PROBE_MEMBER_PREFIX) and base.lower().endswith(".csv"):
                target = name
                break
        if target is None:
            return {"member": None, "error": "no member starting %s" % PROBE_MEMBER_PREFIX}

        result = {
            "member": target.split("/", 1)[-1],
            "total_rows": 0,
            "term_rows": 0,
            "credit_rows": 0,
            "columns": [],
            "name_col_idx": None,
            "samples": [],   # list of (joined-name-ish, full row dict-ish)
        }
        with _open_text(zf, target) as fh:
            first = fh.readline()
            delim = _sniff_delim(first)
            header = next(csv.reader([first], delimiter=delim), [])
            result["columns"] = header
            # find a fund-name column (verbatim header text varies year to year)
            name_idx = None
            for i, c in enumerate(header):
                cl = c.strip().lower()
                if "fund" in cl and "name" in cl:
                    name_idx = i
                    break
            result["name_col_idx"] = name_idx
            reader = csv.reader(fh, delimiter=delim)
            for row in reader:
                result["total_rows"] += 1
                joined = " | ".join(row).lower()
                if "capital" in joined:
                    result["term_rows"] += 1
                    if "credit fund" in joined:
                        result["credit_rows"] += 1
                    if len(result["samples"]) < 40:
                        fundname = row[name_idx] if (name_idx is not None and name_idx < len(row)) else ""
                        result["samples"].append({"fund_name": fundname, "row": row})
        return result


def write_outputs(entries, shapes, probe, runlog):
    # MANIFEST
    man = ["ADV cache manifest -- Job 5 (ADV Schedule D gap-fill)",
           "retrieved_at: %s" % _utcnow(),
           "page_url: %s" % PAGE_URL,
           "dataset: %s" % DATASET,
           "content_window: %s" % CONTENT_WINDOW,
           "as_of: filing window end 2024-12-31 (cumulative; not monthly)",
           ""]
    for e in entries:
        man += ["file: %s" % e["name"],
                "  source_url:    %s" % e["url"],
                "  sha256:        %s" % e["sha256"],
                "  bytes:         %d (%.1f MB)" % (e["bytes"], e["bytes"] / 1024 / 1024),
                "  last_modified: %s" % e["last_modified"],
                ""]
    (CACHE / "MANIFEST.txt").write_text("\n".join(man), encoding="utf-8")

    # SHAPE_REPORT
    rep = ["ADV Part 1 structured set -- per-CSV-member shape report",
           "generated_at: %s" % _utcnow(),
           "(column names verbatim; first 3 data rows, each cell truncated to 60 chars)",
           ""]
    for zipname, members in shapes:
        rep.append("=== %s : %d CSV members ===" % (zipname, len(members)))
        for m in members:
            if "error" in m:
                rep.append("  %s -- ERROR %s" % (m["member"], m["error"]))
                continue
            rep.append("  %s  (%.1f MB uncompressed, delim=%r, %d cols)"
                       % (m["member"], m["uncompressed_mb"], m["delim"], m["ncols"]))
            rep.append("    columns: %s" % " | ".join(m["columns"]))
            for r in m["rows"]:
                cells = [c[:60] for c in r]
                rep.append("    row: %s" % " | ".join(cells))
            rep.append("")
    (CACHE / "SHAPE_REPORT.txt").write_text("\n".join(rep), encoding="utf-8")

    # TERM_PROBE
    pr = ["ADV 7.B.1 sanity probe",
          "generated_at: %s" % _utcnow(),
          "member: %s" % probe.get("member"),
          ""]
    if probe.get("error"):
        pr.append("ERROR: %s" % probe["error"])
    else:
        pr += ["total_rows_scanned: %d" % probe["total_rows"],
               "rows containing 'capital': %d" % probe["term_rows"],
               "rows containing 'credit fund': %d" % probe["credit_rows"],
               "fund-name column index: %s" % probe["name_col_idx"],
               "columns (verbatim): %s" % " | ".join(probe["columns"]),
               "",
               "--- sample rows (fund-name col + full row) ---"]
        for s in probe["samples"]:
            pr.append("FUND_NAME: %s" % s["fund_name"])
            pr.append("ROW: %s" % " | ".join(c[:80] for c in s["row"]))
            pr.append("")
    (CACHE / "TERM_PROBE.txt").write_text("\n".join(pr), encoding="utf-8")

    # RUNLOG
    (CACHE / "CACHE_RUNLOG.txt").write_text("\n".join(runlog) + "\n", encoding="utf-8")


def main():
    report_only = "--report-only" in sys.argv
    CACHE.mkdir(parents=True, exist_ok=True)
    runlog = []
    _log(runlog, "Job 5 ADV cache start; report_only=%s; cache=%s" % (report_only, CACHE))

    import requests
    session = requests.Session()
    session.headers.update({"User-Agent": _ua(), "Accept-Encoding": "identity"})

    entries = []
    for url in FILES:
        name = url.rsplit("/", 1)[-1]
        dest = CACHE / name
        if report_only:
            if not dest.exists():
                _log(runlog, "report-only: %s missing, skipping" % name)
                continue
            last_mod = "(report-only)"
        else:
            last_mod = download(session, url, dest, runlog)
        sha = _sha256(dest)
        size = dest.stat().st_size
        _log(runlog, "HASH %s sha256=%s bytes=%d" % (name, sha, size))
        entries.append({"name": name, "url": url, "sha256": sha,
                        "bytes": size, "last_modified": last_mod})

    # shape report across both zips
    shapes = []
    for e in entries:
        zp = CACHE / e["name"]
        _log(runlog, "SHAPE %s ..." % e["name"])
        shapes.append((e["name"], shape_report(zp)))

    # the probe -- 7B1 lives in part2
    probe = {"member": None, "error": "part2 not present"}
    for e in entries:
        if "part2" in e["name"]:
            _log(runlog, "PROBE %s in %s* ..." % (e["name"], PROBE_MEMBER_PREFIX))
            probe = term_probe(CACHE / e["name"])
            break

    write_outputs(entries, shapes, probe, runlog)

    print("")
    print("=== Job 5 ADV cache summary ===")
    for e in entries:
        print("  %-44s %10d bytes  sha256=%s" % (e["name"], e["bytes"], e["sha256"][:16] + "..."))
    if probe.get("error"):
        print("  probe: ERROR %s" % _ascii(probe["error"]))
    else:
        print("  probe member: %s" % _ascii(probe["member"]))
        print("  rows w/ 'capital': %d  | w/ 'credit fund': %d  (of %d scanned)"
              % (probe["term_rows"], probe["credit_rows"], probe["total_rows"]))
        if probe["samples"]:
            print("  first sample fund_name: %s" % _ascii(probe["samples"][0]["fund_name"])[:80])
    print("  outputs: MANIFEST.txt, SHAPE_REPORT.txt, TERM_PROBE.txt, CACHE_RUNLOG.txt in %s" % CACHE)


if __name__ == "__main__":
    main()
