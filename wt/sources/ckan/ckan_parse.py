"""Shape checks, flattening, injection-scan flags and the snapshot diff for CKAN Action API payloads.

A CKAN answer is ``{"help", "success", "result"}`` or, on failure, ``{"success": false, "error":
{"__type", "message"}}`` (docs.ckan.org/en/latest/api/). A payload that is not that shape is a
SchemaMismatch STOP naming the field; a ``success: false`` answer is a CkanError whose ``kind`` the
driver reads (a dataset that is not found is a fact about the portal, not a crash).

Everything a portal returns as free text is data. It is flagged here with the project's injection
scan (``raw=True``, the setting for a single piece of external text) and kept byte-faithful: the scan
marks, it never rewrites.
"""
import re
import unicodedata
from urllib.parse import urlsplit

from wt.security.injection_scan import scan_text
from wt.sources._base.rawcache import SchemaMismatch

DATASET_COLUMNS = ["dataset_id", "name", "title", "organization", "metadata_created",
                   "metadata_modified", "license_id", "state", "private", "num_resources",
                   "portal_url", "notes", "scan"]
RESOURCE_COLUMNS = ["dataset_id", "resource_id", "name", "format", "url", "url_host",
                    "host_pinned", "size", "last_modified", "mimetype", "hash", "scan"]
DIFF_COLUMNS = ["change", "dataset_id", "resource_id", "field", "prior", "current"]
RESOURCE_FIELDS = ("url", "format", "size", "last_modified", "hash")

_KINDS = {"Not Found Error": "not-found", "Authorization Error": "not-authorized",
          "Validation Error": "validation"}


class CkanError(RuntimeError):
    """A ``success: false`` answer. ``kind`` is not-found, not-authorized, validation or other.
    ``str()`` carries the kind and HTTP status only; the portal's own message is portal text, so it
    is kept apart in ``portal_message`` (escaped to ASCII) for a data file and never printed."""

    def __init__(self, kind, message, status=None):
        super().__init__("CKAN %s%s" % (kind, " (HTTP %s)" % status if status else ""))
        self.kind = kind
        self.status = status
        self.portal_message = message

    @classmethod
    def from_payload(cls, payload, status=None):
        err = payload.get("error") if isinstance(payload, dict) else None
        err = err if isinstance(err, dict) else {}
        kind = _KINDS.get(err.get("__type"), "other")
        return cls(kind, _ascii(err.get("message") or err.get("__type") or "no message"), status)


def _ascii(text, limit=160):
    flat = " ".join(str(text).split())[:limit]
    return flat.encode("ascii", "backslashreplace").decode("ascii")


def _s(v):
    return "" if v is None else " ".join(str(v).split())


def text_of(v):
    """A CKAN text field as one string. opendata.swiss publishes titles as a language map
    ({"de": ..., "en": ...}); the values join in sorted language order so the cell is stable."""
    if isinstance(v, dict):
        return " | ".join(_s(v[k]) for k in sorted(v) if _s(v[k]))
    return _s(v)


_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r")
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def safe_id(value):
    """A portal id fit to print: a short run of letters, digits and ``_.-``, else a fixed
    placeholder. CKAN ids are UUIDs or slugs; anything else is portal text and is not echoed."""
    v = _s(value)
    return v if _ID.match(v) else "(non-conforming id)"


def neutralise_cell(value):
    """A cell a spreadsheet will not run as a formula. A string that starts with ``=``, ``+``,
    ``-``, ``@``, tab or carriage return gets a leading apostrophe, the usual defence; a plain
    number (a size, a count) is left alone. The raw value stays in package.json and the raw cache."""
    if isinstance(value, str) and value.startswith(_FORMULA_LEAD) and not _NUMBER.match(value):
        return "'" + value
    return value


def neutralise_rows(rows):
    """The rows with every cell passed through neutralise_cell. Applied once, before the CSV is
    written and before the snapshot diff, so what the diff compares is what sits on disk."""
    return [{k: neutralise_cell(v) for k, v in r.items()} for r in rows]


