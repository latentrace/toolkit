"""Sync repo skill drafts -> the installed Claude Code skill store (terminal lane).

The repo `skills/<name>/SKILL.md` is the draft of record. The agent
loads skills from the INSTALLED store under
`%APPDATA%/Claude/local-agent-mode-sessions/.../skills-plugin/<uuid>/.../skills/<name>/SKILL.md`
(UUID-namespaced, resolved dynamically here, never hardcoded). Both lanes share
that one local store, so keeping it current with the repo means a terminal
session AND Cowork load the latest skill WITHOUT a manual Settings > Capabilities
re-install (the one store backs both lanes).

Idempotent: compares each repo skill's SKILL.md to its installed copy by sha256
and copies + re-verifies ONLY on drift. Updates EXISTING installs only; a repo
skill with no installed copy is REPORTED, never created (first-install +
registration is the app's job, Settings > Capabilities). No-ops cleanly where the
store is absent (the Cowork sandbox, or a non-Windows host), so orient.py can call
it in both lanes. ASCII-only stdout (Windows cp1252 lane).

Main-only: a skill is copied only when its
working-tree SKILL.md is byte-identical to the blob on origin/main (the repo is `* -text`,
so bytes compare exactly). A differing or main-absent file is HELD, never installed, so an
unreviewed edit does not reach the shared store through the PostToolUse hook or orient.
WT_SKILL_SYNC_WORKTREE=1, set in the maintainer's terminal before launch, restores the working-tree
sync and prints OVERRIDE for every copy. No reachable origin/main installs nothing.
`provenance_lines` is orient's check: each installed skill whose text differs from main.

Run: py -3.13 tools/sync_skills.py        (also called by orient.py, guarded)
Exit: 0 = clean (synced/in-sync/held/not-installed), 1 = a copy or verify FAILED.
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_SKILLS = Path(__file__).resolve().parent.parent / "skills"
MAIN_REF = "origin/main"
OVERRIDE_ENV = "WT_SKILL_SYNC_WORKTREE"


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _store_base():
    """The installed-skill store root, or None if absent (sandbox/non-Windows).

    Scoped to `.../local-agent-mode-sessions/skills-plugin` on purpose: the
    Latent Trace skills install there, and the parent tree also holds nested
    agent-scratch dirs (`local_ditto.../.claude/projects/...-outputs`) that recurse
    deep and trip MAX_PATH / vanished-dir errors mid-walk."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    base = Path(appdata) / "Claude" / "local-agent-mode-sessions" / "skills-plugin"
    return base if base.is_dir() else None


def _installed_index(base):
    """name -> [installed SKILL.md paths] for every `.../skills/<name>/SKILL.md`.

    os.walk with onerror-ignore so one unreadable / over-long path never aborts the
    sweep."""
    idx = {}
    for dirpath, _dirs, files in os.walk(str(base), onerror=lambda e: None):
        if "SKILL.md" in files:
            p = Path(dirpath) / "SKILL.md"
            # shape: .../skills/<name>/SKILL.md
            if p.parent.parent.name == "skills":
                idx.setdefault(p.parent.name, []).append(p)
    return idx


def _main_blobs(root, names):
    """name -> the bytes of `skills/<name>/SKILL.md` on origin/main, or None where main has no
    such file; None for the whole map when origin/main does not resolve here (no fetch yet, no
    git). One `git cat-file --batch` call reads every blob."""
    git = ["git", "-C", str(root)]
    try:
        ref = subprocess.run(git + ["rev-parse", "--verify", "--quiet", MAIN_REF + "^{commit}"],
                             capture_output=True)
        if ref.returncode != 0:
            return None
        names = list(names)
        specs = "".join("%s:skills/%s/SKILL.md\n" % (MAIN_REF, n) for n in names)
        cat = subprocess.run(git + ["cat-file", "--batch"], input=specs.encode("utf-8"),
                             capture_output=True)
    except OSError:
        return None
    if cat.returncode != 0:
        return None
    out, pos, blobs = cat.stdout, 0, {}
    for n in names:
        nl = out.index(b"\n", pos)
        head = out[pos:nl].split()
        pos = nl + 1
        if len(head) == 3 and head[1] == b"blob":       # "<sha> blob <size>", then the bytes
            size = int(head[2])
            blobs[n] = out[pos:pos + size]
            pos += size + 1
        else:                                           # "<spec> missing"
            blobs[n] = None
    return blobs


