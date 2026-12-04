"""The reading legs' page says what the definitions hold. docs/reading_legs.md carries two hand-written tables beside
the files under .claude/agents/: one row per definition with its model, effort and tools, and a ladder of three steps with a
column for each vendor. A table and the file it describes drift apart silently, so each row is read against its file. The
page also owes an address and a read date for each vendor's model names, and a plain line on what has not run. Nothing here
needs a model or a key."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "reading_legs.md"
AGENTS_DIR = ROOT / ".claude" / "agents"
CHECKER = ROOT / "tools" / "loops" / "leg_report.py"
STEPS = ("Locate", "Read", "Judge")
# The Read step has no definition: a reading leg is a general sub-agent whose brief carries the contract.
STEP_OF = {"wt-locator": "Locate"}
# the vendor's column in the ladder, and the host its model names were read on
VENDORS = {"Anthropic": "platform.claude.com", "OpenAI": "developers.openai.com"}
DATE = r"20\d\d-\d\d-\d\d"


def page():
    return PAGE.read_text(encoding="utf-8")


def frontmatter(text):
    block = re.match(r"^---\n(.*?)\n---\n", text, re.S).group(1)
    return {k.strip(): v.strip() for k, v in (line.split(":", 1) for line in block.splitlines() if line.strip())}


def definitions(folder=AGENTS_DIR):
    return {p.stem: frontmatter(p.read_text(encoding="utf-8")) for p in sorted(Path(folder).glob("*.md"))}


def tables(text):
    """Every markdown table as a list of rows, each row a dict keyed by the header's cells."""
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1]):
            header = [c.strip() for c in lines[i].strip("|").split("|")]
            rows, i = [], i + 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(dict(zip(header, (c.strip() for c in lines[i].strip("|").split("|")))))
                i += 1
            out.append(rows)
        else:
            i += 1
    return out


def table_with(text, column):
    found = [t for t in tables(text) if t and column in t[0]]
    assert len(found) == 1, "the page should hold one table with a %s column, and holds %d" % (column, len(found))
    return found[0]


def bare(cell):
    return cell.replace("`", "").strip()


def definition_mismatches(text, defs):
    """What the page's table of definitions says that a definition's own file does not."""
    rows = {bare(r["File"]): r for r in table_with(text, "File")}
    out = ["%s is on the page or under .claude/agents/, and not both" % name
           for name in sorted(set(rows) ^ {".claude/agents/%s.md" % n for n in defs})]
    for name, front in sorted(defs.items()):
        row = rows.get(".claude/agents/%s.md" % name)
        if row is None:
            continue
        for column, key in (("Model", "model"), ("Effort", "effort"), ("Tools", "tools")):
            if bare(row[column]) != front[key]:
                out.append("%s: the page says %s %s and the file says %s" % (name, key, bare(row[column]), front[key]))
        if row["Step"] != STEP_OF.get(name):
            out.append("%s: the page puts it at %s" % (name, row["Step"]))
    return out


def ladder(text):
    return {r["Step"]: r for r in table_with(text, "Anthropic")}


def ladder_mismatches(text, defs):
    """Where the ladder disagrees with the definitions: a step or a vendor that is missing, a pinned step whose Anthropic
    cell does not name the definition's model, and a definition pinned to a model of the Judge step, which no leg takes."""
    steps = ladder(text)
    out = ["the ladder has no %s step" % s for s in STEPS if s not in steps]
    out += ["the ladder has no %s column" % v for v in VENDORS if steps and v not in next(iter(steps.values()))]
    if out:
        return out
    for name, front in sorted(defs.items()):
        step = STEP_OF.get(name)
        if step and front["model"].lower() not in steps[step]["Anthropic"].lower():
            out.append("%s runs on %s and the %s step names %s" % (name, front["model"], step, steps[step]["Anthropic"]))
        if front["model"].lower() in steps["Judge"]["Anthropic"].lower():
            out.append("%s is pinned to a model of the Judge step" % name)
    return out


def unsourced_vendors(text):
    """The vendors whose model names carry no address on the vendor's own host, in a list that a dated line opens."""
    blocks = [b for b in re.split(r"\n\s*\n", text) if b.strip()]
    out = []
    for vendor, host in VENDORS.items():
        entry = re.compile(r"^- %s: <https://%s/[^>\s]+>$" % (vendor, re.escape(host)), re.M)
        if not any(entry.search(b) and i and re.search(r"\bread\b[^\n]*%s" % DATE, blocks[i - 1])
                   for i, b in enumerate(blocks)):
            out.append(vendor)
    return out


def test_the_page_lists_each_definition_with_what_its_file_holds():
    defs = definitions()
    assert sorted(defs) == sorted(STEP_OF)
    assert definition_mismatches(page(), defs) == []


def test_the_ladder_has_three_steps_and_agrees_with_the_definitions():
    assert list(ladder(page())) == list(STEPS)
    assert ladder_mismatches(page(), definitions()) == []


def test_the_read_step_names_its_route_and_no_definition():
    """The page says how a reading leg is called now that no definition holds the Read step."""
    text = " ".join(page().split())
    assert "No definition holds the Read step" in text and "`leg_report.py contract`" in text
    assert not (AGENTS_DIR / "wt-reader.md").exists()


def test_the_judge_step_stays_in_the_session():
    assert "stays in the session" in ladder(page())["Judge"]["What proves it right"]


def test_each_vendors_model_names_carry_an_address_and_the_date_read():
    assert unsourced_vendors(page()) == []


def test_the_page_says_no_leg_has_run_on_an_openai_model():
    """The OpenAI column is a placing by list order. The page says so until a leg has run there."""
    assert "No leg has run on an OpenAI model" in " ".join(page().split())


def test_the_page_names_only_verbs_the_checker_has():
    verbs = set(re.findall(r"leg_report\.py (\w+)", page()))
    source = CHECKER.read_text(encoding="utf-8")
    assert verbs and [v for v in sorted(verbs) if 'add_parser("%s"' % v not in source] == []


def test_both_lane_files_point_at_the_page():
    for name in ("CLAUDE.md", "AGENTS.md"):
        assert "`docs/reading_legs.md`" in (ROOT / name).read_text(encoding="utf-8"), name
