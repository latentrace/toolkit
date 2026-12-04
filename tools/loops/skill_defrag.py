#!/usr/bin/env python3
"""skill_defrag -- PROPOSE merge / kill / review candidates across the skill library.

The Hermes `SkillClaw` idea (dedup + quality-improve a skill library) and the
loop_check CRITICAL_EYE #8 "KILL A PROCESS" question, answered for skills/ instead of
loops. Read-only over skills/ + git + the session handoffs; emits a report to gitignored
work/skill_defrag/report.md. It FLAGS; it never merges, edits, or deletes a skill (the
"name match is never merge evidence" discipline, PROJECT_INSTRUCTIONS ER standard). PROPOSE-only, the autonomy boundary. No web.

Three surfaces:
  - overlap   : description token Jaccard >= threshold -> merge candidate.
  - staleness : skill untouched in git AND unreferenced in handoffs past a window -> kill.
  - bloat     : SKILL.md longer than a line threshold -> review (it points, not duplicates).

Run: py -3.13 tools/loops/skill_defrag.py
"""
import csv
import csv  # noqa: F401  (kept for parity / future log surfaces)
import subprocess
import sys
from datetime import date
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root, cwd-proof
from wt import paths  # noqa

# The SKILL.md front-matter parser lives in skill_mine (single source); reuse it.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from skill_mine import parse_skill_meta  # noqa

SKILLS_DIR = paths.ROOT / "skills"
HANDOFFS = paths.ROOT / "docs" / "session-handoffs"
OUT = paths.WORK / "skill_defrag" / "report.md"

_STOP = {"the", "and", "for", "use", "when", "with", "this", "that", "from", "into",
         "via", "per", "any", "all", "not", "you", "your", "are", "its", "but"}


# --- pure helpers (no I/O) --------------------------------------------------

def tokenize(text):
    """Lowercase word tokens of length >= 4, minus a small stopword set. Pure."""
    words = "".join(c.lower() if (c.isalnum() or c == "-") else " " for c in text).split()
    return {w for w in words if len(w) >= 4 and w not in _STOP}


def jaccard(a, b):
    """|a & b| / |a | b|; 0.0 when both empty. Pure."""
    if not a and not b:
        return 0.0
    u = a | b
    return len(a & b) / len(u) if u else 0.0


def overlap_pairs(skills_meta, threshold=0.4):
    """Pairs of skills whose description token sets are >= threshold similar, as
    [{a, b, score, shared}] sorted by score desc. Merge candidates. Pure."""
    toks = [(m.get("name", ""), tokenize(m.get("description", ""))) for m in skills_meta]
    out = []
    for (na, ta), (nb, tb) in combinations(toks, 2):
        s = jaccard(ta, tb)
        if s >= threshold:
            out.append({"a": na, "b": nb, "score": round(s, 3),
                        "shared": sorted(ta & tb)})
    out.sort(key=lambda d: -d["score"])
    return out


def staleness_label(last_touch, last_ref, today, review_days=21, kill_days=42):
    """Stateless staleness tier from the most-recent activity on EITHER axis (git
    last-touch OR handoff last-ref): `keep` while active within review_days; `review`
    once quiet past review_days; `kill` only once quiet past kill_days (2x window), so
    nothing is a kill candidate on first sight (the D2 debounce -- a newly-quiet skill is
    flagged for review, not killed, and consults no persisted prior-run state). Both axes
    silent (never touched/referenced) -> kill. Pure (dates in, label out)."""
    def age(d):
        return None if d is None else (today.toordinal() - d.toordinal())

    ages = [a for a in (age(last_touch), age(last_ref)) if a is not None]
    youngest = min(ages) if ages else None  # None == never touched/referenced on either axis
    if youngest is not None and youngest < review_days:
        return "keep"
    if youngest is not None and youngest < kill_days:
        return "review"
    return "kill"


def bloat_label(line_count, threshold=200):
    """`review` if the SKILL.md exceeds the line threshold (it likely duplicates rather
    than points), else `keep`. Pure."""
    return "review" if line_count > threshold else "keep"


# --- assumption registry (PHOENIX Stint E) ----------------
# Standing rules carry a class tag in the skill prose:
#   [compensation]              exists because models err; the DISPOSABLE scaffold,
#   [compensation:lesson-type]    optionally linked to the deltas-log lesson it fights,
#   [governance]                encodes a trust boundary; NEVER retires with model
#                                 quality,
#   [domain]                    domain/harness knowledge; neither scaffold nor gate.
# The registry lets the model-upgrade pass emit BOTH halves of the REMOVE/KEEP/ADD
# diff: compensation rules gone quiet after --upgrade-date are REMOVE candidates
# (fed by the same deltas rows loop_mine mines); governance is structurally excluded
# from pruning here -- not by convention, by code path.

