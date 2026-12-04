#!/usr/bin/env python3
"""wf_bridge -- cross-process CLI over the loop_runtime primitives.

loop_runtime.py holds the run-half properties as pure Python; the wrappers that
actually drive fan-outs are NOT Python (a dynamic-workflow script is JS, a brief's loop
mechanics may be bash/PowerShell). This bridge is the four call sites as subprocess
calls, so the properties bind cross-process and cross-platform:

  tag           observation_tag: stamp step k/N + context-remaining (50%/25% escalations)
  spawn-check   check_spawn: downward-only tier delegation; adjudication/canonical-write
                unspawnable at ANY tier (the autonomy boundary unchanged). --job-class is REQUIRED at
                this surface: the in-process API may skip the class gate when the class
                is genuinely unknown to the caller, but a cross-process wrapper always
                knows what it is spawning, so here omission would be a silent bypass.
  claim         WriteClaimRegistry semantics with a lockfile per claim. Lock CREATION is
                atomic (O_CREAT|O_EXCL, POSIX and Windows); the owner payload is written
                on the same fd immediately. A reader that finds the lock present but
                empty/unreadable retries briefly (a winner mid-write), then fails toward
                exit 3 naming the lock path -- a lock it cannot attribute is still a
                lock, and "do not write here" is the safe direction. Stale locks from a
                crashed sibling are therefore a KNOWN LIMITATION: they hold the claim
                until repaired deliberately (the error names the exact file to inspect).
                Conflict/idempotency semantics come from WriteClaimRegistry itself --
                one normalizer, one message source, never a divergent copy.
  repeat-check / repeat-record
                RepeatBlocker over a JSON state file. State is PER-OWNER BY CONVENTION
                (one writer per file -- the bridge does NOT lock the state file; two
                writers sharing one file can lose increments, so don't). Writes go
                tmp + os.replace, atomic on both platforms, so a crash cannot leave a
                half-written state whose only recovery would reset a counter. A corrupt
                state file still fails CLOSED: it never silently resets a counter that
                may be one failure from a block. An empty command cannot be tracked and
                is refused (an empty shell variable would otherwise disable the guard).

Exit codes (a wrapper branches on these; nothing else escapes):
  0 ok
  2 fail-closed: bad input, tier/class violation, corrupt repeat state, or any
    filesystem/OS error (unreadable --state, --dir colliding with a file, ...)
  3 write-claim conflict, including an unattributable (stale/foreign) lock
  4 repeat-blocked

State/lock dirs are caller-supplied (by convention under work/, gitignored run-scratch);
this module never touches canonical paths and never imports wt.paths -- it is run-half
harness, not graph IO. All file IO explicit UTF-8.
"""
import argparse
import hashlib
import json
import os
import sys
import time

import loop_runtime as lr

EXIT_OK = 0
EXIT_FAIL_CLOSED = 2
EXIT_CLAIM_CONFLICT = 3
EXIT_REPEAT_BLOCKED = 4

# A winner writes its payload on the lock fd immediately after O_EXCL create; a reader
# seeing an empty/partial lock is almost always mid-write, so retry briefly before
# declaring the lock unattributable.
_LOCK_READ_TRIES = 5
_LOCK_READ_WAIT_S = 0.05


class UnattributableLockError(RuntimeError):
    """A claim lock exists but its owner cannot be read (crashed sibling, foreign
    writer, or torn payload after retries). The lock still holds: exit 3."""


def _die(code, msg):
    print(msg, file=sys.stderr)
    return code


# --- tag ------------------------------------------------------------------------


def cmd_tag(args):
    print(lr.observation_tag(args.step, args.total, args.remaining))
    return EXIT_OK


# --- spawn-check ------------------------------------------------------------------


def cmd_spawn_check(args):
    s, c = lr.check_spawn(args.spawner, args.child, args.job_class)
    print(f"spawn-ok {s} -> {c}")
    return EXIT_OK


# --- claim ------------------------------------------------------------------------


def _read_lock_owner(lock):
    """Owner from an existing lock, with a bounded retry for a winner mid-write.
    Raises UnattributableLockError (exit 3) when the payload never becomes readable:
    empty file, invalid JSON, or JSON without an owner field."""
    last = "empty or unreadable payload"
    for _ in range(_LOCK_READ_TRIES):
        try:
            with open(lock, "r", encoding="utf-8") as f:
                raw = f.read()
            if raw.strip():
                owner = json.loads(raw).get("owner")
                if isinstance(owner, str) and owner.strip():
                    return owner
                last = "payload carries no owner field"
        except ValueError as e:   # json.JSONDecodeError is a ValueError
            last = f"payload is not valid JSON ({e})"
        time.sleep(_LOCK_READ_WAIT_S)
    raise UnattributableLockError(
        f"wf_bridge: claim lock exists but cannot be attributed ({last}) -- the lock "
        f"HOLDS (do not write to the claimed path); if its writer is dead, repair "
        f"deliberately by inspecting and removing '{lock}'")


