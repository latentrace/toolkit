"""The skills a plugin user's agent reads. A plugin routes work by a skill's name and description, so each directory's
name equals its frontmatter name, every name starts lt-, and no description names a surface this tree does not have. The
method's rule on bot detection holds in every skill: a route that gets a machine past a site's bot check does not ship.
"""
import csv
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
PREFIX = "lt-"
PRIVATE_SURFACE = re.compile(
    r"docs/tasks\.md|Director_Todo|COWORK|Cowork|Remote Control|work board|\bboards?\b|\blanes?\b|terminal-side|"
    r"keyboard|Open_Loops|\bJKR\b"
)
BOT_ROUTE = re.compile(r"bot[- ]wall|hard[- ]host|captcha[- ]solv|solves? the captcha|residential prox|anti[- ]?bot", re.IGNORECASE)
# The worked examples use one fictional case. A name from its cast reads as a real party unless the file says where it comes from.
CASE_PATH = "demo/CASE.md"
CAST = ("Lindqvist", "Okafor", "Ixworth", "Aldergrove", "Skerrowmere", "Quillmere", "Ashgrove Kiln", "Harrow Mills", "Merrowgate",
        "Dunmore Quay", "Harbor Street", "Northmarch")


def frontmatter(text):
    """The name and description fields of a skill's frontmatter, read as lines: the description is one line in this
    form, and no YAML library is a dependency of the toolkit."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return {}
    out = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        key, sep, value = line.partition(":")
        if sep and key in ("name", "description"):
            out[key] = value.strip().strip('"')
    return {}


def skill_files(root=SKILLS):
    return sorted(root.glob("*/SKILL.md"))


def names_differ(root=SKILLS):
    return ["%s names itself %s" % (f.parent.name, frontmatter(f.read_text(encoding="utf-8")).get("name"))
            for f in skill_files(root) if frontmatter(f.read_text(encoding="utf-8")).get("name") != f.parent.name]


def names_without_prefix(root=SKILLS):
    return [f.parent.name for f in skill_files(root) if not f.parent.name.startswith(PREFIX)]


def descriptions_naming_a_surface(root=SKILLS):
    found = []
    for f in skill_files(root):
        m = PRIVATE_SURFACE.search(frontmatter(f.read_text(encoding="utf-8")).get("description", ""))
        if m:
            found.append("%s: %s" % (f.parent.name, m.group(0)))
    return found


def lines_naming_a_bot_route(root=SKILLS):
    found = []
    for f in sorted(p for p in root.rglob("*.md") if p.is_file()):
        for n, line in enumerate(f.read_text(encoding="utf-8").split("\n"), 1):
            if BOT_ROUTE.search(line):
                found.append("%s:%d" % (f.relative_to(root).as_posix(), n))
    return found


def files_naming_the_cast_without_the_case(root=SKILLS):
    found = []
    for f in sorted(p for p in root.rglob("*.md") if p.is_file()):
        text = f.read_text(encoding="utf-8")
        if CASE_PATH not in text and any(name in text for name in CAST):
            found.append(f.relative_to(root).as_posix())
    return found


def test_there_are_skills_to_read():
    assert skill_files(), "no skills/*/SKILL.md in this tree"


def test_each_skill_directory_equals_its_frontmatter_name():
    assert names_differ() == []


def test_every_skill_name_starts_lt():
    assert names_without_prefix() == []


def test_every_skill_has_a_description():
    assert [f.parent.name for f in skill_files() if not frontmatter(f.read_text(encoding="utf-8")).get("description")] == []


def test_no_description_names_a_surface_this_tree_lacks():
    assert descriptions_naming_a_surface() == []


def test_no_skill_names_a_route_past_a_bot_check():
    assert lines_naming_a_bot_route() == []


def test_a_file_naming_the_fictional_cast_points_at_the_case():
    assert files_naming_the_cast_without_the_case() == []


# What a plugin user's session loads. The two manifests carry one list of skill folders: Claude Code loads the folders
# the marketplace entry lists, and Codex loads the ones plugin.json lists (Claude Code 2.1.310 and Codex 0.160.0, each
# tried with one list, the other and both). The skills below serve work on this repository itself, so they stay in
# skills/ for a contributor to read and neither list names them. A new skill goes in both lists or in this tuple.
REPOSITORY_SKILLS = ("lt-deck", "lt-machine-setup", "lt-session-wrap", "lt-terminal-jobs")
MANIFESTS = ROOT / ".claude-plugin"
LISTED = "./skills/"


def listing_faults(names, plugin, marketplace, repository=REPOSITORY_SKILLS):
    """Why the manifests do not list the core skills and those alone, as lines. names is every skill folder."""
    in_plugin = plugin.get("skills") or []
    in_market = ((marketplace.get("plugins") or [{}])[0]).get("skills") or []
    found = []
    if in_plugin != in_market:
        found.append("plugin.json and marketplace.json list different skills")
    listed = set()
    for path in in_plugin:
        name = path[len(LISTED):] if path.startswith(LISTED) else ""
        if not name or "/" in name:
            found.append("%s is not a folder under %s" % (path, LISTED))
        elif name not in names:
            found.append("%s is listed and has no folder" % name)
        elif name in repository:
            found.append("%s is a repository skill and is listed" % name)
        listed.add(name)
    found += ["%s is in neither list" % n for n in sorted(set(names) - listed - set(repository))]
    found += ["%s is named a repository skill and has no folder" % n for n in sorted(set(repository) - set(names))]
    return found


# A plugin installed without this repository's marketplace entry (a plugin directory, or --plugin-dir) is read by its
# folder: Claude Code 2.1.310 then scans skills/ whatever plugin.json lists, and loads all of them. This frontmatter line
# keeps a repository skill's description out of that session too; the user can still run the skill by name. Tried on
# 2026-11-24 with /context in a session started on the folder: 21 skills without the line, 16 with it on the five.
ON_REQUEST = "disable-model-invocation: true"


def on_request(text):
    """True when the skill's frontmatter says only the user starts it."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            return False
        if line.strip() == ON_REQUEST:
            return True
    return False


