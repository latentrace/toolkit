"""Contract tests for wt.checkers.prose - the dossier build-time prose lints.

Two checks over rendered content.md: no em/en dashes, and link validation (no
bold-wrapped anchors, no dead markdown links, no bare/plain URLs). Fixture-driven
(a clean sample passes, a dirty sample trips every rule) plus a guard that the real
demo dossier the projector emits is clean.
"""
from pathlib import Path

from wt.checkers import prose
from wt.dossier.loader import CanonSource
from wt.dossier.projector import project

FIX = Path(__file__).parent / "fixtures" / "checkers_prose"
DOSSIER_FIX = Path(__file__).parent / "fixtures" / "dossier_demo"


def _read(name):
    with open(FIX / name, encoding="utf-8", newline="") as f:
        return f.read()


# ---------- no-dash lint ----------

def test_clean_sample_has_no_dash_violations():
    assert prose.dash_violations(_read("clean.md")) == []

def test_dirty_sample_flags_em_and_en_dash():
    kinds = {k for k, _ in prose.dash_violations(_read("dirty.md"))}
    assert kinds == {"em_dash", "en_dash"}

def test_hyphen_minus_is_not_a_dash():
    assert prose.dash_violations("source-type, 2015-2020, co-CEO") == []

def test_dash_inside_the_owners_verbatim_block_is_exempt():
    """the maintainer's supplied text goes in as written, so a dash inside his verbatim block passes and every
    dash outside it still fails (a date range in the owner's cover text)."""
    text = ("Ours – here.\n<!-- verbatim -->\nHis April 7–8, 2026.\n<!-- /verbatim -->\n"
            "And — there.\n")
    assert [(k, s.split(":")[0]) for k, s in prose.dash_violations(text)] == [("en_dash", "L1"), ("em_dash", "L5")]


# ---------- link-validation lint ----------

def test_clean_sample_has_no_link_violations():
    assert prose.link_violations(_read("clean.md")) == []

def test_dirty_sample_flags_bold_dead_and_plain_links():
    kinds = {k for k, _ in prose.link_violations(_read("dirty.md"))}
    assert "bold_anchor" in kinds      # **[x](url)**
    assert "dead_link" in kinds        # [empty url]() / non-http scheme
    assert "plain_link" in kinds       # bare https:// outside a link

def test_real_markdown_link_passes():
    assert prose.link_violations("see [the report](https://example.org/r) here") == []

def test_courtlistener_token_is_not_a_plain_link():
    # 'CL:12345' and chip brackets are not URLs / links
    assert prose.link_violations("- [[Secondary]] Case (src: CL:12345; DEFENDANT)") == []

def test_bold_wrapped_link_with_trailing_colon_is_flagged():
    # a link inside a bold span (even with trailing punctuation) renders
    # plain in the docx builder -> a dead link the strengthened check now catches.
    kinds = {k for k, _ in prose.link_violations("**[Corvane](https://x.gov/d):** text")}
    assert "bold_anchor" in kinds

def test_link_between_two_bold_spans_is_not_flagged():
    # a real hyperlink sitting BETWEEN two separate bold spans is fine (no false positive)
    text = "**Label A** see [the report](https://example.org/r) and **Label B** after."
    assert prose.link_violations(text) == []


# ---------- so-what coverage fold ----------

def test_numbered_section_without_sowhat_is_flagged():
    md = "## 1. HOLDINGS\n\nSome prose with no so-what line.\n"
    kinds = {k for k, _ in prose.sowhat_violations(md)}
    assert kinds == {"missing_sowhat"}

def test_numbered_section_with_sowhat_passes():
    md = "## 1. HOLDINGS\n\n[[Inferred]] **So what:** it matters because X.\n\nbody\n"
    assert prose.sowhat_violations(md) == []

def test_unnumbered_sections_are_exempt_from_sowhat():
    md = "## EXECUTIVE SUMMARY\n\nnarrative\n\n## Core issue - Key cluster\n\nchains\n"
    assert prose.sowhat_violations(md) == []


# ---------- aggregate ----------

def test_ok_helper():
    assert prose.ok(_read("clean.md")) is True
    assert prose.ok(_read("dirty.md")) is False

def test_report_renders_pass_and_fail():
    assert "PROSE LINTS - PASS" in prose.report(_read("clean.md"))
    assert "PROSE LINTS - FAIL" in prose.report(_read("dirty.md"))


# ---------- the real dossier the projector emits is clean ----------

def test_projected_demo_dossier_passes_all_prose_lints():
    proj = project("P90001", CanonSource.from_dir(DOSSIER_FIX), compiled="2026-06-15")
    results = prose.lint(proj.content_md)
    failed = {r.name: r.violations for r in results if not r.ok}
    assert not failed, failed


def test_internal_link_live_only_on_a_nav_document_with_its_anchor():
    """a nav document's [2.1](#sec-2.1) and [B4-1](#src-B4-1) resolve to anchors the render
    sets; the same link without nav, or to a section that does not exist, stays a dead link."""
    body = ("### 2.1 The capital increases\n\nSee [2.1](#sec-2.1), [ledger](#src-B4-1) and [x](#sec-9.9).\n\n"
            "| ID | Record |\n| --- | --- |\n| B4-1 | the appendix |\n")
    nav = "<!-- meta: label=ANNEX; nav=2 -->\n" + body
    dead = [s for k, s in prose.link_violations(nav) if k == "dead_link"]
    assert dead == ["[x](#sec-9.9)"]
    assert len([k for k, _ in prose.link_violations(body) if k == "dead_link"]) == 3
