"""wt.security.safe_apply - the reusable, self-validating canon applier.

ONE applier that enforces the full safe-apply contract before it touches canon, so running it is
safe by construction (not by the agent's good behavior). The contract, in one place, unit-tested:

  1. read ALL canon rows into memory first; never open(path,'w') then read.
  2. assert PRESERVATION (every existing row survives, as a prefix) + the EXACT expected delta
     BEFORE writing - addition-only checks miss truncation.
  3. stage the full 5-file result to a throwaway dir and require gate.py GREEN over it.
  4. write a .bak alongside canonical BEFORE writing; revert restores byte-identical.
  5. read/write CRLF-safe (canon is CRLF; .gitattributes * -text).
  6. refuse if a NEW id is already committed as a canon row-id on an off-HEAD branch (the
     local collision check reads the local tree only). Git-based, so
     it degrades to a no-op where git is unavailable; the local check + the orient WARN stand.

It refuses CLOSED: any preservation/delta failure or a gate-RED staged result raises
SafeApplyRefused and writes NOTHING. The caller still runs `py -3.13 gate.py` after, and the
commit still routes through tools/commit_canon.py (the boundary). This module does the
WRITE safely; it does not relax any approval gate. ASCII-only.
"""
import csv
import hashlib
import json
import pathlib
from collections import namedtuple
from datetime import datetime

from wt import paths
from wt.security import contract_digest, gate, stranded_id

# the five canonical files (mirror wt.security.gate.FILES so a staged dir gate.load()s cleanly)
FILES = list(gate.FILES)

Result = namedtuple("Result", ["ok", "gate_green", "applied", "errors"])


def refuse_packaged_canon(canon_dir):
    """An installed tool's packaged demo graph is read-only (wt/paths.py, its third case): a write there would land in the
    install directory. A graph of the user's own sits under LT_HOME and is written as any other."""
    if any(part.lower() in paths.INSTALL_DIRS for part in pathlib.Path(canon_dir).resolve().parts):
        raise SafeApplyRefused("%s is the packaged graph of an installed tool, which is read-only; load your own under LT_HOME"
                               % canon_dir)


class SafeApplyRefused(Exception):
    """Raised when the contract is violated; the applier has written NO canon."""


