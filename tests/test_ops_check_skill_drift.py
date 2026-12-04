"""Tests for ops_check.not_installed_skills -- the pure core of the skill-registration orient
guard (2026-07-01). A NEW repo skill (skills/<name>/SKILL.md) has no counterpart in the installed
store until it is registered there. sync_skills.py refreshes an existing install in place but
cannot register a new one, because the store keys each install on a server-issued skillId
(manifest.json ids look like 'skill_0154RtbWHg1kYy3J6WpcTra9', minted by the backend). Observed
2026-07-01: the app AUTO-registers a new repo skill on its own, usually within the session, so the
gap is normally transient; the guard flags a name the auto-install did not pick up. This locks the
pure set logic; the store walk in check_skill_drift() is the thin IO shell. Root script -> load by
path (repo idiom)."""
import importlib.util
import pathlib

_OPS = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OPS)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


def test_all_installed_returns_empty():
    assert oc.not_installed_skills({"a", "b"}, {"a", "b", "docx", "pdf"}) == []


def test_missing_repo_skill_is_flagged():
    # courtlistener-litigation minted in the repo but not yet Settings-installed
    assert oc.not_installed_skills(
        {"lt-graph-mutation", "lt-courtlistener-litigation"},
        {"lt-graph-mutation", "docx"},
    ) == ["lt-courtlistener-litigation"]


def test_result_is_sorted():
    assert oc.not_installed_skills({"c", "a", "b"}, set()) == ["a", "b", "c"]


def test_extra_installed_skills_are_ignored():
    # the store legitimately holds many non-repo skills (vendor docx/pdf, other user
    # installs); only a repo skill with no install is the actionable gap, never the reverse.
    assert oc.not_installed_skills({"a"}, {"a", "x", "y", "z"}) == []


def test_empty_repo_is_empty():
    assert oc.not_installed_skills(set(), {"docx", "pdf"}) == []