import re as _re

# The tag must be BACKTICKED in the prose (`[compensation:x]`): ordinary markdown
# links whose text happens to be a class word ([domain](url)) would otherwise parse
# as tags forever after. Field mismatches
# (a lesson on governance, an ADR on compensation) are dropped at parse and
# surfaced by registry_findings -- never silently half-parsed.
RULE_TAG_RE = _re.compile(
    r"`\[(compensation|governance|domain)(?::([a-z][a-z0-9-]*))?(?:\s+(ADR-\d+))?\]`")


def parse_rule_tags(text, skill_name=""):
    """All class tags in one skill's text -> [{skill, class, lesson, adr, context,
    malformed}]. Context = the tag's line, trimmed, so a human can locate the rule.
    A field mismatch parses with malformed set (and is excluded from counts/pruning
    by the callers). Pure."""
    out = []
    for line in text.splitlines():
        for m in RULE_TAG_RE.finditer(line):
            cls, lesson, adr = m.group(1), m.group(2) or "", m.group(3) or ""
            malformed = ""
            if lesson and cls != "compensation":
                malformed = "lesson-link-on-non-compensation"
            if adr and cls != "governance":
                malformed = "adr-on-non-governance"
            out.append({"skill": skill_name, "class": cls, "lesson": lesson,
                        "adr": adr, "context": line.strip()[:100],
                        "malformed": malformed})
    return out


def registry_findings(tags, lesson_vocab=None):
    """Structural violations, fail-loud in the report: a malformed tag (field
    mismatch), and -- when the controlled lesson vocab is supplied -- a compensation
    tag whose lesson link is off-vocab (a typo'd link measures NOTHING and must never
    reach pruning). Pure."""
    viol = []
    for t in tags:
        if t.get("malformed"):
            viol.append((t["malformed"], t["skill"], t["context"]))
        elif (lesson_vocab is not None and t["class"] == "compensation"
                and t["lesson"] and t["lesson"] not in lesson_vocab):
            viol.append(("compensation-lesson-off-vocab", t["skill"], t["context"]))
    return viol


def prune_candidates(tags, delta_rows, upgrade_date, fix_binding, lesson_vocab=None):
    """The REMOVE half of the upgrade diff: compensation tags with an IN-VOCAB lesson
    link, each split before/after upgrade_date via loop_mine.fix_binding (ONE
    splitter, never a divergent copy). Verdicts:
      REMOVE-candidate  observed before the upgrade (before > 0), quiet since
                        (after == 0) -- the only evidence-backed prune signal.
      keep              still recurring after the upgrade.
      too-early         observed before, quiet since -- but the log holds ZERO rows
                        (any lesson) dated after upgrade_date, so the quiet is the
                        empty window, not the model (a day-0 run would otherwise
                        mark every observed lesson REMOVE). The
                        window opens on the first post-upgrade row of ANY lesson.
      no-evidence       x0/x0: never observed at all. NOT a prune signal -- absence
                        of measurement is not absence of the failure (D+E review:
                        a typo'd or never-logged lesson must not top the prune list).
    Off-vocab and malformed links are excluded here entirely (registry_findings owns
    surfacing them). Governance and domain tags are NEVER emitted by this function --
    pruning them is out of its vocabulary, which is the point. Pure given its inputs."""
    # The no-evidence epistemics, applied to the WINDOW: with no post-upgrade rows
    # at all, "after == 0" is true by construction and proves nothing.
    window_open = any((r.get("date") or "") > upgrade_date for r in delta_rows)
    out = []
    for t in tags:
        if t["class"] != "compensation" or not t["lesson"] or t.get("malformed"):
            continue
        if lesson_vocab is not None and t["lesson"] not in lesson_vocab:
            continue
        before, after = fix_binding(delta_rows, t["lesson"], upgrade_date)
        if before == 0 and after == 0:
            verdict = "no-evidence"
        elif after == 0:
            verdict = "REMOVE-candidate" if window_open else "too-early"
        else:
            verdict = "keep"
        out.append({"skill": t["skill"], "lesson": t["lesson"],
                    "before": before, "after": after, "verdict": verdict})
    out.sort(key=lambda d: (RANK[d["verdict"]], -d["after"]))
    return out


RANK = {"REMOVE-candidate": 0, "tested-and-kept": 1, "keep": 2, "too-early": 3, "no-evidence": 4}


