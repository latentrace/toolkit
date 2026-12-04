#!/usr/bin/env bash
# BB-5.8 host ICU-degraded bootstrap (fallback for when Docker is unavailable).
# Builds work/ftm_export/.venv_ndp with the followthemoney 4.9.2 model importable
# WITHOUT PyICU: a 6-line `icu` stub stands in for the unbuildable C extension so
# normality.transliteration imports. Name-normalization degrades (Latin corpus OK,
# ftm-toolchain-eval); the SCHEMA/PROPERTY registry the LIVE GATE + validator use
# never transliterates, so model validation is unaffected. Canonical path = Docker.
#
# Run from the repo root:  bash wt/ftm_export/docker/host_degraded_bootstrap.sh
set -euo pipefail

VENV=work/ftm_export/.venv_ndp
REQ=wt/ftm_export/docker/requirements.host-degraded.txt

py -3.13 -m venv "$VENV"
PY="$VENV/Scripts/python.exe"          # Windows layout; use bin/python on POSIX
[ -x "$PY" ] || PY="$VENV/bin/python"

# --no-deps: never resolve PyICU (the only no-Windows-wheel C dependency).
"$PY" -m pip install -q --disable-pip-version-check --no-deps -r "$REQ"

# The icu stub: normality.transliteration is the ONLY importer of `icu`.
SP=$("$PY" -c "import site,sys; print([p for p in site.getsitepackages() if p.endswith('site-packages')][0])")
cat > "$SP/icu.py" <<'PYEOF'
"""ICU-degraded stub (BB-5.8): PyICU has no Windows wheel and the host has no
ICU/compiler. normality.transliteration is the only importer. The FtM schema/
property registry the LIVE GATE + validator check never transliterates, so model
validation is unaffected; only name-normalization degrades (Latin corpus OK).
Canonical full-stack path = the Docker image."""
class Transliterator:
    @classmethod
    def createInstance(cls, *_a, **_k):
        return cls()
    def transliterate(self, text):
        return text
PYEOF

"$PY" -c "from followthemoney import model; print('host ICU-degraded model OK, schemata:', len(model.schemata))"
echo "bootstrap OK -> $VENV"
