"""Naming-law canaries for OUTBOUND identity strings (residual): the public name is Latent Trace; the internal codename never rides an
outbound surface. The package surface is held by the fidelity #6 clamp
(test_dossier.py codename canaries); this file holds the other live class found in
the same sweep: HTTP User-Agent strings the source drivers send to external servers,
which land in third-party server logs.

Deliberately NOT covered: the LT_SEC_UA env var NAME (internal, read from
the maintainer's .env; renaming it would break the local checkout) and internal-console text
(hook stderr, CLI help, code comments). The scan below targets the recurrence class:
a UA/USER_AGENT value literal, or any "<codename> research"-shaped identity string,
anywhere under wt/.
"""
import re
from pathlib import Path

WT = Path(__file__).resolve().parent.parent / "wt"
_UA_ASSIGN = re.compile(r"^\s*(?:UA|USER_AGENT)\s*=\s*['\"](?P<val>[^'\"]*)['\"]",
                        re.MULTILINE)
_IDENTITY = re.compile(r"watch" r"tower[\s_-]*research", re.IGNORECASE)


def _py_files():
    return sorted(WT.rglob("*.py"))


def test_ua_value_literals_carry_no_codename():
    offenders = []
    for f in _py_files():
        for m in _UA_ASSIGN.finditer(f.read_text(encoding="utf-8")):
            if "watch" "tower" in m.group("val").lower():
                offenders.append(f"{f}: {m.group('val')}")
    assert not offenders, offenders


def test_no_codename_research_identity_string_anywhere_in_wt():
    # catches the same leak re-introduced under a different variable name, and the
    # docstring example values operators copy into .env
    offenders = [str(f) for f in _py_files()
                 if _IDENTITY.search(f.read_text(encoding="utf-8"))]
    assert not offenders, offenders