def tested_and_kept(candidates, impact_rows):
    """A REMOVE-candidate whose cut was run through the evals and rejected (an inputs/skill_impact.csv row for
    the skill with decision rejected that names the lesson in its pattern or note) reads tested-and-kept, with
    the row's date and sha12, so recurrence alone does not re-propose it. An earlier job
    (2026-11-03): stop-not-required went quiet after the Opus cutover, and with the span cut the model asked
    for permission 3/3 on the rule's own case. The ledger row is the record; this reads it. Pure."""
    rejected = [r for r in impact_rows if (r.get("decision") or "").strip() == "rejected"]
    for c in candidates:
        if c["verdict"] != "REMOVE-candidate":
            continue
        hits = [r for r in rejected if (r.get("skill") or "") == c["skill"]
                and c["lesson"] in ((r.get("pattern") or "") + " " + (r.get("note") or ""))]
        if hits:
            r = sorted(hits, key=lambda r: r.get("date") or "")[-1]
            c["verdict"] = "tested-and-kept"
            c["kept"] = (r.get("date") or "", r.get("skill_sha") or "")
    return candidates


def read_impact_rows(path):
    """inputs/skill_impact.csv as dicts; an absent ledger reads as no rows. I/O."""
    p = Path(path)
    if not p.is_file():
        return []
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


ADD_CHECKLIST = """\
## ADD checklist (the third of REMOVE/KEEP/ADD -- human-answered at every model upgrade)
For EACH capability the new model generation adds (longer context, new tool access,
computer use, new connectors, faster tiers), answer before first use:
- what NEW action risk does it create, and which guard covers it?
- if none does: the guard lands BEFORE the capability is used, with its fire-proof
  (a gate never seen refusing proves nothing -- tests/test_gate_canaries.py pattern).
No capability enters a fan-out or a gated surface unguarded; 'the model handles it'
is the assumption this registry exists to retire."""


# recurrence alone says a compensation rule went quiet, never that the new model does not need it.
# WikiSkill measured the cost of keeping such rules (a weaker model's workarounds cut a stronger
# model's score from 50.5 to 18.1) and of cutting the wrong one is the same failure reversed.
EVALS_BEFORE_PRUNE = (
    "  - before a REMOVE-candidate in a skill with evals is adjudicated, run its evals on the new "
    "model twice from `tools/skill_evals.py --stage`: the skill as it stands (`--baseline`), then "
    "the skill with the candidate cut (`--replies`). The gate's verdict and both scores go in the "
    "ledger with `--record`; a cut that drops a scenario keeps the rule.")


# --- I/O --------------------------------------------------------------------

def _parse_iso(s):
    try:
        return date.fromisoformat((s or "").strip()[:10])
    except ValueError:
        return None