def cmd_claim(args):
    # One semantics source: an in-memory registry validates owner+path and, seeded with
    # the on-disk holder, raises the canonical WriteClaimConflict for a different owner.
    probe = lr.WriteClaimRegistry()
    key = probe.claim(args.path, args.owner)
    os.makedirs(args.dir, exist_ok=True)
    lock = os.path.join(args.dir, hashlib.sha256(key.encode("utf-8")).hexdigest() + ".claim")
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    except FileExistsError:
        held = _read_lock_owner(lock)
        reg = lr.WriteClaimRegistry()
        reg.claim(args.path, held)          # seed with the on-disk holder
        reg.claim(args.path, args.owner)    # same owner passes; different raises
        print(f"claim-ok {key} already held by {args.owner!r}")
        return EXIT_OK
    payload = json.dumps({"owner": args.owner, "path": key}, ensure_ascii=False)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
    print(f"claim-ok {key} claimed by {args.owner!r}")
    return EXIT_OK


# --- repeat-check / repeat-record ---------------------------------------------------


def _require_command(command):
    if not str(command).strip():
        raise ValueError("wf_bridge: empty command cannot be tracked -- an empty shell "
                         "variable here would silently disable the repeat guard")
    return command


def _load_fails(state_path):
    if not os.path.exists(state_path):
        return {}
    with open(state_path, "r", encoding="utf-8") as f:
        raw = f.read()
    try:
        data = json.loads(raw)
        fails = data["fails"]
        if not isinstance(fails, dict):
            raise ValueError("fails is not a dict")
        return {str(k): int(v) for k, v in fails.items()}
    except (ValueError, KeyError, TypeError) as e:
        # Fail CLOSED: a corrupt counter may be one failure from a block; never reset it.
        raise ValueError(f"wf_bridge: corrupt repeat state {state_path!r} ({e}); "
                         f"repair or remove it deliberately -- refusing to guess") from e


def _blocker_from(fails):
    b = lr.RepeatBlocker()
    b._fails = dict(fails)
    return b


def cmd_repeat_check(args):
    _blocker_from(_load_fails(args.state)).check(_require_command(args.command))
    print("repeat-ok")
    return EXIT_OK


def cmd_repeat_record(args):
    cmd = _require_command(args.command)
    fails = _load_fails(args.state)
    b = _blocker_from(fails)
    b.record(cmd, args.ok)
    state = os.path.abspath(args.state)
    os.makedirs(os.path.dirname(state), exist_ok=True)
    tmp = state + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"fails": b._fails}, f, ensure_ascii=False, indent=0)
    os.replace(tmp, state)  # atomic on POSIX and Windows: no torn state, ever
    print("recorded")
    return EXIT_OK


# --- entry ------------------------------------------------------------------------


def build_parser():
    p = argparse.ArgumentParser(prog="wf_bridge", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("tag")
    t.add_argument("--step", required=True, type=int)
    t.add_argument("--total", required=True, type=int)
    t.add_argument("--remaining", required=True, type=float)
    t.set_defaults(fn=cmd_tag)

    s = sub.add_parser("spawn-check")
    s.add_argument("--spawner", required=True)
    s.add_argument("--child", required=True)
    s.add_argument("--job-class", required=True)
    s.set_defaults(fn=cmd_spawn_check)

    c = sub.add_parser("claim")
    c.add_argument("--dir", required=True)
    c.add_argument("--path", required=True)
    c.add_argument("--owner", required=True)
    c.set_defaults(fn=cmd_claim)

    rc = sub.add_parser("repeat-check")
    rc.add_argument("--state", required=True)
    rc.add_argument("--command", required=True)
    rc.set_defaults(fn=cmd_repeat_check)

    rr = sub.add_parser("repeat-record")
    rr.add_argument("--state", required=True)
    rr.add_argument("--command", required=True)
    g = rr.add_mutually_exclusive_group(required=True)
    g.add_argument("--ok", dest="ok", action="store_true")
    g.add_argument("--failed", dest="ok", action="store_false")
    rr.set_defaults(fn=cmd_repeat_record)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except lr.RepeatBlockedError as e:
        return _die(EXIT_REPEAT_BLOCKED, str(e))
    except (lr.WriteClaimConflict, UnattributableLockError) as e:
        return _die(EXIT_CLAIM_CONFLICT, str(e))
    except (lr.TierEscalationError, lr.UnspawnableClassError, ValueError) as e:
        return _die(EXIT_FAIL_CLOSED, str(e))
    except OSError as e:
        # The whole OS-error family classifies as fail-closed, never a bare traceback:
        # --state at a directory, --dir at a file, permission walls, empty --dir, ...
        return _die(EXIT_FAIL_CLOSED, f"wf_bridge: filesystem error ({e})")


if __name__ == "__main__":
    sys.exit(main())
