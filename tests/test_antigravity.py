"""Google Antigravity, held on the files. A clone opened in Antigravity registers the skills .agents/skills.json lists,
so that list holds the plugin manifest's 16 names in the manifest's order and the four that serve work on this
repository stay out of both. docs/antigravity.md keeps docs/codex.md's sections, and the README points to it.

Installed as a plugin, Antigravity reads .antigravity-plugin/plugin.json and loads every folder under skills/ that holds
a SKILL.md. The manifest cannot narrow that set (its `skills` key adds folders), so these tests hold what loads: the
Claude manifest's 16, and the four, each of which runs only when invoked by name. Nothing here needs Antigravity, a
model or a key."""
import fnmatch
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISCOVERY = ROOT / ".agents" / "skills.json"
PAGE = ROOT / "docs" / "antigravity.md"
CODEX_PAGE = ROOT / "docs" / "codex.md"
README = ROOT / "README.md"
AG_MANIFEST = ROOT / ".antigravity-plugin" / "plugin.json"
CLAUDE_MANIFEST = ROOT / ".claude-plugin" / "plugin.json"

# The properties of Antigravity's served manifest schema, https://antigravity.google/schemas/v1/plugin.json, read
# 2026-12-02. The schema sets additionalProperties to false, and a key outside these is ignored and reported.
AG_PROPERTIES = (
    "$schema", "name", "displayName", "display_name", "description", "version", "disabled", "logo",
    "suggestedPrompts", "suggested_prompts", "skills", "author", "homepage", "repository", "license", "keywords",
    "extensions", "source", "sourcePath", "source_path",
)
# The served schema and the build-plugins page print different patterns for `name`; the manifest meets both.
AG_NAME_PATTERNS = (r"^[a-zA-Z0-9_-]+$", r"^[a-z0-9]+(-[a-z0-9]+)*$")
SHARED_FIELDS = ("name", "displayName", "version", "author", "homepage", "repository", "license")
# The four skills that serve work on this repository. They ship, and run only when invoked by name.
BY_NAME_ONLY = ("lt-deck", "lt-machine-setup", "lt-session-wrap", "lt-terminal-jobs")
FLAG_LINE = "disable-model-invocation: true"
# Components Antigravity loads from a plugin's root besides skills/. The plugin ships none of them.
OTHER_COMPONENTS = ("hooks.json", "mcp_config.json", "rules", "agents")


def ag_manifest():
    return json.loads(AG_MANIFEST.read_text(encoding="utf-8"))


def claude_manifest():
    return json.loads(CLAUDE_MANIFEST.read_text(encoding="utf-8"))


def frontmatter(skill_md):
    """The lines between a SKILL.md's two opening `---` fences."""
    lines = Path(skill_md).read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines))
    return [line.strip() for line in lines[1:end]]


def shipped_skills(root=ROOT):
    """Each folder under skills/ that holds a SKILL.md, the set a native plugin loads, with whether it is flagged."""
    return {p.parent.name: FLAG_LINE in frontmatter(p) for p in sorted((Path(root) / "skills").glob("*/SKILL.md"))}


def loaded_set_faults(shipped, loaded, by_name_only=BY_NAME_ONLY):
    """What stands between the folders a plugin loads and the 16 plus the four, each of the four flagged and none of
    the 16."""
    out = ["loads, but is neither one of the 16 nor one of the four: %s" % n
           for n in sorted(shipped) if n not in loaded and n not in by_name_only]
    out += ["missing: %s" % n for n in list(loaded) + list(by_name_only) if n not in shipped]
    out += ["runs by description, so it should not carry the flag: %s" % n for n in loaded if shipped.get(n)]
    out += ["runs only by name, so it should carry the flag: %s" % n
            for n in by_name_only if n in shipped and not shipped[n]]
    return out


def manifest_faults(manifest, claude):
    """What in the Antigravity manifest departs from the rules these tests hold."""
    out = ["not a property of the schema: %s" % k for k in manifest if k not in AG_PROPERTIES]
    out += ["name fails %s" % pat for pat in AG_NAME_PATTERNS if not re.match(pat, str(manifest.get("name", "")))]
    out += ["differs from the Claude manifest: %s" % k for k in SHARED_FIELDS if manifest.get(k) != claude.get(k)]
    if "skills" in manifest:
        out.append("carries a skills key, which adds folders and cannot narrow what loads")
    description = manifest.get("description", "")
    if "gate" in description or "guard" in description:
        out.append("the description names a guardrail, and a native plugin loads no hook")
    if not claude.get("description", "").startswith(description.rstrip(".")):
        out.append("the description is not the Claude manifest's, cut")
    return out


def discovery():
    return json.loads(DISCOVERY.read_text(encoding="utf-8"))


def loaded_names():
    """The skills the Claude Code plugin loads, by folder name."""
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return [Path(p).name for p in plugin["skills"]]


def listed_names(found=None):
    entries = (found if found is not None else discovery())["entries"]
    return [name for entry in entries if entry["path"] == "skills" for name in entry["include_only"]]


