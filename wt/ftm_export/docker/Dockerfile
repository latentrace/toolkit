# BB-5.8 FtM env -- PRIMARY image: the controlled environment where followthemoney
# 4.9.2 + the REAL PyICU install cleanly (the model + validation env that matches
# the signed schema map).
#
# WHY this image exists: PyICU has no binary wheel and must be COMPILED against
# system ICU (libicu-dev) with a C++ toolchain + root -- none of which a plain
# Windows host (py -3.13) has. Inside this image the ICU libs + compiler are
# present, so followthemoney 4.9.2 + real PyICU install and import (the build-time
# smoke check below fails the build if either does not).
#
# nomenklatura is NOT here: it pins followthemoney<3.0.0 (incompatible with 4.9.2).
# The matching/xref layer is the separate Dockerfile.xref image (ftm 2.9.x era).
#
# python:3.13-slim matches the host interpreter (py -3.13) so the
# projection code behaves identically in and out of the container. Moved from
# the earlier base on 2026-11-16: that line reached
# its end of life on 2026-10-01 (PEP 619). Not yet rebuilt on the new base: the
# first build's smoke check below is the proof the lock resolves.
FROM python:3.13-slim

# build toolchain + ICU dev headers (the PyICU compile dependency) + git.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        pkg-config \
        libicu-dev \
        git \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUTF8=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install the FtM stack first (its own layer, so code edits do not re-resolve it).
COPY wt/ftm_export/docker/requirements.txt /app/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/requirements.txt

# BUILD-TIME SMOKE: followthemoney + the REAL PyICU import (not the host stub). A
# failure here fails the build -- "confirm import" is enforced, not assumed.
RUN python - <<'PY'
import importlib.metadata as md
import followthemoney, icu
from followthemoney import model
print("followthemoney ==", md.version("followthemoney"), "| schemata:", len(model.schemata))
print("PyICU OK -- ICU_VERSION:", icu.ICU_VERSION)
assert model.get("Company") and model.get("Ownership"), "FtM model incomplete"
# real PyICU transliterates non-latin; the host stub returns input unchanged.
_t = icu.Transliterator.createInstance("Any-Latin")
assert _t.transliterate("Москва") != "Москва", \
    "icu is a stub (identity transliterate), not the real ICU build"
print("PyICU OK -- real transliteration confirmed")
print("FtM ENV OK (followthemoney 4.9.2 + real PyICU)")
PY

# The repo (projector + validator) goes in last.
COPY . /app

# Default: run the P90001 export and stage to work/ftm_export/ (read-only over canon).
CMD ["python", "-m", "wt.ftm_export", "--anchor", "P90001", "--out", "work/ftm_export"]
