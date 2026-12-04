#!/usr/bin/env python3
"""job_state -- the per-job state JSON for long looped/resumable jobs.

Adopted from the SKILL.state runtime pattern (Badhe et al., arXiv:2608.26263,
assessed an earlier job: a long-running job's working memory lives in
one small fixed-schema JSON checkpoint, not in conversation history. Each round
reads the current state plus the latest observation, does its work, and writes back
a structured PATCH; the transcript that produced the patch is disposable. What the
paper discards outright, this house does not: adjudication rationale and provenance
NEVER live only here -- receipts, kickoffs, and handoffs stay the durable record
(evidence standard). State is scratch, not a results surface: it rides
`work/job_state/<job>.json` (gitignored); results still reach the repo only through
staged diffs and the close-out.

Design, each line a tested property (tests/test_job_state.py):
  - schema once per job: init declares the top-level keys; a patch key outside the
    schema fails CLOSED (typo/key-sprawl guard -- the paper's error mode 2);
  - patch-merge, never replace: unmentioned keys survive every patch (the paper's
    dominant open-weight failure, 68% premature overwrite/deletion, made
    impossible by construction); explicit null deletes; nested dicts merge
    recursively (SKILL.state's merge-with-null-deletion semantics);
  - init refuses an existing file (never clobber a live checkpoint -- the
    checkpoint-hygiene standing rule); dry-runs pass a throwaway --root;
  - atomic writes (tmp + os.replace): the checkpoint is valid JSON after every
    patch, so a killed run resumes from its last good state;
  - fail-closed throughout: an unserializable or malformed patch raises and leaves
    the file untouched.

Stdlib-only; loaded by path like the rest of tools/loops (not a package); the slug
is shard_logs.slug so one job id names its shards AND its state file. Root defaults
to the repo root (anchored here, cwd never matters -- wt/paths.py convention).

CLI, for bash-driven loop rounds:
  python3 tools/loops/job_state.py --job <id> init <field> [<field> ...]
  python3 tools/loops/job_state.py --job <id> patch '<json-dict>'
  python3 tools/loops/job_state.py --job <id> show
"""
import importlib.util as _ilu
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]


def _shard_logs():
    spec = _ilu.spec_from_file_location("shard_logs", _HERE / "shard_logs.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_slug = _shard_logs().slug

_ENVELOPE_KEYS = {"job", "schema", "step", "updated_utc", "state"}


def state_dir(root=None):
    return Path(root if root is not None else _ROOT) / "work" / "job_state"


def state_path(job_id, root=None):
    return state_dir(root) / (_slug(job_id) + ".json")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_atomic(path, envelope):
    """Serialize FIRST (so a bad value raises before any file is touched), then
    tmp + os.replace so the checkpoint on disk is always complete valid JSON."""
    payload = json.dumps(envelope, indent=1, sort_keys=True, ensure_ascii=False)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(payload + "\n", encoding="utf-8")
    os.replace(tmp, path)


def init_state(job_id, fields, root=None):
    """Create the job's state file with every declared field null. The field list
    is the job's schema -- small, fixed, declared once (SKILL.state: one static
    schema per job class, not per run). Refuses an existing file: a live
    checkpoint is never clobbered; a re-run resumes via load/patch instead."""
    schema = sorted({str(f) for f in fields if str(f).strip()})
    if not schema:
        raise ValueError("job_state: schema needs at least one field name")
    p = state_path(job_id, root)
    if p.exists():
        raise FileExistsError(
            f"job_state: {p} already exists -- a live checkpoint is never "
            f"clobbered; resume with load_state/patch_state, or move it aside "
            f"deliberately")
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(p, {"job": job_id, "schema": schema, "step": 0,
                      "updated_utc": _now(), "state": {f: None for f in schema}})
    return p


def load_state(job_id, root=None):
    """Read and validate the envelope. Missing file raises FileNotFoundError with
    the init pointer; a mangled envelope raises rather than half-loading."""
    p = state_path(job_id, root)
    if not p.exists():
        raise FileNotFoundError(
            f"job_state: no state at {p} -- init_state() starts a job")
    env = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(env, dict) or not _ENVELOPE_KEYS.issubset(env):
        raise ValueError(f"job_state: {p} is not a state envelope "
                         f"(needs keys {sorted(_ENVELOPE_KEYS)})")
    return env


def _merge(dst, patch):
    """SKILL.state merge semantics: null deletes; dict-into-dict recurses;
    anything else replaces. Keys the patch never mentions are untouched."""
    for k, v in patch.items():
        if v is None:
            dst.pop(k, None)
        elif isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v


def patch_state(job_id, patch, root=None):
    """Apply one structured patch and bump the step counter. Fail-closed: a
    non-dict patch, a top-level key outside the declared schema, or an
    unserializable value raises and leaves the file exactly as it was."""
    if not isinstance(patch, dict):
        raise TypeError(f"job_state: patch must be a dict, got {type(patch).__name__}")
    env = load_state(job_id, root)
    unknown = set(patch) - set(env["schema"])
    if unknown:
        raise KeyError(
            f"job_state: patch keys {sorted(unknown)} outside the declared schema "
            f"{env['schema']} -- fix the key, or re-init the job with the field "
            f"(schema is deliberate, never grown by typo)")
    _merge(env["state"], patch)
    env["step"] = int(env["step"]) + 1
    env["updated_utc"] = _now()
    _write_atomic(state_path(job_id, root), env)
    return env


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--job", required=True, help="job id (also names the shards)")
    ap.add_argument("--root", default=None, help="repo root override (dry-runs)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init", help="declare the schema and create the file")
    p_init.add_argument("fields", nargs="+")
    p_patch = sub.add_parser("patch", help="apply one JSON-dict patch")
    p_patch.add_argument("patch_json")
    sub.add_parser("show", help="print the current envelope")
    a = ap.parse_args(argv)
    if a.cmd == "init":
        print(init_state(a.job, a.fields, root=a.root))
    elif a.cmd == "patch":
        print(json.dumps(patch_state(a.job, json.loads(a.patch_json), root=a.root),
                         sort_keys=True, ensure_ascii=False))
    else:
        print(json.dumps(load_state(a.job, root=a.root),
                         sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
