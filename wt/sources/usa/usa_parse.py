"""USASpending award normalization + aggregation (pure, tested).

Resilient to field-label variation via an alias map; aggregates a recipient's DoW
award rows into the summary the extract carries (total obligation, count, FY range,
top award)."""
import re
_ALIASES = {
    "piid":   ("awardid", "piid", "generatedinternalid"),
    "amount": ("awardamount", "obligated", "totalobligation", "amount"),
    "agency": ("awardingagency",),
    "subagency": ("awardingsubagency", "awardingsubtieragency"),
    "start":  ("startdate", "periodofperformancestart"),
    "end":    ("enddate", "periodofperformancecurrent"),
    "type":   ("awardtype",),
}


def _norm(k):
    return re.sub(r"[^a-z0-9]", "", k.lower())


def normalize_award(rec):
    nk = {_norm(k): v for k, v in rec.items()}
    out = {}
    for field, subs in _ALIASES.items():
        val = next((v for nkey, v in nk.items() if any(s in nkey for s in subs)), "")
        out[field] = val
    try:
        out["amount"] = float(str(out["amount"]).replace(",", "").replace("$", "") or 0)
    except ValueError:
        out["amount"] = 0.0
    return out


def _year(d):
    m = re.match(r"(\d{4})", str(d) or "")
    return int(m.group(1)) if m else None


def aggregate_awards(rows):
    awards = [normalize_award(r) for r in rows]
    total = sum(a["amount"] for a in awards)
    years = [y for a in awards if (y := _year(a["start"])) is not None]
    top = max(awards, key=lambda a: a["amount"], default=None)
    return {
        "total_obligation": total,
        "award_count": len(awards),
        "fy_min": min(years) if years else None,
        "fy_max": max(years) if years else None,
        "top_piid": top["piid"] if top else "",
        "top_amount": top["amount"] if top else 0.0,
        "agencies": sorted({a["agency"] for a in awards if a["agency"]}),
    }
