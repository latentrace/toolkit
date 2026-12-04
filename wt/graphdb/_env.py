"""Read connection settings from repo-root .env (gitignored). No secrets on
command lines, in code, or in logs -- this module is the only reader.

Presence check: prints PRESENT/ABSENT per exact name, never a
value, and exits 1 if anything is absent -- so a job's precondition can be a
command that fails closed instead of a sentence:

    py -3.13 -m wt.graphdb._env OPENCORPORATES_API_KEY OPENCORPORATES_BASE_URL
"""
import os
from wt import paths


def same_name(a, b):
    """Env-var names match case-insensitively, as Windows treats them (a secret
    stored as OPENSKY_API_Client_Secret is the one every consumer and the
    register read as OPENSKY_API_CLIENT_SECRET, and an exact-case reader would call it
    ABSENT). Names only; this never touches a value."""
    return a.strip().upper() == b.strip().upper()


def env(key, default=None):
    f = paths.WORK.parent / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if same_name(k, key):
                    return v.strip()
    if key in os.environ:
        return os.environ[key]
    for k, v in os.environ.items():
        if same_name(k, key):
            return v
    return default


def absent_names(declared, present):
    """Pure. The declared names with no case-insensitive match among the present
    names; order preserved. Used by ops_check's declared-keys check."""
    have = {n.strip().upper() for n in present}
    return [n for n in declared if n.strip().upper() not in have]


def key_names(root=None):
    """Every key NAME declared in .env, in file order. Names only, never values. `root` reads
    another checkout's .env (ops_check's tests point it at a throwaway)."""
    f = (root or paths.WORK.parent) / ".env"
    names = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                names.append(line.split("=", 1)[0].strip())
    return names


def value_kind(value):
    """Pure. 'empty', 'ref' (a ${VAR}, op:// or bws:// pointer) or 'literal'. Never the value."""
    v = (value or "").strip().strip("\"'")
    if not v:
        return "empty"
    if v.startswith(("${", "op://", "bws://")) or (v.startswith("$") and v[1:].replace("_", "").isalnum()):
        return "ref"
    return "literal"


def key_kinds(root=None):
    """[(name, kind)] for every key in .env, in file order: tools/lt.py
    doctor asks which keys still sit in plaintext. Names and kinds only, never values."""
    f = (root or paths.WORK.parent) / ".env"
    out = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out.append((k.strip(), value_kind(v)))
    return out


def presence(names, reader=None):
    """{name: "PRESENT" | "ABSENT"} for each exact name. `reader` is injectable
    so tests never touch a real .env; the value itself is never returned."""
    reader = reader or env
    return {n: ("PRESENT" if reader(n) else "ABSENT") for n in names}


def _main(argv):
    names = [a for a in argv if not a.startswith("-")]
    if not names:
        print("usage: py -3.13 -m wt.graphdb._env NAME [NAME ...]"
              "   (prints PRESENT/ABSENT per name, never a value; exit 1 if any absent)")
        return 2
    res = presence(names)
    for n in names:
        print("%-34s %s" % (n, res[n]))
    return 0 if all(v == "PRESENT" for v in res.values()) else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
