"""GovInfo payloads -> normalized records -> staged document candidates. PURE: no I/O, no
egress, no canon write. Unit-tested on frozen fixtures that are API-SHAPED from prior
knowledge; the kickoff probe verifies the live shape and a departure is a
SchemaMismatch STOP here, never a silently adapted zero.

Every record a package yields is a Tier A publication at its custodian: it may enter a
deliverable as a quotation or close citation chipped [Primary] with a ledger row, and it reaches
data/*.csv only through a kickoff and the graph-mutation gate. This module stages candidates in
the shape of documents_v2.csv so the reviewer reads a diff, not a payload; the id is minted at
apply, never here.
"""
from wt.sources._base.applyutil import wrap_external
from wt.sources._base.rawcache import SchemaMismatch

CUSTODIAN = "Government Publishing Office (govinfo.gov)"
TIER = "A"

# GovInfo collection code -> the canon doc_type (inputs/vocab/doc_type.csv). Codes are prior
# knowledge; an unknown code lands as official_record and is reported, never dropped.
COLLECTION_DOC_TYPE = {
    "FR": "regulatory",              # Federal Register: rules, notices, presidential documents
    "CFR": "regulatory",
    "CPD": "executive_order",        # Compilation of Presidential Documents
    "PLAW": "official_record",       # Public and private laws
    "BILLS": "congressional_record",
    "CRPT": "congressional_record",  # committee reports
    "CHRG": "congressional_record",  # hearings
    "CREC": "congressional_record",  # Congressional Record
    "USCOURTS": "court_opinion",
    "GAOREPORTS": "official_record",
    "PLUMBOOK": "official_record",
    "BUDGET": "official_record",
}
DEFAULT_DOC_TYPE = "official_record"

DOC_COLUMNS = ["id", "name", "type", "doc_type", "outlet", "sourceUrl", "archive_url", "date",
               "tier", "notes", "contentHash"]
CANDIDATE_EXTRA = ["package_id", "granule_id", "collection", "date_issued", "government_author",
                   "pdf_url", "xml_url", "mods_url", "details_url"]


def _require(obj, keys, where):
    if not isinstance(obj, dict):
        raise SchemaMismatch("%s: expected an object, got %s" % (where, type(obj).__name__))
    missing = [k for k in keys if k not in obj]
    if missing:
        raise SchemaMismatch("%s: missing %s (keys seen: %s)"
                             % (where, missing, sorted(obj)[:12]))


def _links(download):
    """The rendition links a summary or search hit carries, by kind."""
    out = {}
    if isinstance(download, dict):
        for k, v in download.items():
            if isinstance(v, str) and v:
                out[k.replace("Link", "").lower()] = v
    return out


def normalize_collections(payload):
    _require(payload, ["collections"], "collections")
    rows = []
    for c in payload["collections"]:
        _require(c, ["collectionCode", "collectionName"], "collections[]")
        rows.append({"code": c["collectionCode"], "name": c["collectionName"],
                     "packages": c.get("packageCount"), "granules": c.get("granuleCount")})
    return rows


def normalize_search_results(pages):
    """Search page payloads -> one row per hit. A page without ``results`` is a STOP."""
    rows, seen = [], set()
    for p in pages:
        _require(p, ["results"], "search")
        if not isinstance(p["results"], list):
            raise SchemaMismatch("search: results is not a list")
        for r in p["results"]:
            _require(r, ["packageId", "title"], "search.results[]")
            key = (r["packageId"], r.get("granuleId") or "")
            if key in seen:
                continue
            seen.add(key)
            authors = r.get("governmentAuthor") or []
            if isinstance(authors, str):
                authors = [authors]
            links = _links(r.get("download"))
            rows.append({
                "package_id": r["packageId"],
                "granule_id": r.get("granuleId") or "",
                "title": " ".join(str(r["title"]).split()),
                "collection": r.get("collectionCode") or "",
                "date_issued": r.get("dateIssued") or "",
                "last_modified": r.get("lastModified") or "",
                "government_author": "; ".join(str(a) for a in authors),
                "result_link": r.get("resultLink") or "",
                "pdf_url": links.get("pdf", ""),
                "xml_url": links.get("xml", ""),
                "htm_url": links.get("txt", "") or links.get("htm", ""),
                "mods_url": links.get("mods", ""),
            })
    return rows


