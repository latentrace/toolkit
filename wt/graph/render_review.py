"""Render-only adjudication review page (data file -> self-contained HTML).

The render_radar "paint from a staged file, never a live fetch" pattern,
applied to the near-miss REVIEW residual (and any spot-check sample): one
self-contained HTML page a browser or SendUserFile surfaces, so the human
adjudicates over rendered evidence instead of raw CSV rows.

Evidence-RICH by design. Context starvation (wt/graph/preannotate.py) is an
anti-correlation device for MODEL packets only; the HUMAN gate is designed
to see the evidence (the near-miss check attaches near-neighbor evidence; canon notes
carry prior adjudications). This page therefore shows the flagger's basis,
all_matches, suggested_note, and the canon node's identity fields and notes.

The advisory, when present, renders as a labeled column — a column,
not a decision (the human adjudicates every disposition).
Render-only: no write-back, no JS state, no canon read at render time (callers
pass staged rows); writes exactly the caller's output path. The page carries
no command to run.

Run: python3 -m wt.graph.render_review <near_miss_report.csv> <batch_id>
         [--advisories preannotate_out.csv] [--out path]
"""
import argparse
import csv
import html
import sys
from pathlib import Path

from wt import paths

_DISP_COLOR = {"LINK": "#1f9d55", "HOLD": "#c98a00", "REVIEW": "#3b7dd8",
               "CLEAR": "#777"}
_NODE_FIELDS = ("schema", "jurisdiction", "leiCode", "tier")

_CSS = """
body{font:14px/1.45 system-ui,sans-serif;margin:24px;background:#fafafa;color:#222}
.card{display:flex;background:#fff;border:1px solid #ddd;border-radius:8px;
      margin:14px 0;overflow:hidden}
.bar{width:6px}
.body{padding:12px 16px;flex:1}
.name{font-size:16px;font-weight:600}
.pair{display:flex;gap:24px;margin:8px 0}
.col{flex:1;background:#f6f8fa;border-radius:6px;padding:8px 10px}
.col h4{margin:0 0 4px;font-size:12px;color:#555;text-transform:uppercase}
.ev{margin:6px 0;font-size:13px}
.ev b{color:#555}
.advisory{display:inline-block;border:1px dashed #888;border-radius:10px;
          padding:1px 8px;font-size:11px;margin-left:8px}
.note{border:1px solid #bbb;border-radius:6px;background:#fffef2;
      min-height:2.2em;padding:6px 10px;margin:8px 0;font-size:13px;color:#666}
"""


def _esc(v):
    return html.escape(str(v or ""))


def _node_col(node):
    if not node:
        return "<div class='col'><h4>canon</h4><i>no near node</i></div>"
    rows = "".join("<div class='ev'><b>%s</b> %s</div>" % (f, _esc(node.get(f, "")))
                   for f in _NODE_FIELDS if node.get(f))
    return ("<div class='col'><h4>canon %s</h4><div class='name'>%s</div>%s"
            "<div class='ev'><b>notes</b> %s</div></div>"
            % (_esc(node.get("id", "")), _esc(node.get("name", "")), rows,
               _esc(node.get("notes", ""))))


def _item(r, node, advisory):
    disp = r.get("disposition", "REVIEW")
    color = _DISP_COLOR.get(disp, "#777")
    adv = ("<span class='advisory'>advisory: %s</span>" % _esc(advisory)
           if advisory else "<span class='advisory'>unannotated</span>")
    return """
  <div class="card"><div class="bar" style="background:%s"></div>
    <div class="body">
      <div class="name">%s <span style="color:%s">%s</span>%s</div>
      <div class="pair">
        <div class="col"><h4>candidate %s</h4><div class="name">%s</div></div>
        %s
      </div>
      <div class="ev"><b>basis</b> %s</div>
      <div class="ev"><b>all_matches</b> %s</div>
      <div class="ev"><b>suggested_note</b> %s</div>
      <div class="note">your note (open-ended; gut-level is the point):</div>
    </div>
  </div>""" % (color, _esc(r.get("cand_name")), color, _esc(disp), adv,
               _esc(r.get("cand_id")), _esc(r.get("cand_name")),
               _node_col(node), _esc(r.get("basis")),
               _esc(r.get("all_matches")), _esc(r.get("suggested_note")))


def render(report_rows, nodes, batch_id, advisories=None):
    advisories = advisories or {}
    items = "".join(_item(r, nodes.get(r.get("near_id", "")),
                          advisories.get(r.get("cand_id", "")))
                    for r in report_rows)
    return ("<!doctype html><meta charset='utf-8'>"
            "<title>Adjudication review — %s</title><style>%s</style>"
            "<h2>Adjudication review — batch %s (%d items)</h2>"
            "<p>The human adjudicates every disposition; "
            "an advisory is a column, not a decision. Fill the note.</p>%s"
            % (_esc(batch_id), _CSS, _esc(batch_id), len(report_rows), items))


def write_page(report_rows, nodes, out_path, batch_id, advisories=None):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render(report_rows, nodes, batch_id, advisories),
                        encoding="utf-8")
    return out_path


def _read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("report_csv")
    ap.add_argument("batch_id")
    ap.add_argument("--advisories", default=None,
                    help="preannotate output csv (cand_id,advisory cols)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    rows = [r for r in _read_csv(args.report_csv)
            if r.get("disposition") in ("REVIEW", "HOLD")]
    import pandas as pd
    nodes = {r["id"]: r for r in
             pd.read_csv(paths.NODES, dtype=str).fillna("").to_dict("records")}
    advisories = None
    if args.advisories:
        advisories = {r.get("cand_id", ""): r.get("advisory", "")
                      for r in _read_csv(args.advisories)}
    out = Path(args.out) if args.out else (
        paths.WORK / "review_page" / ("%s_review.html" % args.batch_id))
    write_page(rows, nodes, out, args.batch_id, advisories)
    print("review page -> %s (%d REVIEW/HOLD items; render-only, no canon "
          "write)" % (out, len(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