def git_last_touch(rel_path):
    """Last commit date (date) touching a path, or None. I/O (subprocess)."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cs", "--", rel_path],
                             cwd=str(paths.ROOT), capture_output=True, text=True, timeout=15)
        return _parse_iso(out.stdout)
    except Exception:
        return None


def handoff_last_ref(name, handoffs_dir):
    """Most recent handoff date (from the filename) that mentions the skill name, or
    None. I/O (file scan). Filenames are Session_Handoff_YYYY-MM-DD.md."""
    best = None
    if not handoffs_dir.is_dir():
        return None
    for f in handoffs_dir.glob("Session_Handoff_*.md"):
        try:
            if name in f.read_text(encoding="utf-8"):
                d = _parse_iso(f.stem.replace("Session_Handoff_", ""))
                if d and (best is None or d > best):
                    best = d
        except Exception:
            continue
    return best


def summarize(today=None):
    """The read-only data half of the defrag pass -> (overlaps, rows). Scans skills/ + git
    + the handoffs and writes NOTHING (so loop_check can DISPLAY it without a work/ write).
    I/O. Each row carries name/stale/bloat/lines/last_touch/last_ref."""
    today = today or date.today()
    skills = sorted(d for d in SKILLS_DIR.iterdir() if (d / "SKILL.md").is_file()) \
        if SKILLS_DIR.is_dir() else []
    metas = [parse_skill_meta((d / "SKILL.md").read_text(encoding="utf-8")) for d in skills]
    overlaps = overlap_pairs(metas)
    rows = []
    for d, m in zip(skills, metas):
        rel = str((d / "SKILL.md").relative_to(paths.ROOT))
        lt = git_last_touch(rel)
        lr = handoff_last_ref(d.name, HANDOFFS)
        lines = (d / "SKILL.md").read_text(encoding="utf-8").count("\n") + 1
        rows.append({"name": d.name, "stale": staleness_label(lt, lr, today),
                     "bloat": bloat_label(lines), "lines": lines,
                     "last_touch": lt, "last_ref": lr})
    return overlaps, rows


def registry_report(upgrade_date=None):
    """The assumption-registry section body (list of markdown lines). I/O: scans
    skills/ for tags and the deltas logs for recurrence; PROPOSE-only like everything
    else here."""
    import cycle_report  # LESSON_TYPE_VOCAB: the ONE controlled lesson vocabulary
    import loop_mine  # sibling module; its fix_binding is the ONE date splitter
    import shard_logs
    vocab = cycle_report.LESSON_TYPE_VOCAB
    tags = []
    if SKILLS_DIR.is_dir():
        for d in sorted(SKILLS_DIR.iterdir()):
            f = d / "SKILL.md"
            if f.is_file():
                tags.extend(parse_rule_tags(f.read_text(encoding="utf-8"), d.name))
    body = ["", "## Assumption registry (compensation vs governance vs domain)"]
    if not tags:
        body.append("- (no class tags found yet -- the tagging sweep has not reached "
                    "any skill; see the Stint E card)")
        return body
    counts = {}
    for t in tags:
        if not t.get("malformed"):
            counts[t["class"]] = counts.get(t["class"], 0) + 1
    body.append("- tags: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
                + f" across {len({t['skill'] for t in tags})} skill(s)")
    for kind, skill, ctx in registry_findings(tags, lesson_vocab=vocab):
        body.append(f"- **FINDING {kind}** in {skill}: {ctx}")
    if upgrade_date:
        rows = shard_logs.read_deltas_rows(paths.ROOT)
        body.append(f"- upgrade diff split at {upgrade_date} "
                    f"(compensation rules only; governance is structurally unprunable here; "
                    f"no-evidence is a MEASUREMENT hole, never a prune signal):")
        if not any((r.get("date") or "") > upgrade_date for r in rows):
            body.append("  - POST-UPGRADE WINDOW EMPTY: no deltas row postdates the "
                        "upgrade yet -- verdicts read too-early, never REMOVE. "
                        "Re-run once post-upgrade jobs have logged.")
        cands = tested_and_kept(prune_candidates(tags, rows, upgrade_date, loop_mine.fix_binding,
                                                 lesson_vocab=vocab),
                                read_impact_rows(paths.ROOT / "inputs" / "skill_impact.csv"))
        cands.sort(key=lambda d: (RANK[d["verdict"]], -d["after"]))
        for c in cands:
            if c["verdict"] == "tested-and-kept":
                body.append(f"  - {c['skill']} [{c['lesson']}] x{c['before']} before / x{c['after']} after -> "
                            f"**tested and kept** (its cut was run through the evals and rejected "
                            f"{c['kept'][0]}, {c['kept'][1]}; recurrence alone does not reopen it)")
            else:
                body.append(f"  - {c['skill']} [{c['lesson']}] x{c['before']} before / "
                            f"x{c['after']} after -> **{c['verdict']}**")
        body.append(EVALS_BEFORE_PRUNE)
        body += ["", ADD_CHECKLIST]
    else:
        body.append("- (pass --upgrade-date YYYY-MM-DD at a model upgrade to emit the "
                    "REMOVE/KEEP split + the ADD checklist)")
    return body


def main(today=None, upgrade_date=None):
    today = today or date.today()
    overlaps, rows = summarize(today)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = ["# skill_defrag report (PROPOSE-only; human decides)", "",
            f"{len(rows)} skills, as of {today.isoformat()}. FLAGS only -- nothing merged, "
            "edited, or removed. Name/description similarity is NOT merge evidence (the ER evidence standard); "
            "a human merges/kills.", "",
            "## Overlap (merge candidates)"]
    body += ([f"- **{p['a']}** ~ **{p['b']}** (Jaccard {p['score']}; shared: "
              f"{', '.join(p['shared'][:8])})" for p in overlaps]
             or ["- (no description-overlap pairs >= 0.4)"])
    body += ["", "## Staleness + bloat (per skill)"]
    for r in rows:
        flags = [f for f in (r["stale"] if r["stale"] != "keep" else None,
                             r["bloat"] if r["bloat"] != "keep" else None) if f]
        verdict = "/".join(flags) if flags else "keep"
        lt = r["last_touch"].isoformat() if r["last_touch"] else "never"
        lr = r["last_ref"].isoformat() if r["last_ref"] else "never"
        body.append(f"- **{r['name']}** -> {verdict}  (git {lt}, handoff {lr}, {r['lines']} lines)")
    body += registry_report(upgrade_date)
    OUT.write_text("\n".join(body) + "\n", encoding="utf-8")
    print("\n".join(body))
    print(f"\n-> {OUT}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="skill defrag + assumption registry (PROPOSE-only)")
    ap.add_argument("--upgrade-date", default=None,
                    help="ISO date of a model upgrade: emit the REMOVE/KEEP split + ADD checklist")
    a = ap.parse_args()
    main(upgrade_date=a.upgrade_date)
