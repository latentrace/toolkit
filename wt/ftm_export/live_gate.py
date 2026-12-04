"""LIVE GATE -- validate the signed schema map's FtM terms against the INSTALLED
followthemoney model (the source of truth once the env is up). Run BEFORE the
export. Any map term NOT in the installed model is a recorded FINDING (design
intent vs live model), never a silent drop.

Returns a GateResult. If followthemoney cannot be imported (no Docker / no
ICU-degraded host env), the gate is BLOCKED (recorded), not failed-open.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from wt.ftm_export import model_spec


@dataclass
class GateResult:
    available: bool
    model_source: str
    schemata_count: int = 0
    degraded: bool = False
    checks: list = field(default_factory=list)     # (term, ok)
    findings: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.available and not self.findings

    def text(self) -> str:
        if not self.available:
            return ("LIVE GATE: BLOCKED -- followthemoney model not importable "
                    f"({self.model_source}). Map terms NOT validated against the "
                    "installed model. Stand up the Docker env (or host ICU-degraded) "
                    "and re-run.\n")
        head = (f"LIVE GATE: {'PASS' if self.ok else 'FINDINGS'} -- "
                f"{sum(1 for _, ok in self.checks if ok)}/{len(self.checks)} terms "
                f"present in installed model ({self.model_source}, "
                f"{self.schemata_count} schemata"
                + (", ICU-degraded" if self.degraded else "") + ")\n")
        lines = [head]
        idt = [ok for term, ok in self.checks if term.startswith("idtype:")]
        if idt:
            lines.append(f"  identifier-TYPE: {sum(idt)}/{len(idt)} authoritative-key "
                         "props confirmed type=identifier\n")
        rng = [ok for term, ok in self.checks if term.startswith("range:")]
        if rng:
            lines.append(f"  endpoint-RANGE: {sum(rng)}/{len(rng)} projector endpoint "
                         "ranges confirmed\n")
        for term, ok in self.checks:
            if not ok:
                lines.append(f"  [MISS] {term}\n")
        if self.findings:
            lines.append("FINDINGS (not in installed model):\n")
            lines += [f"  - {f}\n" for f in self.findings]
        return "".join(lines)


def _load_model():
    """(model, version, degraded) or (None, reason, False)."""
    try:
        import importlib.metadata as md
        from followthemoney import model
        try:
            ver = md.version("followthemoney")
        except Exception:
            ver = "?"
        # ICU-degraded if our normality icu stub is in play
        degraded = False
        try:
            import icu  # noqa
            degraded = getattr(icu, "__doc__", "") and "degraded" in icu.__doc__.lower()
        except Exception:
            pass
        return model, ver, bool(degraded)
    except Exception as exc:   # ImportError or ICU/build failure
        return None, f"{type(exc).__name__}: {exc}", False


def run_gate() -> GateResult:
    model, ver, degraded = _load_model()
    if model is None:
        return GateResult(available=False, model_source=ver)

    res = GateResult(available=True, model_source=f"followthemoney=={ver}",
                     schemata_count=len(model.schemata), degraded=degraded)

    for name in model_spec.GATE_SCHEMATA:
        ok = model.get(name) is not None
        res.checks.append((f"schema:{name}", ok))
        if not ok:
            res.findings.append(f"schema MISSING: {name}")

    for sch, prop in model_spec.GATE_PROPS:
        s = model.get(sch)
        ok = bool(s) and prop in s.properties
        res.checks.append((f"prop:{sch}:{prop}", ok))
        if not ok:
            res.findings.append(f"property MISSING: {sch}:{prop}")

    # identifier-TYPE assertion: every authoritative-key prop must
    # have PropertyType `identifier` in the installed model, not merely exist.
    for sch, prop in model_spec.GATE_IDENTIFIER_PROPS:
        s = model.get(sch)
        p = s.properties.get(prop) if s else None
        tname = getattr(getattr(p, "type", None), "name", None)
        ok = tname == "identifier"
        res.checks.append((f"idtype:{sch}:{prop}", ok))
        if not ok:
            res.findings.append(
                f"identifier-TYPE mismatch: {sch}:{prop} type={tname} (want identifier)")

    # endpoint-RANGE assertion: the range each emitted entity-typed
    # property takes in the installed model, which the projector's range guard keys on.
    for (sch, prop), want in model_spec.ENDPOINT_RANGES.items():
        s = model.get(sch)
        p = s.properties.get(prop) if s else None
        got = getattr(getattr(p, "range", None), "name", None)
        ok = got == want
        res.checks.append((f"range:{sch}:{prop}", ok))
        if not ok:
            res.findings.append(
                f"endpoint-RANGE mismatch: {sch}:{prop} range={got} (want {want})")

    for sch, (exp_s, exp_t) in model_spec.GATE_EDGE_ENDPOINTS.items():
        s = model.get(sch)
        got = (getattr(s, "edge_source", None), getattr(s, "edge_target", None)) if s else (None, None)
        ok = got == (exp_s, exp_t)
        res.checks.append((f"edge:{sch}:{exp_s}->{exp_t}", ok))
        if not ok:
            res.findings.append(
                f"edge endpoints MISMATCH: {sch} expected {exp_s}->{exp_t} got {got}")

    return res