def read_rows(path):
    """All rows incl. header, CRLF-safe (newline='')."""
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def write_rows(path, rows):
    """Write CRLF (canon is CRLF; preserve it). Creates parent dirs."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\r\n").writerows(rows)


def validate_preservation(cur_rows, merged_rows, expected_add):
    """Anti-8223128: merged_rows MUST be cur_rows (preserved as a prefix) plus exactly
    `expected_add` new rows. Returns a list of error strings (empty == valid)."""
    errs = []
    # The commonest caller mistake is passing csv.DictReader output as `merged` while
    # `cur_rows` came from read_rows(), which returns raw csv.reader LISTS INCLUDING the
    # header. That mismatch trips BOTH checks at once and the pair reads as a data
    # problem rather than a shape problem -- the delta is short by exactly one (the
    # header) and every element compares unequal. Name it, so the caller sees the shape.
    shape_hint = ""
    if merged_rows and not isinstance(merged_rows[0], (list, tuple)):
        shape_hint = (" -- merged rows are %s, not lists: safe_apply expects raw rows in"
                      " read_rows() shape (csv.reader lists, header included), not dicts"
                      % type(merged_rows[0]).__name__)
    if merged_rows[:len(cur_rows)] != cur_rows:
        errs.append("preservation: existing rows not preserved as a prefix (truncation risk)"
                    + shape_hint)
    delta = len(merged_rows) - len(cur_rows)
    if delta != expected_add:
        errs.append("delta %d != expected %d%s" % (delta, expected_add, shape_hint))
    return errs


def write_bak(path, suffix):
    """Byte-exact .bak of `path` at `path+suffix` BEFORE any write. Returns the bak path."""
    path = pathlib.Path(path)
    bak = path.with_name(path.name + suffix)
    bak.write_bytes(path.read_bytes())
    return bak


def revert(path, suffix):
    """Restore `path` byte-identical from its .bak (path+suffix)."""
    path = pathlib.Path(path)
    bak = path.with_name(path.name + suffix)
    path.write_bytes(bak.read_bytes())


def stage_and_gate(canon_dir, merged, stage_dir):
    """Write the full 5-file result (merged where given, current otherwise) to stage_dir and
    return gate.run_checks over it. No canon write. Returns a GateResult."""
    canon_dir = pathlib.Path(canon_dir)
    stage_dir = pathlib.Path(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        rows = merged.get(name)
        if rows is None:
            rows = read_rows(canon_dir / name)
        write_rows(stage_dir / name, rows)
    return gate.run_checks(gate.load(str(stage_dir)))


def safe_apply(*, canon_dir, merged, expected_deltas, stage_dir, bak_suffix, apply=False,
               branch_scan=None, receipt_path=None, job_id="", tier_a_changes=None,
               kickoff=None):
    """Validate -> stage -> gate -> (optionally) write, refusing closed on any failure.

    canon_dir       directory holding the five canonical CSVs.
    merged          {filename: full merged row-list} for the files being changed.
    expected_deltas {filename: expected net row add} - asserted per changed file.
    stage_dir       throwaway dir to gate the merged result before writing.
    bak_suffix      suffix for the .bak written before each canon write (e.g. ".bak.rc").
    apply           False = validate + gate only (no write); True = also write canon.
    receipt_path    optional path: on a SUCCESSFUL apply, write the machine-verifiable
                    JOB RECEIPT that tools/commit_canon.py --receipt validates (D1/D2):
                    per-file rows before/after + delta + sha256 of the
                    written bytes, gate=GREEN, ts, job_id. The receipt is what lets the
                    run's ONE approval cover the commit leg.
    job_id          recorded in the receipt (and the verdict ledger downstream).
    tier_a_changes  optional list of per-change dicts (wt.security.tier_a schema); carried
                    verbatim in the receipt so the commit boundary can VERIFY a Tier-A
                    claim instead of trusting a flag.
    kickoff         optional path to the run's signed kickoff doc:
                    when given, the Contract-Digest over the expected-delta block is
                    verified FIRST -- an edited or unsigned contract refuses closed
                    before anything stages (the loop-to-completion rule re-stop as a property). A kickoff
                    that carries no digest is not passed; the hydration-kickoff skill
                    mandates the digest for new signings.

    Returns Result(ok, gate_green, applied, errors). Raises SafeApplyRefused (no write done)
    on a preservation/delta violation or a gate-RED staged result.
    """
    if kickoff is not None:
        try:
            contract_digest.verify_kickoff(kickoff)
        except contract_digest.ContractDigestError as e:
            raise SafeApplyRefused("contract digest verify failed: %s" % e)

    canon_dir = pathlib.Path(canon_dir)
    if apply:
        refuse_packaged_canon(canon_dir)
    errors = []
    row_counts = {}
    for name, merged_rows in merged.items():
        if name not in FILES:
            errors.append("unknown canonical file: %s" % name)
            continue
        if name not in expected_deltas:
            errors.append("no expected delta given for %s" % name)
            continue
        cur_rows = read_rows(canon_dir / name)
        row_counts[name] = (len(cur_rows), len(merged_rows))
        errors += ["%s: %s" % (name, e)
                   for e in validate_preservation(cur_rows, merged_rows, expected_deltas[name])]
    if errors:
        raise SafeApplyRefused("; ".join(errors))

    res = stage_and_gate(canon_dir, merged, stage_dir)
    if not res.green:
        raise SafeApplyRefused("staged result is gate.py-RED: %s" % "; ".join(res.failures))

    # point-of-harm (contract step 6): refuse if a proposed NEW id is already committed as a
    # canon row-id on an off-HEAD branch. Runs on validate-only too, so a dry-run catches it.
    new_ids_by_file = {}
    for name, merged_rows in merged.items():
        ids = stranded_id.proposed_new_ids(read_rows(canon_dir / name), merged_rows,
                                           stranded_id.ID_COL.get(name, "id"))
        if ids:
            new_ids_by_file[name] = ids
    scan_branches(canon_dir, new_ids_by_file, branch_scan)

    if not apply:
        return Result(ok=True, gate_green=True, applied=False, errors=[])

    # apply: .bak (byte-exact) BEFORE writing, then write the FULL in-memory result
    for name in merged:
        write_bak(canon_dir / name, bak_suffix)
    for name, merged_rows in merged.items():
        write_rows(canon_dir / name, merged_rows)

    if receipt_path:
        write_receipt(receipt_path, canon_dir, job_id=job_id, bak_suffix=bak_suffix,
                      counts={name: (row_counts[name][0], row_counts[name][1],
                                     expected_deltas[name]) for name in merged},
                      tier_a_changes=tier_a_changes)
    return Result(ok=True, gate_green=True, applied=True, errors=[])


def scan_branches(canon_dir, new_ids_by_file, branch_scan=None):
    """Contract step 6, shared with wt.security.safe_merge: raise SafeApplyRefused if any id in
    {filename: ids} is already committed as a canon row-id on an off-HEAD branch, which the local
    collision check does not read. Git-graceful:
    find_branch_id_collisions returns {} where git is unavailable. `branch_scan` is injectable
    (tests); the default scan fetches origin first."""
    scan = branch_scan or stranded_id.find_branch_id_collisions
    if branch_scan is None and new_ids_by_file:
        # refresh refs/remotes first so the scan sees sibling mints already on the remote
        # (best-effort, degrades
        # to the last-fetched picture offline). Injected scans (tests) skip the fetch.
        stranded_id.fetch_origin(canon_dir)
    collisions = scan(new_ids_by_file, canon_dir)
    if collisions:
        raise SafeApplyRefused(stranded_id.format_collisions(collisions))


def write_receipt(receipt_path, canon_dir, *, job_id, bak_suffix, counts, tier_a_changes=None,
                  extra=None):
    """The job receipt (D1/D2), shared with wt.security.safe_merge: attest the gated
    apply so commit_canon --receipt can bind the commit to EXACTLY these bytes. sha256 is of the
    just-written file, so any post-apply edit mismatches at the commit boundary (TOCTOU-closed).
    counts = {filename: (rows_before, rows_after, delta)}; `extra` adds top-level keys (never
    one of the keys commit_guard.receipt_ok reads)."""
    canon_dir = pathlib.Path(canon_dir)
    receipt = dict(extra or {})
    receipt.update({
        "job_id": job_id,
        "ts": datetime.now().isoformat(timespec="seconds"),
        "applied": True,
        "gate": "GREEN",
        "bak_suffix": bak_suffix,
        "files": {
            name: {
                "rows_before": before,
                "rows_after": after,
                "delta": delta,
                "sha256_after": hashlib.sha256((canon_dir / name).read_bytes()).hexdigest(),
            }
            for name, (before, after, delta) in counts.items()
        },
        "tier_a_changes": list(tier_a_changes or []),
    })
    rp = pathlib.Path(receipt_path)
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(receipt, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return receipt
