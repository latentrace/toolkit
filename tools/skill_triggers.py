"""Trigger eval for five Latent Trace skills.

Measures skill DESCRIPTIONS, not bodies: which prompts load which skill in a fresh session. The prompts live in
tests/fixtures/skill_triggers/prompts.json, written and committed before any run so the rates are not tuned after
the fact: five prompts that should load each skill, three near misses that should not, and a known-answer probe.

  stage  validate the prompts and write the run plan to work/skill_triggers/plan.jsonl (the probe first).
  run    each planned prompt once, in a fresh headless Claude Code session (`claude -p`, stream-json), with the
         installed skill store loaded by --plugin-dir (a headless session does not load it on its own), every
         write, shell and web tool denied, no MCP server and no saved session; one log per run under
         work/skill_triggers/logs/. The probe runs first and a probe that misses stops the run. --dry-run prints.
  score  per skill, the hit rate on its should prompts, the false-trigger rate on its near misses, and for each
         miss the skill that loaded instead. A missed probe voids every rate; a run that never reached the model
         (an auth failure, no result) is an error, never a miss.

Run: py -3.13 tools/skill_triggers.py stage | run [--dry-run] | score
Headless runs cost tokens (41 sessions) and need the keyboard's CLI logged in (`claude auth login`).
ASCII-only stdout.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wt import paths  # noqa

PROMPTS = paths.ROOT / "tests" / "fixtures" / "skill_triggers" / "prompts.json"
OUT = paths.WORK / "skill_triggers"
DENIED = ["Bash", "PowerShell", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch", "Agent", "Task"]
SHOULD, NEAR = 5, 3


def load_prompts(path=PROMPTS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def problems(prompts):
    """What keeps a prompts file from being run: a skill without five should prompts and three near misses, a
    repeated prompt, or a probe without its skill. Empty when it is ready."""
    out = []
    probe = prompts.get("probe") or {}
    if not probe.get("skill") or not probe.get("prompt"):
        out.append("the probe needs a skill and a prompt")
    seen = set()
    for skill, sets in sorted((prompts.get("skills") or {}).items()):
        for kind, want in (("should", SHOULD), ("near", NEAR)):
            got = sets.get(kind) or []
            if len(got) != want:
                out.append("%s has %d %s prompt(s), not %d" % (skill, len(got), kind, want))
            for text in got:
                if text in seen:
                    out.append("%s repeated prompt: %s" % (skill, text[:60]))
                seen.add(text)
    return out


def plan(prompts):
    """The runs in order: the known-answer probe, then each skill's should prompts and near misses."""
    probe = prompts["probe"]
    rows = [{"id": "probe", "kind": "probe", "skill": probe["skill"], "prompt": probe["prompt"]}]
    for skill, sets in prompts["skills"].items():
        for kind in ("should", "near"):
            for i, text in enumerate(sets.get(kind) or [], 1):
                rows.append({"id": "%s.%s.%d" % (skill, kind, i), "kind": kind, "skill": skill, "prompt": text})
    return rows


def safe(run_id):
    return re.sub(r"[^A-Za-z0-9._-]", "_", run_id)


def store_plugin_dir():
    """The installed store's plugin directory (the one holding .claude-plugin/plugin.json and the newest
    manifest.json), found through sync_skills' store root; None where there is no store."""
    sys.path.insert(0, str(paths.ROOT / "tools"))
    import sync_skills
    base = sync_skills._store_base()
    if base is None:
        return None
    dirs = [m.parent for m in base.glob("*/*/manifest.json") if (m.parent / ".claude-plugin" / "plugin.json").is_file()]
    return str(max(dirs, key=lambda d: (d / "manifest.json").stat().st_mtime)) if dirs else None


def command(run, store_dir, claude="claude", max_turns=3):
    return [claude, "-p", run["prompt"], "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--strict-mcp-config", "--max-turns", str(max_turns),
            "--plugin-dir", store_dir, "--disallowedTools", *DENIED]


def _events(lines):
    for ln in lines:
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                yield json.loads(ln)
            except ValueError:
                continue


def skills_loaded(lines):
    """The skills a run's log shows loaded, in order, without the plugin prefix."""
    out = []
    for ev in _events(lines):
        if ev.get("type") != "assistant":
            continue
        for c in (ev.get("message") or {}).get("content") or []:
            if c.get("type") == "tool_use" and c.get("name") == "Skill":
                name = str((c.get("input") or {}).get("skill") or "")
                out.append(name.rsplit(":", 1)[-1])
    return out


def run_error(lines):
    """Why a run cannot be scored, or None: an empty log (the session never started), no result event, a
    failed login, or an error result. A run that used up its turns (`error_max_turns`) is scored: what it
    loaded before the limit is the observation."""
    events = list(_events(lines))
    if not events:
        return "empty log (the session did not start)"
    results = [ev for ev in events if ev.get("type") == "result"]
    if not results:
        return "no result event"
    r = results[-1]
    text = str(r.get("result") or "")
    if text.startswith("Failed to authenticate"):
        return text[:120]
    if r.get("is_error") and r.get("subtype") != "error_max_turns":
        return text[:120] or str(r.get("subtype") or "error result")
    return None


