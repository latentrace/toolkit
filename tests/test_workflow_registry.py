"""Registry canaries for tools/workflows/ -- the versioned home for recurring
dynamic-workflow shapes. The scripts are JS,
executed by the Workflow harness and never by pytest; these canaries hold the
conventions a brief relies on when it cites name@sha12: meta literal present,
name == file stem, declared phases cover the phases used, the autonomy boundary + the citation
line cited, no canonical-path reference, README registry complete. Read-only
over repo files (no live data)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WF_DIR = ROOT / "tools" / "workflows"


def _scripts():
    return sorted(WF_DIR.glob("*.workflow.js"))


def _text(p):
    return p.read_text(encoding="utf-8")


def _stem(p):
    return p.name[: -len(".workflow.js")].replace("_", "-")


def _meta_block(text, name):
    m = re.search(r"export const meta = \{(.*?)\n\}", text, re.S)
    assert m, f"{name}: no `export const meta = {{...}}` closing with a bare }} line"
    return m.group(1)


def test_home_exists_with_the_three_founding_shapes():
    names = {_stem(p) for p in _scripts()}
    assert {"adversarial-doc-review", "port-against-goldens",
            "evidence-sweep-refuted"} <= names


def test_meta_name_matches_stem_and_description_present():
    seen = []
    for p in _scripts():
        meta = _meta_block(_text(p), p.name)
        m = re.search(r"name:\s*'([^']+)'", meta)
        assert m, f"{p.name}: meta.name missing"
        assert m.group(1) == _stem(p), (
            f"{p.name}: meta.name {m.group(1)!r} != stem {_stem(p)!r}")
        assert re.search(r"description:\s*'[^']{10,}'", meta), (
            f"{p.name}: meta.description missing or too short")
        seen.append(m.group(1))
    assert len(seen) == len(set(seen)), "duplicate meta.name across shapes"


def test_used_phases_are_declared_in_meta():
    for p in _scripts():
        text = _text(p)
        declared = set(re.findall(r"title:\s*'([^']+)'", _meta_block(text, p.name)))
        used = (set(re.findall(r"phase:\s*'([^']+)'", text))
                | set(re.findall(r"\bphase\(\s*'([^']+)'", text)))
        assert used, f"{p.name}: no phase assignment found"
        assert used <= declared, f"{p.name}: undeclared phases used: {used - declared}"


def test_no_canonical_path_reference():
    for p in _scripts():
        assert "data/" not in _text(p), (
            f"{p.name}: names a canonical path -- shapes stay canon-blind")


def test_scripts_cite_adr008_and_the_citation_convention():
    for p in _scripts():
        t = _text(p)
        assert "the autonomy boundary" in t, f"{p.name}: must cite the autonomy boundary (stage-and-stop)"
        assert "prompt_hash" in t, f"{p.name}: must carry the name@sha12 citation line"


def test_readme_registry_lists_every_shape():
    readme = _text(WF_DIR / "README.md")
    for p in _scripts():
        assert _stem(p) in readme, f"README.md: missing registry row for {_stem(p)}"