def drift(listed, loaded):
    """What stands between the two lists: a name one holds and the other lacks, or the same names in another order."""
    out = ["not listed: %s" % n for n in loaded if n not in listed]
    out += ["not loaded by the plugin: %s" % n for n in listed if n not in loaded]
    if not out and listed != loaded:
        out.append("the same names in another order")
    return out


def page():
    return PAGE.read_text(encoding="utf-8")


def headings(path):
    return re.findall(r"(?m)^## (.+)$", path.read_text(encoding="utf-8"))


def licence_of(path):
    found = None
    for entry in tomllib.loads((ROOT / "REUSE.toml").read_text(encoding="utf-8"))["annotations"]:
        globs = entry["path"] if isinstance(entry["path"], list) else [entry["path"]]
        if any(fnmatch.fnmatchcase(path, g) for g in globs):
            found = entry["SPDX-License-Identifier"]
    return found


def test_the_discovery_file_lists_the_plugins_skills_in_its_order():
    assert drift(listed_names(), loaded_names()) == []


def test_the_discovery_file_has_one_entry_for_the_skills_folder():
    assert [entry["path"] for entry in discovery()["entries"]] == ["skills"]


def test_each_listed_skill_ships():
    assert [n for n in listed_names() if not (ROOT / "skills" / n / "SKILL.md").is_file()] == []


def test_a_list_with_one_name_cut_or_two_swapped_is_caught():
    """A check that counted the names, or compared them as sets, would pass both of these."""
    loaded = loaded_names()
    assert drift(loaded[:-1], loaded) == ["not listed: %s" % loaded[-1]]
    swapped = [loaded[1], loaded[0]] + loaded[2:]
    assert drift(swapped, loaded) == ["the same names in another order"]


def test_the_guide_keeps_the_codex_guides_sections_in_order():
    assert headings(PAGE) == headings(CODEX_PAGE)


def test_the_guide_names_the_file_the_count_and_the_guardrails():
    text = " ".join(page().split())
    assert "`.agents/skills.json`" in text and "`AGENTS.md`" in text
    assert "%d skills" % len(loaded_names()) in text
    assert "guardrails" in text and "treat the guardrails as off" in text


# The `agy` commands the plugin route's run used on the toolkit, 2026-12-03. The guide's command blocks may give these
# and no other: a command that has not run on the toolkit stays in prose, if anywhere.
AGY_LINES_THAT_RAN = ("agy plugin validate toolkit", "agy plugin install toolkit")


def agy_lines(text):
    blocks = re.findall(r"```[a-z]*\n(.*?)```", text, re.S)
    return [line.strip() for b in blocks for line in b.splitlines() if line.strip().startswith("agy")]


def test_the_guide_gives_only_the_agy_commands_that_ran():
    assert [line for line in agy_lines(page()) if line not in AGY_LINES_THAT_RAN] == []
    assert sorted(set(agy_lines(page()))) == sorted(AGY_LINES_THAT_RAN)


def test_the_guide_offers_no_import_route_in_a_command():
    """`agy plugin import claude` would turn the hooks into checks that let every command through."""
    assert [line for line in agy_lines(page()) if "import" in line] == []


def test_agents_md_points_an_antigravity_session_at_the_guide():
    """Antigravity loads AGENTS.md as the workspace's rule, so the rule names the page that says how it loads skills."""
    assert "`docs/antigravity.md`" in (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_the_readme_points_to_the_guide_beside_the_codex_guide():
    text = README.read_text(encoding="utf-8")
    assert "](docs/antigravity.md)" in text
    tree = text.split("### Project tree")[1].split("```")[1]
    assert "  antigravity.md" in tree.splitlines()


def test_the_new_files_read_the_licence_the_rule_gives_them():
    assert licence_of(".agents/skills.json") == "Apache-2.0"
    assert licence_of("docs/antigravity.md") == "CC-BY-4.0"


def test_the_antigravity_manifest_holds_the_schemas_keys_and_the_claude_manifests_fields():
    assert manifest_faults(ag_manifest(), claude_manifest()) == []


def test_the_antigravity_manifest_names_no_skills():
    """Antigravity finds a plugin's skills by folder. A `skills` key would add folders, and a copy of the Claude
    manifest's 16 paths would read as a narrowing it is not."""
    assert "skills" not in ag_manifest()


def test_a_plugin_install_loads_the_16_and_the_five_by_name_only():
    assert loaded_set_faults(shipped_skills(), loaded_names()) == []


def test_the_plugin_loads_no_hook_server_rule_or_agent():
    """A later change that makes the plugin load one of these changes this test on purpose."""
    assert [c for c in OTHER_COMPONENTS if (ROOT / c).exists()] == []


def test_the_manifests_logo_ships():
    logo = ag_manifest().get("logo")
    assert logo and (ROOT / logo).is_file()


def test_the_antigravity_manifest_reads_the_licence_the_rule_gives_it():
    assert licence_of(".antigravity-plugin/plugin.json") == "Apache-2.0"