def has_unsafe_url_chars(url):
    """Whitespace, control characters or a backslash anywhere in the raw URL. Python's parser drops
    some of these (tab, CR, LF) and WHATWG parsers turn a backslash into a slash, so a URL that
    carries one can name one host to us and another to whatever fetches it later."""
    return any(ch == "\\" or ord(ch) <= 32 or ord(ch) == 127 for ch in url)


def pinned_host(url, hosts):
    """``(hostname, ok)``: ``ok`` only for an https URL on one of ``hosts`` with no userinfo, no
    backslash, no whitespace or control character, and the default port. Anything stranger is not
    pinned, however its host parses (the differential between parsers is the attack)."""
    if not isinstance(url, str) or not url or has_unsafe_url_chars(url):
        return "", False
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return "", False
    ok = (parts.scheme == "https" and bool(host) and host in hosts and "@" not in parts.netloc
          and port in (None, 443))
    return host, ok


def looks_like_ckan_error(payload):
    return isinstance(payload, dict) and payload.get("success") is False


def unwrap(payload):
    """The ``result`` of a successful answer. STOP on a payload that is not a CKAN answer."""
    if not isinstance(payload, dict) or "success" not in payload:
        raise SchemaMismatch("ckan: payload is not a CKAN answer (no success key)")
    if payload["success"] is not True:
        raise CkanError.from_payload(payload)
    if "result" not in payload:
        raise SchemaMismatch("ckan: successful answer lacks result")
    return payload["result"]


def scan_flags(*texts):
    """Injection-scan labels for a row's free text, as ``label:SEVERITY`` joined by ``;`` (empty
    when clean). The scan is READ-ONLY; the text it flags is left as the portal sent it."""
    found = []
    for t in texts:
        for label, sev, _snip in scan_text(t or "", raw=True):
            tag = "%s:%s" % (label, sev)
            if tag not in found:
                found.append(tag)
    return ";".join(found)


def check_search(result):
    if not isinstance(result, dict) or not isinstance(result.get("results"), list):
        raise SchemaMismatch("ckan: package_search result lacks a results list")
    if not isinstance(result.get("count"), int):
        raise SchemaMismatch("ckan: package_search result lacks an integer count")


def search_count(pages):
    return pages[0]["count"] if pages else None


def _org(pkg):
    org = pkg.get("organization")
    return text_of(org.get("title") or org.get("name")) if isinstance(org, dict) else ""


def flatten_package(pkg, portal_hosts, portal_base=""):
    """One package dict to ``(dataset_row, [resource_rows])``. STOP when ``id`` or ``name`` is
    missing, or a resource lacks ``id`` or ``url``."""
    if not isinstance(pkg, dict):
        raise SchemaMismatch("ckan: package is not an object")
    missing = [k for k in ("id", "name") if k not in pkg]
    if missing:
        raise SchemaMismatch("ckan: package lacks %s" % ", ".join(missing))
    title, notes = text_of(pkg.get("title")), text_of(pkg.get("notes"))
    resources = pkg.get("resources")
    if resources is None:
        resources = []
    if not isinstance(resources, list):
        raise SchemaMismatch("ckan: package %s resources is not a list" % safe_id(pkg["id"]))
    res_rows = []
    for r in resources:
        if not isinstance(r, dict) or "id" not in r or "url" not in r:
            raise SchemaMismatch("ckan: a resource of %s lacks id or url" % safe_id(pkg["id"]))
        url = _s(r["url"])
        host, pinned = pinned_host(url, portal_hosts)
        if not host:                     # shown for the reader; never the basis of the pin flag
            try:
                host = (urlsplit(url).hostname or "").lower()
            except ValueError:
                host = ""
        rname, rdesc = text_of(r.get("name")), text_of(r.get("description"))
        res_rows.append({
            "dataset_id": _s(pkg["id"]), "resource_id": _s(r["id"]), "name": rname,
            "format": _s(r.get("format")), "url": url, "url_host": host,
            "host_pinned": "Y" if pinned else "N",
            "size": _s(r.get("size")), "last_modified": _s(r.get("last_modified"))[:19],
            "mimetype": _s(r.get("mimetype")), "hash": _s(r.get("hash")),
            "scan": scan_flags(rname, rdesc, url)})
    ds_row = {
        "dataset_id": _s(pkg["id"]), "name": _s(pkg["name"]), "title": title,
        "organization": _org(pkg), "metadata_created": _s(pkg.get("metadata_created"))[:19],
        "metadata_modified": _s(pkg.get("metadata_modified"))[:19],
        "license_id": _s(pkg.get("license_id")), "state": _s(pkg.get("state")),
        "private": _s(pkg.get("private")), "num_resources": len(res_rows),
        "portal_url": "%s/dataset/%s" % (portal_base.rstrip("/"), _s(pkg["name"]))
        if portal_base else "",
        "notes": notes,
        "scan": scan_flags(title, notes, _s(pkg["name"]), _org(pkg))}
    return ds_row, res_rows