def flag_faults(root=SKILLS, repository=REPOSITORY_SKILLS):
    """The skills whose frontmatter line disagrees with their set, as lines."""
    found = []
    for f in skill_files(root):
        flagged = on_request(f.read_text(encoding="utf-8"))
        if f.parent.name in repository and not flagged:
            found.append("%s is a repository skill without the line %s" % (f.parent.name, ON_REQUEST))
        if f.parent.name not in repository and flagged:
            found.append("%s is a core skill and carries the line %s" % (f.parent.name, ON_REQUEST))
    return found


def test_a_repository_skill_starts_only_when_the_user_names_it():
    assert flag_faults() == []


def test_the_plugin_lists_the_core_skills_and_no_repository_skill():
    if not (MANIFESTS / "plugin.json").exists():
        pytest.skip("the plugin's manifests are not in this tree")
    plugin = json.loads((MANIFESTS / "plugin.json").read_text(encoding="utf-8"))
    marketplace = json.loads((MANIFESTS / "marketplace.json").read_text(encoding="utf-8"))
    assert listing_faults([f.parent.name for f in skill_files()], plugin, marketplace) == []


# The evals. A check that a reply cannot fail proves nothing, so each scenario carries a reply that passes and one that breaks
# its rule, and the prompt echoed back must fail. The ledger's rows are synthetic and never read as a run of today's text.
EVAL_TOOL = ROOT / "tools" / "skill_evals.py"
LEDGER = ROOT / "inputs" / "skill_impact.csv"
EVAL_SKILLS = ("lt-catalogue", "lt-deck", "lt-editorial-judge", "lt-entity-resolution", "lt-graph-mutation", "lt-hydration-kickoff",
               "lt-investigation-scoping", "lt-registry-kit", "lt-research-triage", "lt-terminal-jobs")
LEDGER_ROWS = 10
# The entity-resolution skill prints its verdicts on these pairs, so a scenario on one scores recall of its text.
PRINTED_PAIRS = ("Merrowgate Marine", "Ashgrove Kiln Investors", "HARROW MILLS CORP /DE/")


def eval_tool():
    if not EVAL_TOOL.exists():
        pytest.skip("tools/skill_evals.py is not in this tree")
    spec = importlib.util.spec_from_file_location("skill_evals_public", EVAL_TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def eval_files(root=SKILLS):
    return sorted(root.glob("*/evals/evals.json"))


def scenario_faults(data, tool):
    """Why one evals file cannot be trusted as a gate, as lines. Empty means every scenario can go red and go green."""
    found = []
    for s in data["scenarios"]:
        probes = s.get("probes") or {}
        if not probes.get("pass") or not probes.get("fail"):
            found.append("%s: needs a pass probe and a fail probe" % s["id"])
        found += ["%s: %s" % (s["id"], line) for line in tool.probe_failures(s)]
        if not tool.check_reply(s, s["prompt"]):
            found.append("%s: its own prompt passes every check" % s["id"])
    return found


def test_the_skills_with_evals_are_the_ones_listed():
    eval_tool()
    assert tuple(f.parent.parent.name for f in eval_files()) == EVAL_SKILLS


def test_each_evals_file_names_its_skill_and_the_case():
    for f in eval_files():
        data = json.loads(f.read_text(encoding="utf-8"))
        assert data["skill"] == f.parent.parent.name
        assert CASE_PATH in data["note"], f


def test_every_scenario_can_go_red_and_green():
    tool = eval_tool()
    assert [line for f in eval_files() for line in scenario_faults(tool.load(f), tool)] == []


def test_no_scenario_reads_an_answer_key():
    tool = eval_tool()

    def header(rel):
        return tool.csv_header(ROOT / rel)

    assert [hit for f in eval_files() for hit in tool.answer_key_leaks(tool.load(f), header)] == []


def test_no_entity_resolution_scenario_sits_on_a_pair_the_skill_prints():
    tool = eval_tool()
    data = tool.load(SKILLS / "lt-entity-resolution" / "evals" / "evals.json")
    assert [s["id"] for s in data["scenarios"] if any(p in s["prompt"] for p in PRINTED_PAIRS)] == []


def test_the_ledger_is_ten_synthetic_rows_and_none_reads_as_a_run_of_todays_text():
    tool = eval_tool()
    with open(LEDGER, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    assert reader.fieldnames == tool.IMPACT_HEADER
    assert len(rows) == LEDGER_ROWS
    assert [r["skill"] for r in rows if r["skill"] not in EVAL_SKILLS] == []
    assert [r for r in rows if r["verdict"] not in tool.VERDICTS or r["decision"] not in tool.DECISIONS] == []
    assert [r["skill"] for r in rows if not r["note"].startswith("Synthetic row")] == []
    for name in EVAL_SKILLS:
        text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
        assert tool.skill_sha(text) not in tool.measured_shas(rows, name), name
