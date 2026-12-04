"""contract_digest -- freeze the signed kickoff's expected-delta block.

the loop-to-completion rule (as amended) says a contract change mid-run is a RE-STOP, not a self-serve
edit. This module makes that rule a property of the
`## 7. Expected-delta assertions` block between signing and apply:

  sign    at kickoff signing, sha256 the normalized expected-delta block and write one
          `Contract-Digest: sha256:<hex>` line into the doc (the CLI below).
  verify  before any gated apply, recompute and compare. A mismatch -- or a kickoff
          passed for verification that carries NO digest line -- refuses CLOSED. An
          edited block is mechanically a re-scope: restore the block or re-sign.

Grandfathering is caller-side by design: verification runs only when a kickoff is
explicitly passed (safe_apply(kickoff=...), commit_canon --kickoff). A kickoff that
carries no digest line is not passed; the hydration-kickoff skill mandates the digest
for every new kickoff.

Structure rules (all line-based, all FENCE-AWARE -- kickoffs mandate pasted probe
output, so fenced snippets are normal inside the block, and a `## ` or
`Contract-Digest:` line inside a ``` fence is DATA, never structure):
  - the contract heading is an UNFENCED line starting exactly `## ` and containing
    "Expected-delta assertions"; zero or 2+ such headings refuse (ambiguous contract);
  - the block runs to the next UNFENCED `## ` line (or EOF);
  - the digest line is an UNFENCED `Contract-Digest: sha256:<hex>` line; verification
    requires exactly one; signing refuses on 2+ (a doc verify would refuse must not
    sign quietly);
  - digest lines (unfenced) are excluded from the digested content wherever they sit,
    so signing cannot change the block it signs.

Normalization: per-line trailing whitespace stripped, leading/trailing blank lines
dropped, LF joins -- a CRLF checkout or a trailing-space edit never flips the digest,
while ANY content change does. The --write CLI preserves the FILE's own line endings
byte-for-byte outside the one inserted/updated line (the repo's `* -text` gitattributes
means an EOL rewrite would be whole-file churn). Stdlib-only; file IO explicit UTF-8.

CLI (signing helper, run by the maintainer at signing):
  py -3.13 -m wt.security.contract_digest docs/kickoffs/Kickoff_X_2026-07-23.md
      prints the digest line for the doc's block (no write)
  py -3.13 -m wt.security.contract_digest <doc> --write
      inserts or updates the Contract-Digest line in place (byte-idempotent)
"""
import hashlib
import re
from pathlib import Path