def flatten_search(pages, portal_hosts, portal_base=""):
    """Dataset and resource rows for every package across the pages, deduplicated on id."""
    ds_rows, res_rows, seen = [], [], set()
    for payload in pages:
        check_search(payload)
        for pkg in payload["results"]:
            ds, rs = flatten_package(pkg, portal_hosts, portal_base)
            if ds["dataset_id"] in seen:
                continue
            seen.add(ds["dataset_id"])
            ds_rows.append(ds)
            res_rows.extend(rs)
    return ds_rows, res_rows


def diff_snapshots(prior_ds, prior_res, cur_ds, cur_res):
    """Changes between two snapshots of the same query or dataset.

    ``dataset-new`` and ``dataset-absent`` mean in or out of THIS result set; for a search that is
    ranking and the row cap as much as the portal, so the driver reads an absence as a lead to
    look at, never as a removal. Only ``--show`` on one dataset can say a dataset is gone."""
    out = []
    p_ds = {r["dataset_id"]: r for r in prior_ds}
    c_ds = {r["dataset_id"]: r for r in cur_ds}
    p_res = {(r["dataset_id"], r["resource_id"]): r for r in prior_res}
    c_res = {(r["dataset_id"], r["resource_id"]): r for r in cur_res}
    for did in sorted(set(c_ds) - set(p_ds)):
        out.append({"change": "dataset-new", "dataset_id": did, "resource_id": "", "field": "",
                    "prior": "", "current": c_ds[did]["name"]})
    for did in sorted(set(p_ds) - set(c_ds)):
        out.append({"change": "dataset-absent", "dataset_id": did, "resource_id": "", "field": "",
                    "prior": p_ds[did]["name"], "current": ""})
    for did in sorted(set(c_ds) & set(p_ds)):
        for f in ("metadata_modified", "license_id", "state"):
            if p_ds[did][f] != c_ds[did][f]:
                out.append({"change": "dataset-modified", "dataset_id": did, "resource_id": "",
                            "field": f, "prior": p_ds[did][f], "current": c_ds[did][f]})
    both = set(p_ds) & set(c_ds)
    for key in sorted(k for k in set(c_res) - set(p_res) if k[0] in both):
        out.append({"change": "resource-new", "dataset_id": key[0], "resource_id": key[1],
                    "field": "url", "prior": "", "current": c_res[key]["url"]})
    for key in sorted(k for k in set(p_res) - set(c_res) if k[0] in both):
        out.append({"change": "resource-absent", "dataset_id": key[0], "resource_id": key[1],
                    "field": "url", "prior": p_res[key]["url"], "current": ""})
    for key in sorted(set(p_res) & set(c_res)):
        for f in RESOURCE_FIELDS:
            if p_res[key][f] != c_res[key][f]:
                out.append({"change": "resource-changed", "dataset_id": key[0],
                            "resource_id": key[1], "field": f, "prior": p_res[key][f],
                            "current": c_res[key][f]})
    return out


def printable(text, limit=60):
    """A portal string made safe to print: NFC, one line, ASCII-escaped, shortened. The run digest
    and the console carry ids and counts; where a name is shown it goes through this."""
    flat = " ".join(unicodedata.normalize("NFC", str(text)).split())[:limit]
    return flat.encode("ascii", "backslashreplace").decode("ascii")
