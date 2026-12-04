#!/usr/bin/env python3
"""env_doctor -- advisory preflight so jobs fail at orient, not mid-run.

Checks the recurring taxes from the lane docs + the retros. WARN/INFO never
blocks; only a broken core (no pandas / no wt) FAILs. Run at terminal orient:
    py -3.13 tools/loops/env_doctor.py
"""
import sys, shutil, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
rc = 0
def ok(m):   print(f"  OK    {m}")
def info(m): print(f"  INFO  {m}")
def warn(m): print(f"  WARN  {m}")
def fail(m):
    global rc; rc = 1; print(f"  FAIL  {m}")

print("env_doctor (advisory preflight)")

v = sys.version_info
if (v.major, v.minor) == (3, 13): ok(f"interpreter {v.major}.{v.minor}")
else: warn(f"interpreter {v.major}.{v.minor}; expected 3.13 -> use 'py -3.13', never bare python")

lock = ROOT / ".git" / "index.lock"
if lock.exists(): warn("stale .git/index.lock present -> Remove-Item .git\\index.lock before any commit")
else: ok("no stale .git/index.lock")

try:
    import pandas; ok(f"pandas {pandas.__version__}")
except Exception as e: fail(f"pandas not importable ({e})")

try:
    sys.path.insert(0, str(ROOT)); from wt import paths; ok("wt package importable")
except Exception as e: fail(f"wt not importable ({e})")

try:
    import pytest; ok(f"pytest {pytest.__version__}")
except Exception: warn("pytest not importable here (suite gate runs terminal-side)")

try:
    import pyreadline  # noqa: F401
    warn("legacy pyreadline present -> uninstall it, install pyreadline3 (it crashes pytest on 3.10)")
except Exception: ok("no legacy pyreadline")

dk = shutil.which("docker")
if not dk: warn("docker not on PATH (xref needs it)")
else:
    try:
        r = subprocess.run([dk, "info"], capture_output=True, timeout=8)
        if r.returncode == 0: ok("docker daemon reachable")
        else: warn("docker present but daemon down -> start Docker Desktop (first boot may need a reboot)")
    except Exception: warn("docker present but not responding -> start Docker Desktop")

if shutil.which("soffice"): ok("soffice on PATH")
else: warn("soffice not on PATH (dossier PDF falls back to Word; open a FRESH shell after install)")

print(f"env_doctor rc={rc} (0=ok/advisory, 1=hard fail)")
sys.exit(rc)