HEADING_RE = re.compile(r"^## .*Expected-delta assertions")
DIGEST_LINE_RE = re.compile(r"^Contract-Digest:[ \t]*(sha256:[0-9a-f]{64})[ \t]*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


class ContractDigestError(ValueError):
    """Block missing/ambiguous, digest line missing/ambiguous, or digest mismatch."""


def _scan_lines(text):
    """[(line, fenced)] with proper open/close toggling: a fence marker line closes an
    open fence or opens a new one, and is itself always 'fenced' (it is structure of
    the snippet, not of the kickoff)."""
    out, fenced = [], False
    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if _FENCE_RE.match(ln):
            out.append((ln, True))
            fenced = not fenced
        else:
            out.append((ln, fenced))
    return out


def _block_bounds(lines):
    """(start, end) line indices of the expected-delta block: the unfenced contract
    heading through the line before the next unfenced `## ` heading (or EOF).
    Fail-closed on zero or multiple candidate headings."""
    heads = [i for i, (ln, fenced) in enumerate(lines)
             if not fenced and HEADING_RE.match(ln)]
    if not heads:
        raise ContractDigestError(
            "contract_digest: no unfenced '## ... Expected-delta assertions' heading "
            "found -- a kickoff without the block has no freezable contract")
    if len(heads) > 1:
        raise ContractDigestError(
            "contract_digest: %d expected-delta headings found -- ambiguous contract, "
            "refusing to pick one" % len(heads))
    start = heads[0]
    end = len(lines)
    for i in range(start + 1, len(lines)):
        ln, fenced = lines[i]
        if not fenced and ln.startswith("## "):
            end = i
            break
    return start, end


def _block_content(lines, start, end):
    """The digestable block: its lines minus unfenced Contract-Digest lines (the
    signature is never part of what it signs; a fenced digest-format line is data
    and stays)."""
    return [ln for ln, fenced in lines[start:end]
            if fenced or not DIGEST_LINE_RE.match(ln)]


def extract_expected_block(text):
    """The expected-delta section as digestable text (see _block_content)."""
    lines = _scan_lines(text)
    start, end = _block_bounds(lines)
    return "\n".join(_block_content(lines, start, end))


def _normalize(block):
    lines = [ln.rstrip() for ln in block.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def contract_digest(block):
    """`sha256:<hex>` over the normalized block. Pure."""
    norm = _normalize(block)
    if not norm:
        raise ContractDigestError("contract_digest: expected-delta block is empty")
    return "sha256:" + hashlib.sha256(norm.encode("utf-8")).hexdigest()


def digest_of_text(text):
    """Digest of a full kickoff document's expected-delta block."""
    return contract_digest(extract_expected_block(text))


def _digest_line_indices(lines):
    return [i for i, (ln, fenced) in enumerate(lines)
            if not fenced and DIGEST_LINE_RE.match(ln)]


def verify_text(text, where="kickoff"):
    """Verify a full kickoff document against its own (unfenced) Contract-Digest line.
    Returns the verified digest string. Raises ContractDigestError, always naming
    the failure: no digest line (unsigned-for-freeze), multiple lines (ambiguous),
    or recomputed != recorded (the block changed after signing -- a re-scope)."""
    lines = _scan_lines(text)
    idx = _digest_line_indices(lines)
    if not idx:
        raise ContractDigestError(
            "contract_digest: %s carries no Contract-Digest line -- sign the contract "
            "first (py -3.13 -m wt.security.contract_digest <doc> --write)" % where)
    if len(idx) > 1:
        raise ContractDigestError(
            "contract_digest: %s carries %d Contract-Digest lines -- ambiguous, "
            "refusing" % (where, len(idx)))
    recorded = DIGEST_LINE_RE.match(lines[idx[0]][0]).group(1)
    actual = digest_of_text(text)
    if actual != recorded:
        raise ContractDigestError(
            "contract_digest: MISMATCH in %s -- recorded %s but the expected-delta "
            "block now digests to %s; the contract changed after signing. This is a "
            "re-scope: restore the block or re-stop for a fresh signature"
            % (where, recorded, actual))
    return actual


def verify_kickoff(path):
    """verify_text over a file. UTF-8 explicit; any read failure (missing file,
    directory, non-UTF-8 bytes) is a ContractDigestError -- callers branch on ONE
    exception type, nothing escapes as a raw OSError."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ContractDigestError(
            "contract_digest: cannot read kickoff %s (%s: %s)"
            % (path, e.__class__.__name__, e)) from e
    return verify_text(text, where=str(path))


def sign_text(text):
    """Return (new_text_LF, digest): the LF-normalized document with its
    Contract-Digest line updated in place (exactly one already present) or inserted
    on its own line immediately after the expected-delta block. Refuses on 2+
    existing digest lines -- a document verify_text would refuse as ambiguous must
    not sign quietly. Callers that write files preserve the file's own EOL (main())."""
    lines = _scan_lines(text)
    idx = _digest_line_indices(lines)
    if len(idx) > 1:
        raise ContractDigestError(
            "contract_digest: %d Contract-Digest lines already present -- ambiguous; "
            "remove the stale one(s) before signing" % len(idx))
    start, end = _block_bounds(lines)
    digest = contract_digest("\n".join(_block_content(lines, start, end)))
    line = "Contract-Digest: %s" % digest
    raw = [ln for ln, _ in lines]
    if idx:
        raw[idx[0]] = line
    else:
        raw.insert(end, line)
    return "\n".join(raw), digest


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="contract_digest", description=__doc__)
    ap.add_argument("kickoff", help="path to the kickoff doc")
    ap.add_argument("--write", action="store_true",
                    help="insert/update the Contract-Digest line in place")
    a = ap.parse_args(argv)
    p = Path(a.kickoff)
    raw = p.read_bytes().decode("utf-8")
    term = "\r\n" if "\r\n" in raw.split("\n", 1)[0] + "\n" else "\n"
    new_lf, digest = sign_text(raw)
    if a.write:
        out = new_lf.replace("\n", term) if term == "\r\n" else new_lf
        p.write_bytes(out.encode("utf-8"))
        print("signed: %s" % digest)
    else:
        print("Contract-Digest: %s" % digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
