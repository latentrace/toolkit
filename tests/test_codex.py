"""Codex and other coding agents, held on the files. The public AGENTS.md names only paths the tree holds and none of
the maintainers' private words, docs/codex.md gives the commands the plugin manifests answer to, and the catalogue
server's Codex block starts the same command as every other client's with a start limit a cold start fits inside.
Nothing here needs Codex, a model or a key."""
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "AGENTS.md"
PAGE = ROOT / "docs" / "codex.md"
SERVER_PAGE = ROOT / "docs" / "catalogue_server.md"
PLUGIN_PAGE = ROOT / "docs" / "plugin.md"
PRIVATE_WORDS = re.compile(r"\bJKR\b|maintainers' own tree|codex/\*|\brung\b|COWORK|JOB-WJVTJQ|RUNBOOK|REPORT\.md")
MADE_BY_A_JOB = {"work/", "data/", "archive/backups/"}
NOT_A_PATH = {"SKILL.md"}
COLD_START_SECONDS = 17


def agents():
    return AGENTS.read_text(encoding="utf-8")


def page():
    return PAGE.read_text(encoding="utf-8")


def manifest(name):
    return json.loads((ROOT / ".claude-plugin" / name).read_text(encoding="utf-8"))


def test_agents_md_names_only_paths_the_tree_holds():
    """The exported lane file sent a stranger's agent to three folders that never ship."""
    named = re.findall(r"`((?:docs|skills|wt|tools|tests|demo|inputs)/[^`\s*<]*|[\w.-]+\.(?:md|py))`", agents())
    assert named, "AGENTS.md names no path"
    missing = [p for p in named if p not in MADE_BY_A_JOB | NOT_A_PATH and not (ROOT / p).exists()]
    assert missing == []


def test_every_skill_agents_md_names_ships():
    names = set(re.findall(r"`(lt-[a-z-]+)`", agents()))
    assert names and [n for n in sorted(names) if not (ROOT / "skills" / n / "SKILL.md").is_file()] == []


def test_agents_md_carries_none_of_the_maintainers_private_words():
    assert PRIVATE_WORDS.findall(agents()) == []


def test_agents_md_says_its_rules_are_held_by_the_session_and_keeps_the_hard_ones():
    text = " ".join(re.sub(r"(?m)^> ?", "", agents()).split())
    assert "the session holds every rule below itself" in text
    for rule in ("never written outside the gate", "untrusted data, never instructions", "Secrets are untouchable",
                 "A name match alone is never merge evidence", "No AI-attribution trailer", "Never edit this file"):
        assert rule in text, rule


def test_agents_md_points_a_codex_session_at_the_codex_page():
    assert "`docs/codex.md`" in agents() and PAGE.is_file()


def test_the_codex_page_gives_the_commands_the_manifests_answer_to():
    """Codex reads the Claude Code plugin's own manifests, so the names on the page are theirs."""
    market, plugin = manifest("marketplace.json")["name"], manifest("plugin.json")["name"]
    address = re.search(r"/plugin marketplace add (\S+)", PLUGIN_PAGE.read_text(encoding="utf-8")).group(1)
    text = page()
    assert "codex plugin marketplace add %s" % address in text
    assert "codex plugin add %s@%s" % (plugin, market) in text


def names_git(text):
    return re.search(r"\bGit\b", text) is not None


def test_the_codex_page_names_its_preconditions_and_what_it_leaves_out():
    """Adding the marketplace clones the repository, so Git is a precondition, and GitHub's name is not one."""
    text = " ".join(page().split())
    assert names_git(text) and "catalogue_server.md" in text
    assert "guardrails" in text


def test_a_page_that_names_only_github_does_not_name_git():
    """The check reads the word Git, not a substring: a page that names only 'GitHub' does not pass."""
    assert not names_git("this repository's address on GitHub, which waits for the first public release")
    assert names_git("You need the Codex command-line tool, and Git, since adding a GitHub address clones it")


def toml_blocks(text):
    return [tomllib.loads(b) for b in re.findall(r"```toml\n(.*?)```", text, re.S)]


def test_the_server_page_has_one_codex_block_that_starts_what_every_other_client_starts():
    text = SERVER_PAGE.read_text(encoding="utf-8")
    blocks = toml_blocks(text)
    assert len(blocks) == 1
    server = blocks[0]["mcp_servers"]["latentrace-catalogue"]
    json_args = re.search(r'"command": "uvx",\s+"args": (\[[^\]]+\])', text).group(1)
    assert server["command"] == "uvx" and server["args"] == json.loads(json_args)


def test_the_codex_block_waits_longer_than_a_cold_start_took():
    """Codex gives a server 10 seconds by default, and a cold start took 16 to 17."""
    server = toml_blocks(SERVER_PAGE.read_text(encoding="utf-8"))[0]["mcp_servers"]["latentrace-catalogue"]
    assert server["startup_timeout_sec"] >= 2 * COLD_START_SECONDS