def model_of(lines):
    for ev in _events(lines):
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            return ev.get("model")
    return None


def score(plan_rows, logs):
    logs = Path(logs)
    res = {"probe": None, "void": True, "model": None, "errors": [], "unrun": [],
           "skills": {r["skill"]: {"hits": 0, "should": 0, "false_triggers": 0, "near": 0, "misses": [],
                                   "triggered": []}
                      for r in plan_rows if r["kind"] != "probe"}}
    for r in plan_rows:
        p = logs / ("%s.jsonl" % safe(r["id"]))
        if not p.is_file():
            res["unrun"].append(r["id"])
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        if run_error(lines):
            res["errors"].append(r["id"])
            continue
        res["model"] = res["model"] or model_of(lines)
        loaded = skills_loaded(lines)
        if r["kind"] == "probe":
            res["probe"] = "hit" if r["skill"] in loaded else "miss"
            continue
        d = res["skills"][r["skill"]]
        if r["kind"] == "should":
            d["should"] += 1
            if r["skill"] in loaded:
                d["hits"] += 1
            else:
                d["misses"].append((r["id"], loaded))
        else:
            d["near"] += 1
            if r["skill"] in loaded:
                d["false_triggers"] += 1
                d["triggered"].append((r["id"], loaded))
    res["void"] = res["probe"] != "hit"
    return res


def _rate(n, d):
    return "%d/%d (%d%%)" % (n, d, round(100.0 * n / d)) if d else "%d/0" % n


def report(s):
    out = []
    if s["void"]:
        out.append("VOID: the known-answer probe %s; no rate below is evidence" % (s["probe"] or "did not run"))
    else:
        out.append("probe: hit (the known-answer prompt loaded its skill); model %s" % s["model"])
    for skill, d in s["skills"].items():
        out.append("%s: hit %s, false-trigger %s" % (skill, _rate(d["hits"], d["should"]),
                                                     _rate(d["false_triggers"], d["near"])))
        for rid, loaded in d["misses"]:
            out.append("  miss %s: loaded %s" % (rid, ", ".join(loaded) or "none"))
        for rid, loaded in d["triggered"]:
            out.append("  false trigger %s: loaded %s" % (rid, ", ".join(loaded)))
    if s["errors"]:
        out.append("errors (never reached the model, not scored): %s" % ", ".join(s["errors"]))
    if s["unrun"]:
        out.append("not run: %d" % len(s["unrun"]))
    return out


def main(argv=None):
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=["stage", "run", "score"])
    ap.add_argument("--prompts", default=str(PROMPTS))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--claude", default="claude")
    ap.add_argument("--max-turns", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args(argv)
    out = Path(a.out)
    prompts = load_prompts(a.prompts)
    bad = problems(prompts)
    if bad:
        print("skill_triggers: prompts not ready: " + "; ".join(bad))
        return 1
    rows = plan(prompts)
    if a.step == "stage":
        out.mkdir(parents=True, exist_ok=True)
        (out / "plan.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        print("skill_triggers: staged %d runs (the probe first) to %s" % (len(rows), out / "plan.jsonl"))
        return 0
    logs = out / "logs"
    if a.step == "score":
        for line in report(score(rows, logs)):
            print(line)
        return 0
    store = store_plugin_dir()
    if store is None:
        print("skill_triggers: no installed skill store here; nothing run")
        return 1
    logs.mkdir(parents=True, exist_ok=True)
    for r in rows:
        dest = logs / ("%s.jsonl" % safe(r["id"]))
        cmd = command(r, store, a.claude, a.max_turns)
        if a.dry_run:
            print(" ".join(cmd[:2]) + " <prompt %s> " % r["id"] + " ".join(cmd[3:]))
            continue
        # already run: a rerun resumes, never repeats; a cached probe is still checked below
        cached = dest.is_file() and not run_error(dest.read_text(encoding="utf-8", errors="replace").splitlines())
        if not cached:
            with open(dest, "w", encoding="utf-8") as fh:
                subprocess.run(cmd, cwd=str(paths.ROOT), stdout=fh, stderr=subprocess.STDOUT, timeout=a.timeout,
                               env=dict(os.environ))
        lines = dest.read_text(encoding="utf-8", errors="replace").splitlines() if dest.is_file() else []
        err = run_error(lines)
        if not cached:
            print("skill_triggers: %s %s" % (r["id"], "ERROR " + err if err else ",".join(skills_loaded(lines)) or "none"))
        if r["kind"] == "probe" and (err or r["skill"] not in skills_loaded(lines)):
            print("skill_triggers: the probe did not load its skill; stopping before the paid runs")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
