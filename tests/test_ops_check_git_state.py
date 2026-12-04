"""Pins for two ops_check checks:
git_state (mid-rebase / stale index.lock / unstaged-edit-about-to-be-eaten) and
declared_keys (the register's Live table vs the keyboard .env, names only).

Pure logic only, loaded by path like tests/test_ops_check_select.py; no check is
invoked and no live repo state is read."""
import importlib.util
import pathlib

_OC = pathlib.Path(__file__).resolve().parents[1] / "ops_check.py"
_spec = importlib.util.spec_from_file_location("ops_check", _OC)
oc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(oc)


# --- git_state --------------------------------------------------------------

def test_clean_state_has_no_findings():
    assert oc.git_state_findings(False, None, []) == []


def test_fresh_lock_is_not_stale():
    assert oc.git_state_findings(False, 30, []) == []


def test_stale_lock_is_a_finding_naming_the_one_liner():
    out = oc.git_state_findings(False, 6 * 3600, [])
    assert len(out) == 1
    assert "stale .git/index.lock" in out[0] and "360 min" in out[0]
    assert "Remove-Item" in out[0]


def test_mid_rebase_alone_is_one_finding():
    out = oc.git_state_findings(True, None, [])
    assert len(out) == 1 and "IN PROGRESS" in out[0]


def test_mid_rebase_with_unstaged_edits_warns_about_the_abort_eating_them():
    """An abort hard-resets the worktree, and an unstaged edit goes with it."""
    out = oc.git_state_findings(True, 6 * 3600,
                                ["tools/board/latentrace_board.html"])
    assert len(out) == 3
    assert any("DISCARDS" in f and "latentrace_board.html" in f for f in out)


# --- declared_keys ----------------------------------------------------------

REGISTER = """# Access Register

## Live -- keyed APIs (keyboard `.env`, `<SOURCE>_API_KEY` convention)

| Source | Env var (name only) | Consumer in repo | Since | Notes |
|---|---|---|---|---|
| FEC | `FEC_API_KEY` | `wt/sources/fec` | 2026-06 | live |
| OpenSanctions | `OPENSANCTIONS_API_KEY` | `wt/checkers/opensanctions.py` | 2026-08-31 | note mentions `OTHER_THING` in notes column |

## Not held -- reserved var names (a consumer exists; the key is optional or pending)

| Source | Env var (reserved) | Consumer | Status |
|---|---|---|---|
| OpenCorporates | `OPENCORPORATES_API_TOKEN` | scaffold | pending |
"""


def test_live_table_names_come_from_column_two_of_the_live_table_only():
    names = oc.live_table_key_names(REGISTER)
    assert names == ["FEC_API_KEY", "OPENSANCTIONS_API_KEY"]
    # the pending table's key is allowed to be absent and must NOT be scanned
    assert "OPENCORPORATES_API_TOKEN" not in names
    # a backticked name in the notes column is not a declaration
    assert "OTHER_THING" not in names


def test_no_live_table_means_no_names():
    assert oc.live_table_key_names("# nothing here\n") == []


# --- declared_keys after the vault move -----------

TEMPLATE = """# env.tpl -- names only
# [vault: lt-keyboard]
FEC_API_KEY=
# [vault: lt-grants]
OPENSANCTIONS_API_KEY=
# [config: .env]
NEO4J_URI=
"""


def test_template_sections_maps_each_name_to_its_section():
    assert oc.template_sections(TEMPLATE) == {
        "FEC_API_KEY": "vault: lt-keyboard",
        "OPENSANCTIONS_API_KEY": "vault: lt-grants",
        "NEO4J_URI": "config: .env",
    }


def test_template_sections_rejects_a_value_on_a_line():
    """The template is names only; a line with a value is not a declaration."""
    assert oc.template_sections("# [vault: lt-keyboard]\nFEC_API_KEY=abc\n") == {}


def test_key_in_dotenv_or_process_env_is_present():
    absent, vaulted, untemplated = oc.declared_key_status(
        ["FEC_API_KEY", "OPENSANCTIONS_API_KEY"], ["fec_api_key"],
        ["OPENSANCTIONS_API_KEY"], oc.template_sections(TEMPLATE))
    assert (absent, vaulted, untemplated) == ([], [], [])


def test_vaulted_key_not_loaded_is_vaulted_not_absent():
    """After the move .env holds no key; a template-vaulted name outside the wrapper
    is not drift, so it must not read ABSENT."""
    absent, vaulted, _ = oc.declared_key_status(
        ["FEC_API_KEY", "OPENSANCTIONS_API_KEY"], [], [], oc.template_sections(TEMPLATE))
    assert absent == [] and vaulted == ["FEC_API_KEY", "OPENSANCTIONS_API_KEY"]


def test_name_in_no_place_is_still_absent():
    """Drift: the register names a key nothing holds."""
    absent, vaulted, untemplated = oc.declared_key_status(
        ["OPENCORPORATES_API_TOKEN"], [], [], oc.template_sections(TEMPLATE))
    assert absent == ["OPENCORPORATES_API_TOKEN"] and vaulted == []
    assert untemplated == ["OPENCORPORATES_API_TOKEN"]


def test_config_section_name_does_not_count_as_vaulted():
    absent, vaulted, _ = oc.declared_key_status(["NEO4J_URI"], [], [],
                                                oc.template_sections(TEMPLATE))
    assert absent == ["NEO4J_URI"] and vaulted == []


def test_no_template_means_no_untemplated_nag():
    """Before env.tpl exists (or in a tree without it) the old behaviour holds."""
    absent, vaulted, untemplated = oc.declared_key_status(["FEC_API_KEY"], [], [], {})
    assert absent == ["FEC_API_KEY"] and vaulted == [] and untemplated == []


def test_registry_carries_both_new_checks():
    names = [n for n, _ in oc.CHECKS]
    assert "git_state" in names and "declared_keys" in names