def provenance_lines():
    """Orient's provenance check: one line per installed skill
    whose text differs from origin/main, or that the repo holds but main does not; nothing when
    every one matches; one line when the check cannot run (no store, as in the cloud container,
    or no origin/main). Installed skills the repo does not own (main and the working tree both
    lack them) are not Latent Trace's and are skipped."""
    base = _store_base()
    if base is None:
        return ["skill provenance: check did not run (no installed skill store here)"]
    idx = _installed_index(base)
    blobs = _main_blobs(REPO_SKILLS.parent, sorted(idx))
    if blobs is None:
        return ["skill provenance: check did not run (%s not reachable)" % MAIN_REF]
    lines = []
    for name in sorted(idx):
        blob = blobs.get(name)
        if blob is None:
            if (REPO_SKILLS / name / "SKILL.md").is_file():
                lines.append("skill provenance: %s is installed but absent on %s" % (name, MAIN_REF))
            continue
        want = hashlib.sha256(blob).hexdigest()
        off = [p for p in idx[name] if _sha(p) != want]
        if off:
            lines.append("skill provenance: %s installed text differs from %s (sha256 %s; main %s)"
                         % (name, MAIN_REF, _sha(off[0])[:12], want[:12]))
    return lines


MISSES_H2 = "## What this misses"


def missing_misses_section(skill_dirs):
    """Names of skills whose SKILL.md lacks a `## What this misses` section as its LAST H2
    with at least one non-blank line under it (recon 2.1,
    the workshop's skill-building prompt demands "what it would miss" at birth). Pure."""
    out = []
    for d in skill_dirs:
        p = Path(d) / "SKILL.md"
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        h2s = [i for i, ln in enumerate(text.split("\n")) if ln.startswith("## ")]
        lines = text.split("\n")
        ok = False
        if h2s and lines[h2s[-1]].strip() == MISSES_H2:
            ok = any(ln.strip() for ln in lines[h2s[-1] + 1:])
        if not ok:
            out.append(Path(d).name)
    return sorted(out)


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    if not REPO_SKILLS.is_dir():
        print("sync_skills: no repo skills/ dir; nothing to do.")
        return 0

    # The presence lint runs in every lane, before the store lookup (the sandbox has no store).
    lacking = missing_misses_section(sorted(d for d in REPO_SKILLS.iterdir() if d.is_dir()))
    if lacking:
        print("sync_skills: WARN no '%s' section (last H2, with lines) in: %s"
              % (MISSES_H2, ", ".join(lacking)))

    base = _store_base()
    if base is None:
        # Cowork sandbox / non-Windows / store absent: nothing to sync, not an error.
        return 0

    idx = _installed_index(base)
    repo_skills = sorted(d for d in REPO_SKILLS.iterdir() if (d / "SKILL.md").is_file())

    override = os.environ.get(OVERRIDE_ENV) == "1"
    blobs = None
    if not override:
        blobs = _main_blobs(REPO_SKILLS.parent, [d.name for d in repo_skills])
        if blobs is None:
            print("sync_skills: %s not reachable; installed nothing (the store takes only skill "
                  "text on %s)" % (MAIN_REF, MAIN_REF))
            return 0

    synced, insync, not_installed, failed, held = [], [], [], [], []
    for d in repo_skills:
        name = d.name
        src = d / "SKILL.md"
        copies = idx.get(name, [])
        if not copies:
            not_installed.append(name)
            continue
        if not override and src.read_bytes() != blobs.get(name):
            held.append(name)
            continue
        src_sha = _sha(src)
        clean_here = True
        for dst in copies:
            if _sha(dst) == src_sha:
                continue
            try:
                shutil.copyfile(str(src), str(dst))
                if _sha(dst) != src_sha:
                    failed.append(name + " (verify mismatch)")
                    clean_here = False
                else:
                    synced.append(name)
            except Exception as e:
                failed.append("%s (%s)" % (name, type(e).__name__))
                clean_here = False
        if clean_here and name not in synced:
            insync.append(name)

    for name in held:
        print("sync_skills: HELD %s (working tree differs from %s; not installed)" % (name, MAIN_REF))
    if override:
        for name in synced:
            print("sync_skills: OVERRIDE %s (working tree installed; %s=1)" % (name, OVERRIDE_ENV))
    elif synced:
        print("sync_skills: SYNCED repo->installed: " + ", ".join(sorted(set(synced))))
    if not_installed:
        print("sync_skills: NOT INSTALLED (Settings > Capabilities once): "
              + ", ".join(sorted(set(not_installed))))
    if failed:
        print("sync_skills: FAILED: " + ", ".join(failed))
    if not (synced or not_installed or failed or held):
        print("sync_skills: all %d repo skills in sync with the installed store." % len(repo_skills))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
