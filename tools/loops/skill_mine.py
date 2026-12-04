#!/usr/bin/env python3
"""skill_mine -- PROPOSE a DRAFT skill from a recurring capability that no skill covers.

The Hermes `hermes-skill-factory` idea ("watch workflows -> mint reusable skills"),
scoped to Latent Trace governance. Where loop_mine proposes FIXES to existing
skills/contracts, skill_mine proposes a NEW skill: a `capability` (the
job-description tag on cycle_log rows) that recurs >=N times and is not named/described
by any installed skill is a mint candidate. It STAGES a DRAFT SKILL.md + a ranked
proposals.md to gitignored work/skill_mine/; it NEVER writes skills/ (first-install +
the real body stay the human's job). Read-only over the log + skills/. No web.

Apply path is unchanged: a human writes the real skills/<name>/SKILL.md, commits it by
explicit pathspec, and tools/sync_skills.py installs it once it is merged to origin/main
(the store takes only skill text on main).

Run: py -3.13 tools/loops/skill_mine.py
"""
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, ".")
from wt import paths  # noqa

CYCLE = paths.ROOT / "inputs" / "cycle_log.csv"
_DEFAULT_CYCLE = CYCLE   # a test that points CYCLE at a fixture reads that file alone
SKILLS_DIR = paths.ROOT / "skills"
OUT = paths.WORK / "skill_mine" / "proposals.md"


# --- pure helpers (no I/O) --------------------------------------------------

def parse_skill_meta(text):
    """Parse a SKILL.md YAML front-matter block into {name, description}. Tolerant,
    no yaml dependency: reads simple `key: value` lines between the first two `---`
    fences (our skills are single-line name/description). Missing keys -> "". Pure."""
    meta = {"name": "", "description": ""}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return meta
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        if ":" in ln:
            k, _, v = ln.partition(":")
            k = k.strip().lower()
            if k in meta:
                meta[k] = v.strip().strip('"').strip("'")
    return meta


def covered(capability, skills_meta):
    """True if the capability token appears in any skill's name or description
    (case-insensitive substring). The cheap, deterministic 'is this already a skill?'
    test. Pure."""
    cap = (capability or "").strip().lower()
    if not cap:
        return False
    for m in skills_meta:
        hay = (m.get("name", "") + " " + m.get("description", "")).lower()
        if cap in hay:
            return True
    return False


def mint_candidates(cycle_rows, skills_meta, n=3):
    """Capabilities that recur on >=n cycle-log rows and have NO covering skill, as
    a list of {capability, count, reason}, most-frequent first then alphabetical.
    Untagged (blank capability) rows are never candidates. Pure."""
    counts = Counter((r.get("capability") or "").strip()
                     for r in cycle_rows if (r.get("capability") or "").strip())
    out = []
    for cap, c in counts.items():
        if c >= n and not covered(cap, skills_meta):
            out.append({"capability": cap, "count": c,
                        "reason": f"x{c} cycle-log runs, no skill names/describes it"})
    out.sort(key=lambda d: (-d["count"], d["capability"]))
    return out


def skill_stub(cand):
    """A DRAFT SKILL.md body for a mint candidate -- valid front-matter, clearly marked
    DRAFT so it is never mistaken for a finished skill, with a TODO body the human fills
    in. Pure (string in, string out)."""
    cap = cand["capability"]
    name = f"latentrace-{cap}"
    return (
        "---\n"
        f"name: {name}\n"
        f'description: "DRAFT (skill_mine proposal, unreviewed). Use when working the '
        f'{cap} capability. TODO: name the real triggers before installing."\n'
        "---\n\n"
        f"# {name} (DRAFT -- skill_mine proposal)\n\n"
        f"> PROPOSE-only. Auto-suggested because `{cap}` is {cand['reason']}.\n"
        "> A human writes the real body, commits skills/<name>/SKILL.md by pathspec,\n"
        "> and tools/sync_skills.py installs it once it is merged to origin/main.\n"
        "> Nothing here is applied.\n\n"
        "## When to use\n\nTODO.\n\n## Procedure\n\nTODO.\n\n## Stop-lines\n\nTODO.\n"
    )


# --- I/O --------------------------------------------------------------------

def load_cycle(p):
    if p == _DEFAULT_CYCLE:      # the merged view: the legacy log and the job shards
        return _merged_cycle_rows(paths.ROOT)
    return list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if p.exists() else []


def _merged_cycle_rows(root):
    """The legacy log plus every inputs/cycle_log/<job>.csv shard."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("shard_logs", Path(__file__).resolve().parent / "shard_logs.py")
    sl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sl)
    return sl.read_cycle_rows(root)


def load_skills_meta(skills_dir):
    """[{name, description}] for every skills/<name>/SKILL.md. I/O."""
    out = []
    if not skills_dir.is_dir():
        return out
    for d in sorted(skills_dir.iterdir()):
        sm = d / "SKILL.md"
        if sm.is_file():
            out.append(parse_skill_meta(sm.read_text(encoding="utf-8")))
    return out


def main():
    rows = load_cycle(CYCLE)
    skills_meta = load_skills_meta(SKILLS_DIR)
    cands = mint_candidates(rows, skills_meta)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = ["# skill_mine proposals (PROPOSE-only; human-gated)", "",
            f"From {len(rows)} cycle-log rows + {len(skills_meta)} installed skills. "
            "A DRAFT SKILL.md is staged per candidate; review, write the real body, then "
            "commit skills/<name>/SKILL.md by pathspec; tools/sync_skills.py installs it once it is "
            "merged to origin/main.", ""]
    if not cands:
        body.append("- (no candidates; no uncovered capability recurs >=3x. Note: the metric "
                    "is inert until cycle_log rows carry a `capability` tag.)")
    for c in cands:
        name = f"latentrace-{c['capability']}"
        stub_path = OUT.parent / name / "SKILL.md"
        stub_path.parent.mkdir(parents=True, exist_ok=True)
        stub_path.write_text(skill_stub(c), encoding="utf-8")
        body.append(f"- **{name}** ({c['reason']}) -> DRAFT staged at "
                    f"{stub_path.relative_to(paths.ROOT)}")
    OUT.write_text("\n".join(body) + "\n", encoding="utf-8")
    print("\n".join(body))
    print(f"\n-> {OUT}")


if __name__ == "__main__":
    main()
