"""setup_env.sh's install decision, run as a shell script.

tests/test_remote_setup_pins.py holds pins.py's verdicts and checks that setup_env.sh names it for
both manifests. That check only reads the script's text. These tests run the script itself, in a
temporary repository and home, with a `python3` shim first on PATH that logs `-m pip` calls and
passes every other call to the real interpreter. No network and no real pip run.

The cases: a pin the environment holds at another version installs, a pin it holds at that version
does not, and a pinned package that is absent installs. The same three for requirements-render.txt.
A test that only imports the packages (`import pytest, pandas, numpy,
requests`) would skip the install on the mismatch and on the absent package. Synthetic manifests only.

An earlier job adds three: a package the image holds twice reaches its pin on a second
install, for each manifest, and a pin two installs cannot reach warns and stops there."""
import importlib.metadata
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SETUP_DIR = ROOT / "tools" / "remote_setup"

pytestmark = pytest.mark.skipif(os.name == "nt" or shutil.which("sh") is None,
                                reason="runs setup_env.sh under a POSIX sh")

PYTEST_HAVE = importlib.metadata.version("pytest")
ABSENT = "wt-setup-pins-absent-probe"


def _run(tmp_path, test_manifest, render_manifest=None, script=None, sites=None, err=None):
    """Run setup_env.sh in a throwaway repo; return (pip calls, stdout).

    With `sites`, a list of directories put first on the interpreter's path in that order, each
    `-m pip install -r` call runs PIP_MODEL on them (see the tests below) instead of
    doing nothing. `err`, a list, receives the script's stderr."""
    repo = tmp_path / "repo"
    rs = repo / "tools" / "remote_setup"
    rs.mkdir(parents=True)
    (rs / "setup_env.sh").write_text(
        script if script is not None else (SETUP_DIR / "setup_env.sh").read_text(encoding="utf-8"),
        encoding="utf-8")
    shutil.copy(SETUP_DIR / "pins.py", rs / "pins.py")
    (rs / "lane_identity.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (repo / "requirements-test.txt").write_text(test_manifest, encoding="utf-8")
    if render_manifest is not None:
        (repo / "requirements-render.txt").write_text(render_manifest, encoding="utf-8")
    shim = tmp_path / "shim"
    shim.mkdir()
    log = tmp_path / "pip.log"
    model = ""
    if sites is not None:
        (shim / "pip_model.py").write_text(PIP_MODEL, encoding="utf-8")
        model = '"%s" "%s" "$@"; ' % (sys.executable, shim / "pip_model.py")
    (shim / "python3").write_text(
        '#!/bin/sh\n'
        'if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then echo "$*" >> "$PIP_LOG"; %sexit 0; fi\n'
        'exec "%s" "$@"\n' % (model, sys.executable), encoding="utf-8")
    (shim / "python3").chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "WT_USER_SETTINGS"}
    env.update(PATH=str(shim) + os.pathsep + env.get("PATH", ""), HOME=str(home),
               CLAUDE_PROJECT_DIR=str(repo), PIP_LOG=str(log),
               # The script fetches the pinned guard from GitHub and installs it under HOME. These tests
               # are about the install decision and make no network call, so git is held to local paths:
               # the fetch is refused, the script warns and goes on, and HOME stays empty.
               GIT_ALLOW_PROTOCOL="file")
    if sites is not None:
        env["PYTHONPATH"] = os.pathsep.join(str(s) for s in sites)
    proc = subprocess.run(["sh", str(rs / "setup_env.sh")], env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr
    if err is not None:
        err.append(proc.stderr)
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    assert not any(home.iterdir()), "the script wrote into HOME with WT_USER_SETTINGS unset"
    return calls, proc.stdout


def _installed(calls, name):
    return any(c.startswith("-m pip install") and c.endswith(name) for c in calls)


def test_a_pin_at_another_version_installs_the_manifest(tmp_path):
    calls, _ = _run(tmp_path, "pytest==0.0.1\n")
    assert _installed(calls, "requirements-test.txt")


def test_a_pin_the_environment_holds_installs_nothing(tmp_path):
    calls, out = _run(tmp_path, "pytest==%s\n" % PYTEST_HAVE)
    assert calls == []
    assert "suite deps already at their pins" in out


def test_an_absent_pinned_package_installs_the_manifest(tmp_path):
    calls, _ = _run(tmp_path, "pytest==%s\n%s==0.0.1\n" % (PYTEST_HAVE, ABSENT))
    assert _installed(calls, "requirements-test.txt")


def test_the_render_set_takes_the_same_decision(tmp_path):
    held = "pytest==%s\n" % PYTEST_HAVE
    calls, _ = _run(tmp_path / "match", held, render_manifest=held)
    assert calls == []
    calls, _ = _run(tmp_path / "drift", held, render_manifest="pytest==0.0.1\n")
    assert _installed(calls, "requirements-render.txt")
    assert not _installed(calls, "requirements-test.txt")
    calls, _ = _run(tmp_path / "absent", held, render_manifest="%s==0.0.1\n" % ABSENT)
    assert _installed(calls, "requirements-render.txt")


# The cloud image holds requests and its dependencies twice, in the user
# site (~/.local, by pip) and in /usr/local (by uv). pip reads one copy of each package, the first
# on sys.path, and uninstalls only that copy. An install can so remove the user-site
# copy and write the pinned version over the /usr/local files while the /usr/local copy's
# old record stays beside the new one. pins.py and pip then read the stale record first, and the
# package reads as drifted after the install. A second install of the same manifest removes the stale record.
#
# PIP_MODEL is that rule, run by the shim on the directories PYTHONPATH lists: for each exact pin, the
# first record on the path is kept when it is at the pin, and otherwise removed, and the pin is
# written to the last directory, the install target. The image's own copy sits in a directory before
# the target, which is how the container read it: the stale record first.
PIP_MODEL = r'''
import os, re, shutil, sys
from pathlib import Path
args = sys.argv[1:]
if "install" not in args or "-r" not in args:
    raise SystemExit(0)
manifest = Path(args[args.index("-r") + 1])
sites = [Path(p) for p in os.environ["PYTHONPATH"].split(os.pathsep)]
for raw in manifest.read_text(encoding="utf-8").splitlines():
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)$", raw.split("#")[0].strip())
    if not m:
        continue
    name, want = re.sub(r"[-_.]+", "_", m.group(1)).lower(), m.group(2)
    copies = [s / e for s in sites for e in sorted(os.listdir(s))
              if e.lower().startswith(name + "-") and e.endswith(".dist-info")]
    if copies and copies[0].name == "%s-%s.dist-info" % (name, want):
        continue
    if copies:
        shutil.rmtree(copies[0])
    new = sites[-1] / ("%s-%s.dist-info" % (name, want))
    new.mkdir(exist_ok=True)
    (new / "METADATA").write_text("Metadata-Version: 2.1\nName: %s\nVersion: %s\n" % (m.group(1), want),
                                  encoding="utf-8")
'''
TWICE = "wt-setup-pins-twice-probe"


def _image_holding_it_twice(tmp_path):
    """user site, system site and install target; the first two hold the probe at 1.0."""
    sites = [tmp_path / "user_site", tmp_path / "system_site", tmp_path / "install_target"]
    for site in sites:
        site.mkdir(parents=True)
    for site in sites[:2]:
        record = site / "wt_setup_pins_twice_probe-1.0.dist-info"
        record.mkdir()
        (record / "METADATA").write_text("Metadata-Version: 2.1\nName: %s\nVersion: 1.0\n" % TWICE,
                                         encoding="utf-8")
    return sites


def _installs(calls, name):
    return sum(1 for c in calls if c.startswith("-m pip install") and c.endswith(name))


def _records(sites):
    return sorted("%s/%s" % (s.name, p.name) for s in sites for p in s.glob("*.dist-info"))


@pytest.mark.parametrize("manifest", ["requirements-test.txt", "requirements-render.txt"])
def test_a_package_the_image_holds_twice_reaches_its_pin_on_a_second_install(tmp_path, manifest):
    sites = _image_holding_it_twice(tmp_path)
    pin = "%s==2.0\n" % TWICE
    if manifest == "requirements-test.txt":
        calls, out = _run(tmp_path, pin, sites=sites)
        assert "remote_setup: suite deps OK (pinned manifest)" in out
    else:
        calls, out = _run(tmp_path, "", render_manifest=pin, sites=sites)
        assert "remote_setup: render deps OK (pinned render set)" in out
    assert _installs(calls, manifest) == 2
    assert _records(sites) == ["install_target/wt_setup_pins_twice_probe-2.0.dist-info"]


def test_a_pin_two_installs_cannot_reach_warns_and_stops_there(tmp_path):
    err = []
    calls, out = _run(tmp_path, "pytest==0.0.1\n", err=err)
    assert _installs(calls, "requirements-test.txt") == 2
    assert "suite deps OK" not in out
    assert "pytest %s installed, pinned 0.0.1" % PYTEST_HAVE in out
    assert "remote_setup: WARN suite pins still drift after a second install" in err[0]
