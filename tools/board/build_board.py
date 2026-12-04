#!/usr/bin/env python3
"""Latent Trace Work Board generator.

Deterministic parse of the two living checklists ->
a single self-contained kanban HTML artifact.

  docs/tasks.md                 -> track "graph"    (graph-engineering backlog)
  docs/outreach/Director_Todo.md -> track "director" (founder / outreach / legal / brand)

Re-run any time to refresh the board with the current file contents.
The human's column placement / ordering lives in the page (localStorage),
keyed by a stable card id, so a refresh never disturbs the board layout.

  python3 tools/board/build_board.py

Writes:  tools/board/latentrace_board.html  (durable, in-repo)
         <outputs>/latentrace_board.html     (scratch copy, if the dir exists)
"""
import re, json, hashlib, datetime, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
TASKS = os.path.join(REPO, "docs", "tasks.md")
DIRECTOR = os.path.join(REPO, "docs", "outreach", "Director_Todo.md")

COLS = ["next", "inprogress", "blocked", "backlog", "done"]

# ---------------------------------------------------------------- text helpers
def collapse_ws(s):
    return re.sub(r"\s+", " ", s).strip()

def strip_md(s):
    s = re.sub(r"~~(.+?)~~", r"\1", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`(.+?)`", r"\1", s)
    s = re.sub(r"\[\[(.+?)\]\]", r"\1", s)
    s = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", s)
    s = re.sub(r"\[(.+?)\]\((.+?)\)", r"\1", s)   # links -> text
    return collapse_ws(s)

# value vs effort: read from the card body's VALUE/EFFORT field, High/Med/Low per
# axis ("High value, Low effort"). High value + Low effort is the quick-win
# quadrant the board lights. Absent field -> ("", "", False), no chip rendered.
VE_MAP = {"high": "H", "medium": "M", "med": "M", "low": "L"}
def value_effort(detail):
    d = detail or ""
    v = re.search(r"\b(high|medium|med|low)\s+value\b", d, re.I)
    e = re.search(r"\b(high|medium|med|low)\s+effort\b", d, re.I)
    val = VE_MAP.get(v.group(1).lower(), "") if v else ""
    eff = VE_MAP.get(e.group(1).lower(), "") if e else ""
    return val, eff, (val == "H" and eff == "L")

KNOWN_TAGS = ("QW", "BB", "FILL", "HOLD", "PARK", "GATE", "ADR", "ER",
              "DOSSIER", "LITIGATION")

def looks_like_tag(b):
    bb = strip_md(b).strip()
    return bool(re.match(r"^\[.+\]$", bb))

def card_id(track, title):
    h = hashlib.sha1((track + "::" + title.lower()).encode("utf-8")).hexdigest()[:10]
    return track[0] + "_" + h

def shorten(title, n=88):
    t = title.strip()
    t = re.sub(r"^#\d+\s*(PRIORITY)?\s*[—–-]\s*", "", t)  # prose-priority prefix
    # cut at the first hard clause boundary so titles stay glanceable
    cuts = []
    for sep in [" (", ": ", " — ", " – ", " -- "]:
        i = t.find(sep)
        if i > 8:
            cuts.append(i)
    if cuts:
        t = t[:min(cuts)]
    t = t.rstrip(" :.-—–")
    if len(t) > n:
        t = t[:n - 1].rstrip() + "…"
    return t

def extract(body):
    """Return (tag, title) from a checklist/prose line body (no leading marker)."""
    done = ("_(done)_" in body) or body.strip().startswith("~~")
    bolds = re.findall(r"\*\*(.+?)\*\*", body)
    tag, title = None, None
    for b in bolds:
        bb = strip_md(b)
        if tag is None and re.match(r"^\[.+\]$", bb):
            tag = bb.strip("[]")
            continue
        if title is None and bb and not re.match(r"^\[.+\]$", bb):
            title = bb
            break
    if title is None:
        plain = strip_md(re.sub(r"\*\*\[.+?\]\*\*", "", body))
        title = plain if plain else "(untitled)"
    return tag, title, done

# ---------------------------------------------------------------- classification
def priority_rank(tag, title, line):
    """0 = none .. higher = more urgent flavor. Drives the dot colour/label."""
    t = (tag or "").upper()
    L = line.lower()
    if re.search(r"#1\b", title) or "high-pri" in L or "high priority" in L or "gate" in t:
        return ("p1", "P1")
    if re.search(r"#2\b", title):
        return ("p2", "P2")
    if re.search(r"#3\b", title) or t.startswith("BB"):
        return ("bb", t if t.startswith("BB") else "P3")
    if t == "QW":
        return ("qw", "QW")
    if t == "FILL":
        return ("fill", "FILL")
    if t in ("PARK", "HOLD"):
        return ("hold", t)
    if t:
        return ("tag", t)
    return ("none", "")

def default_col(track, section, group, tag, title, line, done):
    if done:
        return "done"
    t = (tag or "").upper()
    L = line.lower()
    g = (group or "").lower()
    sec = (section or "").lower()
    if track == "director":
        if "this week" in sec or "gate" in sec:
            return "next"
        if "standing" in sec or "hold" in sec:
            return "blocked"
        if "hold:" in L or "do not" in L:
            return "blocked"
        if "send now" in L:
            return "next"
        return "backlog"
    # graph track
    if t == "PARK":
        return "blocked"
    if "tomorrow" in g or "this week" in g:
        return "next"
    if re.search(r"#[123]\b", title) or "high priority" in g:
        return "next"
    if (re.search(r"\bhold\b", line[:60].lower()) or "gated on" in L
            or "blocked behind" in L or "until the" in L and "clears" in L):
        return "blocked"
    return "backlog"

# ---------------------------------------------------------------- parsing
def parse_file(path, track):
    cards = []
    if not os.path.exists(path):
        return cards
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    section = None        # nearest ## heading
    group = None          # nearest bold sub-header (FAST-FOLLOW, This week, ...)
    order = 0
    for raw in lines:
        line = raw.rstrip()
        if not line.strip():
            continue
        m = re.match(r"^#{1,3}\s+(.*)$", line)
        if m:
            section = strip_md(m.group(1))
            group = None
            continue
        # bold-led sub-header line (no checkbox) used purely as a grouping label
        is_check = re.match(r"^\s*-\s*\[[ xX]\]", line)
        is_prose_priority = re.match(r"^\s*\*\*#\d", line)  # "**#1 PRIORITY ...**"
        if not is_check and not is_prose_priority:
            hb = re.match(r"^\*\*(.+?)\*\*", line.strip())
            if hb and len(line.strip()) < 220 and ":" not in hb.group(1)[:3]:
                lbl = strip_md(hb.group(1))
                if re.search(r"FAST-FOLLOW|TOMORROW|HIGH PRIORITY|This week|#1 GATE|"
                             r"Outreach|Structure|Standing|New-source|Context-engineering",
                             lbl, re.I):
                    group = lbl
            # sub-bullets / continuation -> attach to previous card's detail
            if cards and re.match(r"^\s+[-*]\s+", raw):
                cards[-1]["detail"] += "\n" + collapse_ws(strip_md(line))
            continue
        body = re.sub(r"^\s*-\s*\[[ xX]\]\s*", "", line)
        tag, title_full, done = extract(body if is_check else line.strip())
        title = shorten(strip_md(title_full))
        pclass, plabel = priority_rank(tag, title_full, line)
        col = default_col(track, section, group, tag, title_full, line, done)
        order += 1
        cards.append({
            "id": card_id(track, title_full),
            "track": track,
            "srcTrack": track,
            "section": section or "",
            "group": group or "",
            "tag": (tag or ""),
            "pclass": pclass,
            "plabel": plabel,
            "title": title,
            "detail": strip_md(body if is_check else line.strip()),
            "defaultCol": col,
            "order": order,
            # exact source line (rstrip'd), so board write-back can locate this
            # item unambiguously in the file. Does NOT affect the card id.
            "raw": line,
            "srcFile": {"graph": "docs/tasks.md",
                        "director": "docs/outreach/Director_Todo.md"}[track],
        })
    # second pass: detail is fully assembled (sub-bullets appended), so value/
    # effort can be read off each card's complete body.
    for c in cards:
        if track == "graph":
            c["value"], c["effort"], c["quickwin"] = value_effort(c["detail"])
        else:
            c["value"], c["effort"], c["quickwin"] = "", "", False
    return cards

def build_cards():
    cards = parse_file(TASKS, "graph") + parse_file(DIRECTOR, "director")
    # de-dupe ids (rare title collisions) by appending an index
    seen = {}
    for c in cards:
        if c["id"] in seen:
            seen[c["id"]] += 1
            c["id"] = c["id"] + str(seen[c["id"]])
        else:
            seen[c["id"]] = 0
    return cards

# ---------------------------------------------------------------- HTML
def load_apply_config():
    """Optional write-back wiring (Drive folder id, apply task id, Drive create
    tool name). Absent -> the board's Apply button stays hidden and the board is
    a pure read view. Written once at activation; read on every build so the
    daily refresh keeps the button wired."""
    p = os.path.join(HERE, "board_apply_config.json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            pass
    return {}

def render(cards):
    data = {
        "generatedAt": datetime.datetime.now().astimezone().isoformat(timespec="minutes"),
        "cards": cards,
    }
    payload = json.dumps(data, ensure_ascii=False)
    html = HTML_TEMPLATE.replace("/*__DATA__*/null", payload)
    cfg = load_apply_config()
    html = html.replace("__DRIVE_FOLDER_ID__", cfg.get("folderId", ""))
    html = html.replace("__APPLY_TASK_ID__", cfg.get("taskId", ""))
    html = html.replace("__DRIVE_CREATE_TOOL__", cfg.get("driveTool", ""))
    return html

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Latent Trace · Work Board</title>
<style>
:root[data-theme="dark"]{
  color-scheme: dark;
  --bg:#0e1014; --surface:#181b22; --col-bg:#14161c; --col-bg2:#1d212a;
  --ink:#e7e9ee; --ink2:#c6cad4; --muted:#98a1b1; --faint:#6a7280; --line:#272b34;
  --accent:#7c83ff; --accent-soft:#23264a; --accent-strong:#9aa0ff;
  --chip-bg:rgba(255,255,255,.07);
  --warn-bg:#3a2a14; --warn-fg:#f0a85a; --danger-bg:#3a1d1f; --danger-fg:#f3787d;
  --ok-bg:#12241a; --ok-line:#1f3b2b; --done-bg:#13201a;
  --toast-bg:#e7e9ee; --toast-fg:#14161c;
  --dz-line:#333a45; --ph-bg:rgba(124,131,255,.12); --ph-line:#3b4250;
  --scrim:rgba(0,0,0,.55);
  --p1:#f0656a; --p2:#f59e42; --bb:#a78bfa; --qw:#4ade80; --fill:#60a5fa;
  --hold:#7f8896; --tag:#8b94a3; --none:#3a4150;
  --track-graph:#2bc4d4; --track-director:#e0a24e;
  --tc-graph-bg:#0e2c30; --tc-graph-fg:#5fd5e2; --tc-dir-bg:#322312; --tc-dir-fg:#e6b066;
  --shadow:0 1px 2px rgba(0,0,0,.5);
  --shadow-lift:0 14px 30px rgba(0,0,0,.6),0 4px 10px rgba(0,0,0,.5);
  --r:10px; --r-sm:7px;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}
:root{
  color-scheme: light;
  --bg:#f4f5f7; --surface:#ffffff; --col-bg:#eceef1; --col-bg2:#e7e9ee;
  --ink:#1c2024; --ink2:#33383f; --muted:#6b7280; --faint:#9aa1ab; --line:#e2e5ea;
  --accent:#4f46e5; --accent-soft:#eef0fe; --accent-strong:#4338ca;
  --chip-bg:rgba(0,0,0,.05);
  --warn-bg:#fde7d3; --warn-fg:#b5530a; --danger-bg:#fcdcdd; --danger-fg:#c0292e;
  --ok-bg:#f0fbf4; --ok-line:#d9f0e1; --done-bg:#f7fdf9;
  --toast-bg:#1c2024; --toast-fg:#ffffff;
  --dz-line:#cdd2db; --ph-bg:rgba(79,70,229,.05); --ph-line:#c2c8d2;
  --scrim:rgba(16,24,40,.34);
  --p1:#e5484d; --p2:#f0820a; --bb:#8b5cf6; --qw:#16a34a; --fill:#2563eb;
  --hold:#9aa1ab; --tag:#64748b; --none:#cbd2dc;
  --track-graph:#0e9aa8; --track-director:#b4690e;
  --tc-graph-bg:#e2f5f6; --tc-graph-fg:#0b7a86; --tc-dir-bg:#f6ecdd; --tc-dir-fg:#945609;
  --shadow:0 1px 2px rgba(16,24,40,.06),0 1px 3px rgba(16,24,40,.10);
  --shadow-lift:0 12px 24px rgba(16,24,40,.16),0 4px 8px rgba(16,24,40,.10);
  --r:10px; --r-sm:7px;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}
*{box-sizing:border-box}
html,body{margin:0;height:100%}
body{background:var(--bg);color:var(--ink);font-family:var(--sans);font-size:14px;line-height:1.45;
  -webkit-font-smoothing:antialiased;display:flex;flex-direction:column;overflow:hidden}

/* ---- topbar ---- */
.topbar{display:flex;align-items:center;gap:16px;padding:12px 20px;background:var(--surface);
  border-bottom:1px solid var(--line);flex:0 0 auto;flex-wrap:wrap}
.brand{font-weight:700;font-size:15px;letter-spacing:-.01em;display:flex;align-items:center;gap:9px}
.brand .dot{width:9px;height:9px;border-radius:50%;background:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.brand small{font-weight:500;color:var(--faint);font-size:12px;margin-left:2px}
.spacer{flex:1 1 auto}
.search{display:flex;align-items:center;gap:7px;background:var(--bg);border:1px solid var(--line);
  border-radius:8px;padding:6px 10px;min-width:190px}
.search input{border:0;background:transparent;outline:none;font-size:13px;width:100%;color:var(--ink)}
.search svg{flex:0 0 auto;color:var(--faint)}
.segmented{display:flex;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:2px}
.segmented button{border:0;background:transparent;color:var(--muted);font:inherit;font-size:12.5px;
  padding:5px 11px;border-radius:6px;cursor:pointer;display:flex;align-items:center;gap:6px}
.segmented button.on{background:var(--surface);color:var(--ink);box-shadow:var(--shadow);font-weight:600}
.seg-swatch{width:8px;height:8px;border-radius:2px}
.synced{font-size:11.5px;color:var(--faint);white-space:nowrap}
.synced b{color:var(--muted);font-weight:600}
.iconbtn{border:1px solid var(--line);background:var(--surface);border-radius:8px;padding:6px 10px;
  font:inherit;font-size:12.5px;color:var(--muted);cursor:pointer;display:flex;align-items:center;gap:6px}
.iconbtn:hover{color:var(--ink);border-color:#cfd4dc}

/* ---- board ---- */
.board{flex:1 1 auto;display:flex;gap:20px;padding:18px 20px 24px;overflow-x:auto;overflow-y:hidden;
  align-items:flex-start}
.col{flex:0 0 304px;width:304px;background:var(--col-bg);border-radius:14px;display:flex;flex-direction:column;
  max-height:100%;transition:background .15s}
.col.dragover{background:var(--col-bg2)}
.col-head{display:flex;align-items:center;gap:8px;padding:13px 14px 9px;position:sticky;top:0;
  border-radius:14px 14px 0 0;background:var(--col-bg);z-index:2}
.col-title{font-weight:650;font-size:13px;letter-spacing:.01em}
.col-count{font-size:11.5px;color:var(--muted);background:var(--chip-bg);border-radius:20px;
  padding:1px 8px;font-weight:600;font-variant-numeric:tabular-nums}
.col-count.over{background:var(--warn-bg);color:var(--warn-fg)}
.col-count.way-over{background:var(--danger-bg);color:var(--danger-fg)}
.col-head .grip{margin-left:auto;display:flex;gap:2px}
.col-head .mini{border:0;background:transparent;color:var(--faint);cursor:pointer;padding:3px;border-radius:5px;
  line-height:0}
.col-head .mini:hover{color:var(--ink);background:var(--chip-bg)}
.col-body{padding:4px 10px 12px;overflow-y:auto;overflow-x:hidden;flex:1 1 auto;
  display:flex;flex-direction:column;gap:9px;scrollbar-width:thin}
.col.collapsed{flex-basis:46px;width:46px}
.col.collapsed .col-body,.col.collapsed .col-add{display:none}
.col.collapsed .col-head{writing-mode:vertical-rl;height:100%;align-items:flex-start;gap:10px;padding-top:14px}

/* ---- card ---- */
.card{background:var(--surface);border-radius:var(--r);border:1px solid var(--line);
  border-left:3px solid var(--none);padding:10px 12px 9px;box-shadow:var(--shadow);cursor:grab;
  position:relative;transition:box-shadow .12s,transform .04s;outline:none}
.card:hover{box-shadow:0 2px 6px rgba(16,24,40,.12)}
.card:focus-visible{box-shadow:0 0 0 2px var(--accent)}
.card.tk-graph{border-left-color:var(--track-graph)}
.card.tk-director{border-left-color:var(--track-director)}
.card.dragging{opacity:.0001}            /* source slot ghost */
.card .ttl{font-size:13px;font-weight:600;line-height:1.32;color:var(--ink);
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}
.card .meta{display:flex;align-items:center;gap:7px;margin-top:8px;flex-wrap:wrap}
.pri{display:inline-flex;align-items:center;gap:5px;font-size:10.5px;font-weight:700;
  color:var(--muted);text-transform:uppercase;letter-spacing:.03em}
.pri .pdot{width:7px;height:7px;border-radius:50%;background:var(--none)}
.pri.p1 .pdot{background:var(--p1)} .pri.p1{color:var(--p1)}
.pri.p2 .pdot{background:var(--p2)} .pri.p2{color:var(--p2)}
.pri.bb .pdot{background:var(--bb)} .pri.bb{color:var(--bb)}
.pri.qw .pdot{background:var(--qw)} .pri.qw{color:var(--qw)}
.pri.fill .pdot{background:var(--fill)}
.pri.hold .pdot{background:var(--hold)}
.pri.tag .pdot{background:var(--tag)}
.sect{font-size:11px;color:var(--faint);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  max-width:150px}
.track-chip{font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  padding:1px 6px;border-radius:5px}
.track-chip.tk-graph{background:var(--tc-graph-bg);color:var(--tc-graph-fg)}
.track-chip.tk-director{background:var(--tc-dir-bg);color:var(--tc-dir-fg)}
.ve{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:700;letter-spacing:.02em;
  color:var(--muted);background:var(--chip-bg);border-radius:5px;padding:1px 6px;font-variant-numeric:tabular-nums;
  white-space:nowrap}
.ve b{font-weight:800;color:var(--ink2)}
.ve.qw{background:var(--ok-bg);color:var(--qw);border:1px solid var(--ok-line)}
.ve.qw b{color:var(--qw)}
.ve .star{font-size:10px;line-height:1;margin-right:1px}
.card .quick{position:absolute;top:7px;right:7px;display:flex;gap:3px;opacity:0;transition:opacity .1s}
.card:hover .quick,.card:focus-within .quick{opacity:1}
.qbtn{border:1px solid var(--line);background:var(--surface);border-radius:6px;width:24px;height:24px;
  display:flex;align-items:center;justify-content:center;cursor:pointer;color:var(--muted);line-height:0}
.qbtn:hover{color:var(--accent);border-color:var(--accent)}
.flag-done{position:absolute;bottom:8px;right:9px;font-size:10px;font-weight:700;color:var(--qw);
  display:none}
.card.pending .flag-done{display:block}
.card.pending{background:var(--done-bg)}

/* drop placeholder (insertion gap) */
.placeholder{border:2px dashed var(--ph-line);border-radius:var(--r);background:var(--ph-bg);
  flex:0 0 auto}
.dropzone-empty{border:2px dashed var(--dz-line);border-radius:var(--r);color:var(--faint);font-size:12px;
  text-align:center;padding:18px 8px;margin:2px 0}

/* floating drag avatar */
#avatar{position:fixed;z-index:999;pointer-events:none;width:300px;transform:scale(1.02);
  box-shadow:var(--shadow-lift);border-radius:var(--r);display:none;will-change:transform,top,left}

.col-add{padding:4px 10px 12px}
.add-input{width:100%;border:1px dashed var(--line);background:transparent;border-radius:8px;
  padding:8px 10px;font:inherit;font-size:12.5px;color:var(--ink);outline:none}
.add-input:focus{border-style:solid;border-color:var(--accent);background:var(--surface)}
.add-input::placeholder{color:var(--faint)}

/* ---- peek panel ---- */
.peek{position:fixed;top:0;right:0;height:100%;width:420px;max-width:92vw;background:var(--surface);
  box-shadow:-8px 0 30px rgba(16,24,40,.16);transform:translateX(100%);transition:transform .22s cubic-bezier(.2,.7,.2,1);
  z-index:50;display:flex;flex-direction:column}
.peek.open{transform:translateX(0)}
.peek-head{padding:18px 20px 14px;border-bottom:1px solid var(--line)}
.peek-head .row{display:flex;align-items:center;gap:8px;margin-bottom:10px}
.peek-head .ttl{font-size:16px;font-weight:700;line-height:1.3;margin:2px 0 0}
.peek-body{padding:16px 20px;overflow-y:auto;flex:1 1 auto}
.peek-body .lbl{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--faint);
  margin:14px 0 5px}
.peek-body .detail{font-size:13.5px;line-height:1.6;color:var(--ink2);white-space:pre-wrap;word-break:break-word}
.peek-foot{padding:13px 20px;border-top:1px solid var(--line);display:flex;gap:8px;flex-wrap:wrap}
.movebtns{display:flex;flex-wrap:wrap;gap:6px}
.movebtns button{border:1px solid var(--line);background:var(--surface);border-radius:7px;padding:6px 10px;
  font:inherit;font-size:12px;color:var(--muted);cursor:pointer}
.movebtns button:hover{border-color:var(--accent);color:var(--accent)}
.movebtns button.cur{background:var(--accent-soft);color:var(--accent);border-color:transparent;font-weight:600}
.close-x{margin-left:auto;border:0;background:transparent;font-size:20px;color:var(--faint);cursor:pointer;line-height:1}

/* ---- modal ---- */
.scrim{position:fixed;inset:0;background:var(--scrim);z-index:80;display:none;align-items:center;
  justify-content:center}
.scrim.open{display:flex}
.modal{background:var(--surface);border-radius:14px;box-shadow:var(--shadow-lift);width:420px;max-width:92vw;
  padding:22px 22px 18px}
.modal h3{margin:0 0 8px;font-size:16px}
.modal p{margin:0 0 8px;color:var(--ink2);font-size:13.5px;line-height:1.55}
.modal .fname{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;background:var(--bg);
  padding:1px 6px;border-radius:5px;color:var(--muted)}
.modal .acts{display:flex;gap:9px;justify-content:flex-end;margin-top:16px}
.btn{border:1px solid var(--line);background:var(--surface);border-radius:8px;padding:8px 15px;font:inherit;
  font-size:13px;font-weight:600;cursor:pointer;color:var(--muted)}
.btn:hover{border-color:#cfd4dc;color:var(--ink)}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff}
.btn.primary:hover{background:var(--accent-strong)}

/* ---- sync tray ---- */
.tray{position:fixed;left:20px;bottom:18px;z-index:40;background:var(--surface);border:1px solid var(--line);
  border-radius:12px;box-shadow:var(--shadow-lift);width:340px;max-width:90vw;display:none;overflow:hidden}
.tray.show{display:block}
.tray-head{display:flex;align-items:center;gap:8px;padding:11px 14px;background:var(--ok-bg);border-bottom:1px solid var(--ok-line)}
.tray-head b{font-size:13px}
.tray-head .n{background:var(--qw);color:#fff;border-radius:20px;font-size:11px;font-weight:700;padding:1px 8px}
.tray-list{max-height:180px;overflow-y:auto;padding:6px 0}
.tray-item{display:flex;align-items:center;gap:8px;padding:6px 14px;font-size:12.5px}
.tray-item .tt{flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tray-item .x{border:0;background:transparent;color:var(--faint);cursor:pointer;font-size:14px}
.tray-foot{padding:10px 14px;border-top:1px solid var(--line);display:flex;gap:8px}
.tray-foot .btn{flex:1 1 auto;text-align:center}
.toast{position:fixed;left:50%;bottom:26px;transform:translateX(-50%) translateY(20px);background:var(--toast-bg);
  color:var(--toast-fg);padding:9px 16px;border-radius:9px;font-size:13px;z-index:90;opacity:0;transition:all .2s;
  pointer-events:none}
.toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
.hint{font-size:11px;color:var(--faint)}
.hint a,.rename-hint a{color:var(--accent);text-decoration:none}
.hint a:hover{text-decoration:underline}
kbd{font-family:var(--sans);background:var(--bg);border:1px solid var(--line);border-bottom-width:2px;
  border-radius:5px;padding:0 5px;font-size:11px;color:var(--muted)}
.iconbtn.apply{color:var(--accent);border-color:var(--accent);font-weight:600}
.iconbtn.apply:hover{background:var(--accent-soft);color:var(--accent-strong)}
.apply-list{max-height:240px;overflow-y:auto;margin:10px 0 2px;border:1px solid var(--line);border-radius:8px}
.apply-row{display:flex;align-items:center;gap:8px;padding:7px 10px;font-size:12.5px;border-bottom:1px solid var(--line)}
.apply-row:last-child{border-bottom:0}
.apply-row .aa{flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--ink)}
.apply-row .af{color:var(--faint);font-size:11px;white-space:nowrap}
.apply-empty{color:var(--faint);font-size:12.5px;padding:10px}
</style>
</head>
<body>
<div class="topbar">
  <div class="brand"><span class="dot"></span> Latent Trace <small>Work Board</small></div>
  <div class="segmented" id="trackFilter">
    <button data-track="all" class="on">All</button>
    <button data-track="graph"><span class="seg-swatch" style="background:var(--track-graph)"></span>Graph</button>
    <button data-track="director"><span class="seg-swatch" style="background:var(--track-director)"></span>Director</button>
  </div>
  <div class="search">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4-4"/></svg>
    <input id="search" placeholder="Search work items…" autocomplete="off">
  </div>
  <div class="spacer"></div>
  <div class="synced">synced <b id="syncedAt">—</b></div>
  <button class="iconbtn apply" id="applyBtn" title="Write Done + reclassified items back to docs/tasks.md and docs/outreach/Director_Todo.md">Apply to files</button>
  <button class="iconbtn" id="themeBtn" title="Toggle light / dark"></button>
  <button class="iconbtn" id="resetBtn" title="Reset board layout to file defaults">Reset layout</button>
</div>

<div class="board" id="board"></div>

<!-- peek panel -->
<aside class="peek" id="peek">
  <div class="peek-head">
    <div class="row">
      <span class="track-chip" id="pkTrack"></span>
      <span class="pri" id="pkPri"><span class="pdot"></span><span class="ptxt"></span></span>
      <span class="ve" id="pkVE" style="display:none"></span>
      <button class="qbtn" id="pkEdit" title="Rename" style="margin-left:auto">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>
      </button>
      <button class="close-x" id="pkClose">&times;</button>
    </div>
    <h2 class="ttl" id="pkTitle"></h2>
    <input id="pkTitleInput" class="add-input" style="display:none;font-size:16px;font-weight:700;margin-top:4px">
    <div class="rename-hint hint" id="pkRenamed" style="display:none;margin-top:5px">renamed on board · <a href="#" id="pkRenameReset">revert to file name</a></div>
  </div>
  <div class="peek-body">
    <div class="lbl">Source</div>
    <div class="detail" id="pkSource"></div>
    <div class="lbl">Detail</div>
    <div class="detail" id="pkDetail"></div>
  </div>
  <div class="peek-foot">
    <div style="width:100%;margin-bottom:13px">
      <div class="lbl" style="margin-top:0">Track</div>
      <div class="movebtns" id="pkTrackBtns"></div>
      <div class="hint" id="pkTrackHint" style="margin-top:6px"></div>
    </div>
    <div style="width:100%">
      <div class="lbl" style="margin-top:0">Move to</div>
      <div class="movebtns" id="pkMove"></div>
    </div>
  </div>
</aside>

<!-- write-back confirm modal -->
<div class="scrim" id="scrim">
  <div class="modal">
    <h3>Mark complete in the source file?</h3>
    <p id="mdText"></p>
    <p class="hint">Leaving it in <b>Done</b> is enough: click <b>Apply to files</b> in the toolbar to
       delete it from <span class="fname" id="mdFile"></span> (delete-when-done), then the board
       refreshes. <b>Yes</b> also flags it in the manual tray as a fallback.</p>
    <div class="acts">
      <button class="btn" id="mdNo">No — board only</button>
      <button class="btn primary" id="mdYes">Yes — queue removal</button>
    </div>
  </div>
</div>

<!-- apply-to-files confirm modal (one-click write-back) -->
<div class="scrim" id="applyScrim">
  <div class="modal">
    <h3>Apply board changes to the source files?</h3>
    <p>Edits <span class="fname">docs/tasks.md</span> and <span class="fname">docs/outreach/Director_Todo.md</span>:
       <b><span id="applyDone">0</span></b> Done item(s) deleted (delete-when-done),
       <b><span id="applyReclass">0</span></b> reclassified (moved between files).
       A timestamped <span class="fname">.bak</span> is written first; the board refreshes after.</p>
    <div class="apply-list" id="applyList"></div>
    <div class="acts">
      <button class="btn" id="applyCancel">Cancel</button>
      <button class="btn primary" id="applyGo">Apply to files</button>
    </div>
  </div>
</div>

<!-- sync tray -->
<div class="tray" id="tray">
  <div class="tray-head"><b>Ready to remove from source</b><span class="n" id="trayN">0</span>
    <button class="mini" id="trayHide" style="margin-left:auto;border:0;background:transparent;cursor:pointer;color:var(--faint)">–</button></div>
  <div class="tray-list" id="trayList"></div>
  <div class="tray-foot">
    <button class="btn" id="trayClear">Clear</button>
    <button class="btn primary" id="trayCopy">Copy apply-command</button>
  </div>
</div>

<div id="avatar"></div>
<div class="toast" id="toast"></div>

<script>
(function(){ try{ if(localStorage.getItem("latentrace_board_theme")==="dark") document.documentElement.setAttribute("data-theme","dark"); }catch(e){} })();
const DATA = /*__DATA__*/null;
const COLS = [
  {id:"next",       label:"Next",         wip:6},
  {id:"inprogress", label:"In Progress",  wip:3},
  {id:"blocked",    label:"Blocked / Hold", wip:0},
  {id:"backlog",    label:"Backlog",      wip:0},
  {id:"done",       label:"Done",         wip:0},
];
const COL_IDS = COLS.map(c=>c.id);
const LS_KEY = "latentrace_board_v1";
const FILES = {graph:"docs/tasks.md", director:"docs/outreach/Director_Todo.md"};
// write-back wiring — substituted by build_board.py from board_apply_config.json
// (empty until activation; the Apply button hides itself when unset).
const APPLY = { folderId:"__DRIVE_FOLDER_ID__", taskId:"__APPLY_TASK_ID__", driveTool:"__DRIVE_CREATE_TOOL__" };

// ---- state ----
let store = loadStore();
function loadStore(){
  const d={placement:{},order:{},collapsed:{},pending:{},added:[],hidden:[],titles:{},tracks:{}};
  try{ return Object.assign(d, JSON.parse(localStorage.getItem(LS_KEY)||"{}")); }
  catch(e){ return d; }
}
function save(){ localStorage.setItem(LS_KEY, JSON.stringify(store)); }

let filterTrack = "all";
let search = "";
let cardsById = {};

function allCards(){
  const base = DATA.cards.concat(store.added||[]);
  return base.filter(c=>!(store.hidden||[]).includes(c.id)).map(c=>{
    const src = c.srcTrack || c.track;
    return Object.assign({}, c, {
      srcTrack: src,
      track: store.tracks[c.id] || src,
      title: store.titles[c.id] || c.title,
      origTitle: c.title
    });
  });
}
function colOf(c){ return store.placement[c.id] || c.defaultCol || "backlog"; }
function visible(c){
  if(filterTrack!=="all" && c.track!==filterTrack) return false;
  if(search){
    const s=(c.title+" "+c.detail+" "+c.tag+" "+c.section).toLowerCase();
    if(!s.includes(search)) return false;
  }
  return true;
}

// ---- render ----
const board = document.getElementById("board");
function render(){
  cardsById = {}; allCards().forEach(c=>cardsById[c.id]=c);
  board.innerHTML="";
  const byCol = {}; COL_IDS.forEach(id=>byCol[id]=[]);
  allCards().forEach(c=>{ const col=colOf(c); (byCol[col]||byCol.backlog).push(c); });
  COL_IDS.forEach(id=>{
    const ord = store.order[id]||[];
    byCol[id].sort((a,b)=>{
      let ia=ord.indexOf(a.id), ib=ord.indexOf(b.id);
      if(ia<0&&ib<0) return (a.order||0)-(b.order||0);
      if(ia<0) return 1; if(ib<0) return -1; return ia-ib;
    });
  });
  COLS.forEach(col=>{
    const collapsed = !!store.collapsed[col.id];
    const list = byCol[col.id];
    const shown = list.filter(visible);
    const el = document.createElement("div");
    el.className="col"+(collapsed?" collapsed":"");
    el.dataset.col=col.id;
    const cnt = list.length;
    let cntCls="", tip="";
    if(col.wip){
      if(cnt>col.wip){ cntCls=" over"; tip=' title="Soft WIP limit '+col.wip+' — '+(cnt-col.wip)+' over. Triage signal, not a block."'; }
      if(cnt>col.wip*1.7) cntCls=" way-over";
    }
    el.innerHTML =
      '<div class="col-head"><span class="col-title">'+col.label+'</span>'+
      '<span class="col-count'+cntCls+'"'+tip+'>'+cnt+'</span>'+
      '<span class="grip"><button class="mini" data-collapse="'+col.id+'" title="Collapse">'+(collapsed?'+':'–')+'</button></span></div>';
    const body=document.createElement("div"); body.className="col-body"; body.dataset.col=col.id;
    if(shown.length===0){
      const dz=document.createElement("div"); dz.className="dropzone-empty";
      dz.textContent = (search||filterTrack!=="all")?"No matching items":"Drop items here";
      body.appendChild(dz);
    } else {
      shown.forEach(c=>body.appendChild(cardEl(c)));
    }
    el.appendChild(body);
    if(!collapsed){
      const add=document.createElement("div"); add.className="col-add";
      add.innerHTML='<input class="add-input" placeholder="+ Add card…  (Enter)" data-add="'+col.id+'">';
      el.appendChild(add);
    }
    board.appendChild(el);
  });
  document.getElementById("syncedAt").textContent = fmt(DATA.generatedAt);
  renderTray();
  wireDrag();
}

function cardEl(c){
  const el=document.createElement("div");
  el.className="card tk-"+c.track+(store.pending[c.id]?" pending":"");
  el.tabIndex=0; el.dataset.id=c.id; el.draggable=false;
  const pri = c.plabel? '<span class="pri '+c.pclass+'"><span class="pdot"></span>'+esc(c.plabel)+'</span>' : '';
  const sect = c.section? '<span class="sect" title="'+esc(c.section)+'">'+esc(c.section)+'</span>' : '';
  const ve = (c.value||c.effort)
    ? '<span class="ve'+(c.quickwin?' qw':'')+'" title="'+(c.quickwin?'Quick win: high value, low effort':'Value vs effort (High/Med/Low)')+'">'
        +(c.quickwin?'<span class="star">&#9733;</span>':'')+'V<b>'+esc(c.value||'?')+'</b> E<b>'+esc(c.effort||'?')+'</b></span>'
    : '';
  el.innerHTML =
    '<div class="quick">'+
      '<button class="qbtn" data-peek="'+c.id+'" title="Open detail">'+
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg></button>'+
    '</div>'+
    '<div class="ttl">'+esc(c.title)+'</div>'+
    '<div class="meta">'+
      '<span class="track-chip tk-'+c.track+'">'+(c.track==="graph"?"Graph":"Director")+'</span>'+
      pri + ve + sect +
    '</div>'+
    '<span class="flag-done">✓ queued for removal</span>';
  return el;
}

function fmt(iso){ try{ const d=new Date(iso); return d.toLocaleString([], {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"});}catch(e){return iso;} }
function esc(s){ return (s||"").replace(/[&<>"]/g,m=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[m])); }

// ---- drag (pointer-based, physical) ----
let drag=null;
const avatar=document.getElementById("avatar");
function wireDrag(){
  board.querySelectorAll(".card").forEach(card=>{
    card.addEventListener("pointerdown", e=>{
      if(e.target.closest(".qbtn")) return;
      if(e.button!==0) return;
      startDrag(e, card);
    });
  });
}
function startDrag(e, card){
  const id=card.dataset.id;
  const rect=card.getBoundingClientRect();
  drag={id, card, offX:e.clientX-rect.left, offY:e.clientY-rect.top, w:rect.width, moved:false};
  card.setPointerCapture&&card.setPointerCapture(e.pointerId);
  document.addEventListener("pointermove", onMove);
  document.addEventListener("pointerup", onUp, {once:true});
}
let placeholder=null;
function ensurePlaceholder(h){
  if(!placeholder){ placeholder=document.createElement("div"); placeholder.className="placeholder"; }
  placeholder.style.height=h+"px";
  return placeholder;
}
function onMove(e){
  if(!drag) return;
  if(!drag.moved){
    const dx=Math.abs(e.clientX-(drag.card.getBoundingClientRect().left+drag.offX));
    drag.moved=true;
    // build avatar
    avatar.innerHTML=drag.card.outerHTML;
    avatar.firstChild.style.margin=0;
    avatar.style.width=drag.w+"px";
    avatar.style.display="block";
    drag.card.classList.add("dragging");
    ensurePlaceholder(drag.card.getBoundingClientRect().height);
  }
  avatar.style.left=(e.clientX-drag.offX)+"px";
  avatar.style.top=(e.clientY-drag.offY)+"px";

  // auto-scroll near board edges
  const edge=70, sp=18;
  if(e.clientX < board.getBoundingClientRect().left+edge) board.scrollLeft-=sp;
  else if(e.clientX > board.getBoundingClientRect().right-edge) board.scrollLeft+=sp;

  // find target column + insertion point
  const colEl=document.elementsFromPoint(e.clientX,e.clientY).find(el=>el.classList&&el.classList.contains("col"));
  document.querySelectorAll(".col").forEach(c=>c.classList.remove("dragover"));
  if(!colEl){ if(placeholder.parentNode) placeholder.remove(); return; }
  colEl.classList.add("dragover");
  const body=colEl.querySelector(".col-body");
  if(!body){ return; }
  // vertical autoscroll in column
  const br=body.getBoundingClientRect();
  if(e.clientY<br.top+40) body.scrollTop-=14; else if(e.clientY>br.bottom-40) body.scrollTop+=14;
  const dz=body.querySelector(".dropzone-empty"); if(dz) dz.remove();
  const cards=[...body.querySelectorAll(".card:not(.dragging)")];
  let next=null;
  for(const c of cards){ const r=c.getBoundingClientRect(); if(e.clientY < r.top+r.height/2){ next=c; break; } }
  if(next) body.insertBefore(placeholder,next); else body.appendChild(placeholder);
}
function onUp(e){
  document.removeEventListener("pointermove", onMove);
  if(!drag){ return; }
  const card=drag.card, id=drag.id;
  card.classList.remove("dragging");
  avatar.style.display="none"; avatar.innerHTML="";
  if(!drag.moved){ drag=null; return; }       // a click, not a drag -> let click handler peek
  const body=placeholder&&placeholder.parentNode;
  if(body){
    const targetCol=body.dataset.col;
    const ids=[...body.querySelectorAll(".card:not(.dragging)")].map(x=>x.dataset.id);
    const idx=[...body.children].indexOf(placeholder);
    // recompute order using placeholder position
    const ordered=[]; let placed=false;
    [...body.children].forEach(ch=>{
      if(ch===placeholder){ ordered.push(id); placed=true; }
      else if(ch.classList.contains("card")) ordered.push(ch.dataset.id);
    });
    if(!placed) ordered.push(id);
    const prevCol=colOf(cardsById[id]);
    commitMove(id, targetCol, ordered, prevCol);
  }
  if(placeholder&&placeholder.parentNode) placeholder.remove();
  drag=null;
}

function commitMove(id, targetCol, orderedIds, prevCol){
  store.placement[id]=targetCol;
  store.order[targetCol]=orderedIds;
  // remove id from other order lists
  COL_IDS.forEach(cid=>{ if(cid!==targetCol && store.order[cid]) store.order[cid]=store.order[cid].filter(x=>x!==id); });
  save();
  if(targetCol==="done" && prevCol!=="done"){
    promptWriteback(id);
  } else {
    if(targetCol!=="done" && store.pending[id]){ delete store.pending[id]; save(); }
    render();
  }
}

// ---- write-back confirm ----
let pendingCardId=null;
const scrim=document.getElementById("scrim");
function promptWriteback(id){
  const c=cardsById[id]; if(!c){ render(); return; }
  pendingCardId=id;
  document.getElementById("mdText").innerHTML='Move <b>'+esc(c.title)+'</b> to Done.';
  document.getElementById("mdFile").textContent=FILES[c.srcTrack||c.track]||"the source file";
  scrim.classList.add("open");
}
document.getElementById("mdYes").onclick=()=>{
  if(pendingCardId){ store.pending[pendingCardId]=true; save(); }
  scrim.classList.remove("open"); pendingCardId=null; render();
};
document.getElementById("mdNo").onclick=()=>{
  scrim.classList.remove("open"); pendingCardId=null; render();
};

// ---- sync tray ----
function renderTray(){
  const ids=Object.keys(store.pending||{}).filter(id=>store.pending[id]&&cardsById[id]);
  const tray=document.getElementById("tray");
  document.getElementById("trayN").textContent=ids.length;
  const list=document.getElementById("trayList"); list.innerHTML="";
  if(ids.length===0){ tray.classList.remove("show"); return; }
  if(!tray.dataset.hidden) tray.classList.add("show");
  ids.forEach(id=>{
    const c=cardsById[id];
    const row=document.createElement("div"); row.className="tray-item";
    row.innerHTML='<span class="track-chip tk-'+c.track+'">'+(c.track==="graph"?"G":"D")+'</span>'+
      '<span class="tt" title="'+esc(c.title)+'">'+esc(c.title)+'</span>'+
      '<button class="x" data-unpend="'+id+'">&times;</button>';
    list.appendChild(row);
  });
}
document.getElementById("trayHide").onclick=()=>{ const t=document.getElementById("tray"); t.classList.remove("show"); t.dataset.hidden="1"; };
document.getElementById("trayClear").onclick=()=>{ store.pending={}; save(); render(); };
document.getElementById("trayCopy").onclick=()=>{
  const ids=Object.keys(store.pending||{}).filter(id=>store.pending[id]&&cardsById[id]);
  const lines=ids.map(id=>{ const c=cardsById[id]; return "- ["+(FILES[c.srcTrack||c.track]||"board-only")+"] "+(c.origTitle||c.title)+(store.titles[id]?(" (renamed on board to: "+c.title+")"):""); });
  const cmd="Apply board completions — remove these finished items from their source files "+
    "(delete-when-done convention), then refresh the board:\n"+lines.join("\n");
  navigator.clipboard.writeText(cmd).then(()=>toast("Apply-command copied — paste it to any agent"));
};

// ---- peek ----
const peek=document.getElementById("peek");
let peekId=null;
function openPeek(id){
  const c=cardsById[id]; if(!c) return;
  peekId=id;
  const tk=document.getElementById("pkTrack");
  tk.textContent=c.track==="graph"?"Graph":"Director"; tk.className="track-chip tk-"+c.track;
  const pk=document.getElementById("pkPri");
  pk.className="pri "+c.pclass; pk.querySelector(".ptxt").textContent=c.plabel||"";
  pk.style.display=c.plabel?"inline-flex":"none";
  const ve=document.getElementById("pkVE");
  if(c.value||c.effort){ ve.style.display="inline-flex"; ve.className="ve"+(c.quickwin?" qw":"");
    ve.innerHTML=(c.quickwin?'<span class="star">&#9733;</span>':'')+'V<b>'+esc(c.value||'?')+'</b> E<b>'+esc(c.effort||'?')+'</b>'; }
  else { ve.style.display="none"; }
  const t=document.getElementById("pkTitle"); t.style.display="block"; t.textContent=c.title;
  document.getElementById("pkTitleInput").style.display="none";
  document.getElementById("pkRenamed").style.display=store.titles[id]?"block":"none";
  document.getElementById("pkSource").textContent=(FILES[c.srcTrack]||"board-only")+(c.section?("  ›  "+c.section):"")+(c.group?("  ›  "+c.group):"");
  document.getElementById("pkDetail").textContent=c.detail;
  // reclassify track
  const tb=document.getElementById("pkTrackBtns"); tb.innerHTML="";
  [["graph","Graph · task"],["director","Director · todo"]].forEach(pair=>{
    const b=document.createElement("button"); b.textContent=pair[1];
    if(c.track===pair[0]) b.className="cur";
    b.onclick=()=>setTrack(id,pair[0]);
    tb.appendChild(b);
  });
  document.getElementById("pkTrackHint").textContent = (c.track!==c.srcTrack)
    ? ("Shown under "+(c.track==="graph"?"Graph":"Director")+"; the line still lives in "+FILES[c.srcTrack])
    : "Board grouping only — does not move the line between files.";
  // move-to column
  const mv=document.getElementById("pkMove"); mv.innerHTML="";
  COLS.forEach(col=>{
    const b=document.createElement("button"); b.textContent=col.label;
    if(colOf(c)===col.id) b.className="cur";
    b.onclick=()=>{ const prev=colOf(c); commitMove(id,col.id,(store.order[col.id]||[]).filter(x=>x!==id).concat(id),prev); openPeek(id); };
    mv.appendChild(b);
  });
  peek.classList.add("open");
}
function setTrack(id,t){
  const c=cardsById[id]; if(!c) return;
  if(t===(c.srcTrack)) delete store.tracks[id]; else store.tracks[id]=t;
  save(); render(); openPeek(id);
}
function startRename(){
  if(!peekId) return;
  const inp=document.getElementById("pkTitleInput");
  document.getElementById("pkTitle").style.display="none";
  inp.style.display="block"; inp.value=cardsById[peekId].title; inp.focus(); inp.select();
}
function commitRename(){
  const inp=document.getElementById("pkTitleInput"); if(inp.style.display==="none"||!peekId) return;
  const id=peekId, c=cardsById[id], v=inp.value.trim();
  inp.style.display="none";
  if(v && v!==(c.origTitle||c.title)) store.titles[id]=v; else delete store.titles[id];
  save(); render(); openPeek(id);
}
document.getElementById("pkEdit").onclick=startRename;
document.getElementById("pkTitleInput").addEventListener("keydown",e=>{
  if(e.key==="Enter"){ e.preventDefault(); commitRename(); }
  else if(e.key==="Escape"){ e.stopPropagation(); document.getElementById("pkTitleInput").style.display="none"; document.getElementById("pkTitle").style.display="block"; }
});
document.getElementById("pkTitleInput").addEventListener("blur",commitRename);
document.getElementById("pkRenameReset").addEventListener("click",e=>{ e.preventDefault(); if(peekId){ delete store.titles[peekId]; save(); render(); openPeek(peekId); } });
document.getElementById("pkClose").onclick=()=>peek.classList.remove("open");

// theme toggle
const THEME_KEY="latentrace_board_theme";
function curTheme(){ return document.documentElement.getAttribute("data-theme")==="dark"?"dark":"light"; }
function setTheme(t){
  if(t==="dark") document.documentElement.setAttribute("data-theme","dark");
  else document.documentElement.removeAttribute("data-theme");
  try{ localStorage.setItem(THEME_KEY,t); }catch(e){}
  const sun='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4.2"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg> Light';
  const moon='<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/></svg> Dark';
  document.getElementById("themeBtn").innerHTML = (t==="light")? moon : sun;
}
document.getElementById("themeBtn").onclick=()=>setTheme(curTheme()==="light"?"dark":"light");

// ---- global click / keyboard ----
board.addEventListener("click", e=>{
  const peekBtn=e.target.closest("[data-peek]"); if(peekBtn){ openPeek(peekBtn.dataset.peek); return; }
  const col=e.target.closest("[data-collapse]"); if(col){ const id=col.dataset.collapse; store.collapsed[id]=!store.collapsed[id]; save(); render(); return; }
  const card=e.target.closest(".card"); if(card && !drag){ /* click w/o drag opens peek */ openPeek(card.dataset.id); }
});
document.querySelector("#tray").addEventListener("click",e=>{
  const u=e.target.closest("[data-unpend]"); if(u){ delete store.pending[u.dataset.unpend]; save(); render(); }
});
board.addEventListener("keydown", e=>{
  const card=e.target.closest(".card"); if(!card) return;
  const id=card.dataset.id;
  if(e.key==="Enter"||e.key==="e"||e.key==="E"){ e.preventDefault(); openPeek(id); }
  else if(/[1-5]/.test(e.key)){ e.preventDefault(); const col=COL_IDS[+e.key-1]; const prev=colOf(cardsById[id]); commitMove(id,col,(store.order[col]||[]).filter(x=>x!==id).concat(id),prev); }
  else if(e.key==="ArrowDown"||e.key==="ArrowUp"){
    e.preventDefault();
    const cards=[...board.querySelectorAll(".card")]; const i=cards.indexOf(card);
    const n=cards[i+(e.key==="ArrowDown"?1:-1)]; if(n) n.focus();
  }
});
// inline add
board.addEventListener("keydown", e=>{
  const inp=e.target.closest("[data-add]"); if(!inp) return;
  if(e.key==="Enter" && inp.value.trim()){
    const col=inp.dataset.add;
    const c={id:"u_"+Date.now().toString(36), track:"graph", section:"Added on board",
      group:"", tag:"", pclass:"none", plabel:"", title:inp.value.trim(), detail:inp.value.trim(),
      defaultCol:col, order:9999};
    store.added.push(c); store.placement[c.id]=col;
    store.order[col]=(store.order[col]||[]).concat(c.id); save(); inp.value=""; render();
  }
});

// track filter + search + reset
document.getElementById("trackFilter").addEventListener("click", e=>{
  const b=e.target.closest("button"); if(!b) return;
  filterTrack=b.dataset.track;
  [...e.currentTarget.children].forEach(x=>x.classList.toggle("on",x===b));
  render();
});
document.getElementById("search").addEventListener("input", e=>{ search=e.target.value.toLowerCase().trim(); render(); });
document.getElementById("resetBtn").addEventListener("click", ()=>{
  if(confirm("Reset all cards to their file-default columns? Your manual layout and queued removals will be cleared (added cards are kept).")){
    store.placement={}; store.order={}; store.pending={}; save(); render();
  }
});

let toastT=null;
function toast(msg){ const t=document.getElementById("toast"); t.textContent=msg; t.classList.add("show"); clearTimeout(toastT); toastT=setTimeout(()=>t.classList.remove("show"),2200); }

// ---- prune localStorage of cards no longer in the files (keeps state tidy and
//      naturally clears items once a write-back is applied + the board refreshes) ----
function pruneStore(){
  const known=new Set(DATA.cards.map(c=>c.id).concat((store.added||[]).map(c=>c.id)));
  let changed=false;
  ["placement","pending","titles","tracks"].forEach(k=>{
    Object.keys(store[k]||{}).forEach(id=>{ if(!known.has(id)){ delete store[k][id]; changed=true; } });
  });
  Object.keys(store.order||{}).forEach(col=>{
    const arr=(store.order[col]||[]).filter(id=>known.has(id));
    if(arr.length!==(store.order[col]||[]).length){ store.order[col]=arr; changed=true; }
  });
  if(changed) save();
}

// ---- one-click write-back: Done + reclass -> the source files ----
const applyScrim=document.getElementById("applyScrim");
function gatherApply(){
  const done=[], reclass=[];
  allCards().forEach(c=>{
    if(!c.raw || (c.id||"").startsWith("u_")) return;     // board-only / added cards have no source line
    if(store.placement[c.id]==="done"){ done.push(c); return; }
    const nt=store.tracks[c.id];
    if(nt && nt!==c.srcTrack) reclass.push(c);
  });
  return {done, reclass};
}
function openApplyModal(){
  if(!APPLY.folderId||!APPLY.taskId){ toast("Write-back isn't configured on this board yet"); return; }
  const {done, reclass}=gatherApply();
  if(done.length+reclass.length===0){ toast("Nothing to apply — drag items to Done or reclassify a card first"); return; }
  const wrap=document.getElementById("applyList"); wrap.innerHTML="";
  const row=(c,label)=>{ const d=document.createElement("div"); d.className="apply-row";
    d.innerHTML='<span class="track-chip tk-'+c.track+'">'+(c.track==="graph"?"G":"D")+'</span>'+
      '<span class="aa" title="'+esc(c.title)+'">'+esc(c.title)+'</span><span class="af">'+label+'</span>';
    wrap.appendChild(d); };
  done.forEach(c=>row(c,"delete from "+(FILES[c.srcTrack]||"?")));
  reclass.forEach(c=>row(c,(c.srcTrack==="graph"?"tasks.md → Director":"Director → tasks.md")));
  document.getElementById("applyDone").textContent=done.length;
  document.getElementById("applyReclass").textContent=reclass.length;
  applyScrim.classList.add("open");
}
async function runApply(){
  const {done, reclass}=gatherApply();
  const items=[];
  done.forEach(c=>items.push({id:c.id,action:"done",raw:c.raw,srcFile:c.srcFile,srcTrack:c.srcTrack,title:c.title,origTitle:c.origTitle}));
  reclass.forEach(c=>items.push({id:c.id,action:"reclass",raw:c.raw,srcFile:c.srcFile,srcTrack:c.srcTrack,dstFile:FILES[c.track],newTrack:c.track,title:c.title,origTitle:c.origTitle}));
  if(items.length===0){ applyScrim.classList.remove("open"); return; }
  const queue={applyId:Date.now(),generatedAt:DATA.generatedAt,items};
  const go=document.getElementById("applyGo"); go.disabled=true; go.textContent="Applying…";
  try{
    const res=await window.cowork.callMcpTool(APPLY.driveTool,{
      title:"board_apply_queue_"+queue.applyId+".json",
      textContent:JSON.stringify(queue,null,2),
      contentMimeType:"application/json",
      disableConversionToGoogleType:true,
      parentId:APPLY.folderId
    });
    if(res && res.isError) throw new Error("Drive write was rejected");
    await window.cowork.runScheduledTask(APPLY.taskId);
    applyScrim.classList.remove("open");
    toast("Sent "+items.length+" change(s) — files update shortly, then the board refreshes");
  }catch(e){
    toast("Apply failed: "+((e&&e.message)?e.message:e));
  }finally{
    go.disabled=false; go.textContent="Apply to files";
  }
}
document.getElementById("applyBtn").onclick=openApplyModal;
document.getElementById("applyCancel").onclick=()=>applyScrim.classList.remove("open");
document.getElementById("applyGo").onclick=runApply;

// global esc
document.addEventListener("keydown",e=>{ if(e.key==="Escape"){ peek.classList.remove("open"); scrim.classList.remove("open"); applyScrim.classList.remove("open"); }});

if(!APPLY.folderId||!APPLY.taskId){ const _ab=document.getElementById("applyBtn"); if(_ab) _ab.style.display="none"; }
setTheme(curTheme());
pruneStore();
render();
</script>
</body>
</html>
"""

def main():
    cards = build_cards()
    html = render(cards)
    out_repo = os.path.join(HERE, "latentrace_board.html")
    with open(out_repo, "w", encoding="utf-8") as fh:
        fh.write(html)
    written = [out_repo]
    outputs = os.environ.get("WT_BOARD_OUTPUTS_DIR", "")
    if outputs and os.path.isdir(outputs):
        p = os.path.join(outputs, "latentrace_board.html")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(html)
        written.append(p)
    # summary
    from collections import Counter
    by_track = Counter(c["track"] for c in cards)
    by_col = Counter(c["defaultCol"] for c in cards)
    print("cards:", len(cards), "| track:", dict(by_track), "| default cols:", dict(by_col))
    for p in written:
        print("wrote", p, os.path.getsize(p), "bytes")

if __name__ == "__main__":
    main()