def search_count(pages):
    """The custodian's total for the query (the first page's ``count``), else the rows seen."""
    for p in pages:
        if isinstance(p, dict) and isinstance(p.get("count"), int):
            return p["count"]
    return sum(len(p.get("results") or []) for p in pages if isinstance(p, dict))


def normalize_package_summary(payload):
    _require(payload, ["packageId", "title", "collectionCode"], "package summary")
    links = _links(payload.get("download"))
    return {
        "package_id": payload["packageId"],
        "title": " ".join(str(payload["title"]).split()),
        "collection": payload["collectionCode"],
        "collection_name": payload.get("collectionName") or "",
        "category": payload.get("category") or "",
        "date_issued": payload.get("dateIssued") or "",
        "last_modified": payload.get("lastModified") or "",
        "government_author": "; ".join(
            str(payload[k]) for k in ("governmentAuthor1", "governmentAuthor2")
            if payload.get(k)),
        "publisher": payload.get("publisher") or "",
        "document_type": payload.get("documentType") or "",
        "pages": payload.get("pages") or "",
        "details_url": payload.get("detailsLink") or "",
        "granules_url": payload.get("granulesLink") or "",
        "pdf_url": links.get("pdf", ""),
        "xml_url": links.get("xml", ""),
        "htm_url": links.get("txt", "") or links.get("htm", ""),
        "mods_url": links.get("mods", ""),
        "zip_url": links.get("zip", ""),
    }


def normalize_granules(pages):
    rows = []
    for p in pages:
        _require(p, ["granules"], "granules")
        for g in p["granules"]:
            _require(g, ["granuleId", "title"], "granules[]")
            rows.append({"granule_id": g["granuleId"],
                         "title": " ".join(str(g["title"]).split()),
                         "granule_class": g.get("granuleClass") or "",
                         "granule_link": g.get("granuleLink") or ""})
    return rows


def normalize_published(pages):
    rows = []
    for p in pages:
        _require(p, ["packages"], "published")
        for pk in p["packages"]:
            _require(pk, ["packageId", "title"], "published.packages[]")
            rows.append({"package_id": pk["packageId"],
                         "title": " ".join(str(pk["title"]).split()),
                         "collection": pk.get("docClass") or "",
                         "date_issued": pk.get("dateIssued") or "",
                         "last_modified": pk.get("lastModified") or "",
                         "package_link": pk.get("packageLink") or ""})
    return rows


def doc_type_for(collection):
    return COLLECTION_DOC_TYPE.get((collection or "").upper(), DEFAULT_DOC_TYPE)


def document_candidate(rec, today, content_hash="", tag_source="GOVINFO"):
    """A documents_v2-shaped candidate row from a search hit or a package summary. The id is
    blank (minted at apply); the sourceUrl prefers the PDF rendition, then the details page;
    the note carries the provenance tag and the title delimited as external text."""
    pid = rec.get("package_id", "")
    gid = rec.get("granule_id", "")
    url = rec.get("pdf_url") or rec.get("details_url") or rec.get("result_link") \
        or "https://www.govinfo.gov/app/details/%s" % (pid + ("/" + gid if gid else ""))
    note = "[%s %s: src=%s; URL=%s] %s" % (tag_source, today, "package " + pid + (
        " granule " + gid if gid else ""), url, wrap_external(rec.get("title", "")))
    row = {c: "" for c in DOC_COLUMNS}
    row.update({
        "name": rec.get("title", ""),
        "type": "Document",
        "doc_type": doc_type_for(rec.get("collection")),
        "outlet": CUSTODIAN,
        "sourceUrl": url,
        "date": rec.get("date_issued", ""),
        "tier": TIER,
        "notes": note,
        "contentHash": content_hash,
    })
    for c in CANDIDATE_EXTRA:
        row[c] = rec.get(c, "")
    row["collection"] = rec.get("collection", "")
    return row
