"""The project bundle (tools/project_bundle.py): the instruction-only skills as one ZIP a reader adds to a ChatGPT or
Claude project with no terminal. It holds the listed skills, one project file each with the files it reads inside it,
the guide, the instructions to paste, and the licence files. Nothing in it runs code, opens a path only a clone has,
or reaches a hook, a workflow, an MCP configuration, a key or a .env file, and two builds of one commit give the same
bytes."""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pb = _load("lt_project_bundle", "tools/project_bundle.py")
dp = pb.dp   # the packager as the bundle loaded it, so its PackageError is the one the bundle raises

LIST = (ROOT / "tools" / "directory_skills.txt").read_text(encoding="utf-8")
SKILLS = dp.read_skill_list(LIST)
NOTES = pb.read_notes(LIST)
GUIDE = (ROOT / "docs" / "project.md").read_text(encoding="utf-8")
VERSION = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
HAS_GIT = shutil.which("git") is not None and (ROOT / ".git").exists()
TOP = "latentrace-%s-project/" % VERSION
# Vendor limits, read from each vendor's help pages on 2026-11-29 and quoted in docs/project.md.
CHATGPT_FREE_FILES = 5          # help.openai.com/en/articles/10169521: "Free: 5 files per project"
CLAUDE_FILE_BYTES = 30 * 2**20  # support.claude.com/en/articles/8241126: "File size: 30MB per file"
INSTRUCTIONS_CHARS = 1500       # the smallest instruction cap OpenAI publishes, for custom instructions on Free


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if not HAS_GIT:
        pytest.skip("the build reads a commit, so it needs a git checkout of this repository")
    out = tmp_path_factory.mktemp("bundle")
    first = pb.build(dp.Source(ROOT), SKILLS, NOTES, out / "one.zip")
    second = pb.build(dp.Source(ROOT), SKILLS, NOTES, out / "two.zip")
    with zipfile.ZipFile(out / "one.zip") as zf:
        files = {i.filename: zf.read(i) for i in zf.infolist()}
        infos = zf.infolist()
    return out / "one.zip", first, second, files, infos


def test_every_listed_skill_has_a_project_note_and_no_note_names_an_unlisted_skill():
    assert sorted(NOTES) == sorted(s[0] for s in SKILLS)
    assert all(len(n) > 40 for n in NOTES.values())


def test_a_script_a_skill_names_in_passing_is_called_optional_in_its_note():
    for name, _, _, aside in SKILLS:
        script = re.search(r"\b(?:tools|wt)/[\w./-]+\.py\b", aside or "")
        if script:
            note = NOTES[name]
            assert script.group(0) in note and "optional" in note and "full toolkit" in note, name


def test_two_builds_of_one_commit_are_byte_identical(built):
    zpath, (sha1, paths1), (sha2, paths2), _, _ = built
    assert sha1 == sha2 and paths1 == paths2
    assert hashlib.sha256(zpath.read_bytes()).hexdigest() == sha1


def test_the_bundle_holds_exactly_the_listed_skills_the_guide_and_the_licences(built):
    files, infos = built[3], built[4]
    names = list(files)
    assert names == sorted(names) and all(n.startswith(TOP) for n in names)
    project = sorted(n[len(TOP):] for n in names if n.startswith(TOP + "project-files/"))
    assert project == sorted("project-files/%s.txt" % s[0] for s in SKILLS)
    rest = sorted(n[len(TOP):] for n in names if not n.startswith(TOP + "project-files/"))
    licences = sorted(["licence/" + p for p in dp.LICENCE_FILES]
                      + ["licence/" + p.relative_to(ROOT).as_posix() for p in (ROOT / "LICENSES").rglob("*")
                         if p.is_file()])
    assert rest == sorted(["START-HERE.txt", "instructions.txt"] + licences)
    assert files[TOP + "START-HERE.txt"].decode("utf-8") == GUIDE
    assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in infos)


def test_the_bundle_carries_nothing_that_runs_or_holds_a_secret(built):
    files = built[3]
    for name in files:
        rel = name[len(TOP):]
        assert not any(r.search(rel) for r in dp.REFUSED), name
        for word in ("hooks/", ".claude-plugin", ".mcp.json", "marketplace.json", ".github/", "workflows", ".env",
                     "/evals/", "AGENTS.md", "CLAUDE.md"):
            assert word not in rel, (name, word)
    for name, data in files.items():
        if name.endswith(".txt") and "/licence/" not in name:
            text = data.decode("utf-8")
            assert "mcpServers" not in text and "BEGIN PRIVATE KEY" not in text, name


def test_each_skill_file_holds_its_skill_and_every_file_it_reads(built):
    files = built[3]
    for name, _, reads, _ in SKILLS:
        text = files[TOP + "project-files/%s.txt" % name].decode("utf-8")
        skill = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        body = skill.split("\n---\n", 1)[1] if skill.startswith("---\n") else skill
        assert body.strip() in text, name
        assert text.startswith(skill.split("\n---\n", 1)[0]), name   # the description stays on top
        for path in reads + [p.relative_to(ROOT).as_posix() for p in (ROOT / "skills" / name).rglob("*")
                             if p.is_file() and "evals" not in p.parts and p.name != "SKILL.md"]:
            assert pb.begin_marker(path) in text, (name, path)
            assert (ROOT / path).read_text(encoding="utf-8").strip() in text, (name, path)
        assert NOTES[name] in text, name


def test_no_skill_file_runs_code_or_opens_a_path_only_a_clone_has(built):
    """A project runs nothing and has no folders. A local command a skill names must be its one allowed aside, which
    its note calls optional; a path must be a section of the same file or be named in its note."""
    files = built[3]
    for name, _, _, aside in SKILLS:
        text = files[TOP + "project-files/%s.txt" % name].decode("utf-8")
        assert dp.local_commands(pb.skill_text(text), aside) == [], name
        assert pb.clone_paths(text, name) == [], name
        if dp.local_commands(pb.data_text(text)):   # a catalogue row that names a driver
            assert "full toolkit" in NOTES[name], name


def test_the_check_catches_a_path_the_note_does_not_cover():
    text = "Open `docs/codex.md`, then `tools/x.py`.\n" + pb.begin_marker("docs/sources/Data_Catalogue.md")
    assert pb.clone_paths(text, "lt-x", note="") == ["docs/codex.md", "tools/x.py"]
    assert pb.clone_paths(text, "lt-x", note="skip docs/codex.md and tools/x.py") == []


def test_the_bundle_fits_each_vendor_s_limits(built):
    files = built[3]
    project = [d for n, d in files.items() if n.startswith(TOP + "project-files/")]
    assert len(project) <= CHATGPT_FREE_FILES
    assert all(len(d) <= CLAUDE_FILE_BYTES for d in project)
    assert all(len(d) < 2**20 for d in project)      # the guide says "each a text file under 1 MB"
    instructions = files[TOP + "instructions.txt"].decode("utf-8")
    assert len(instructions) <= INSTRUCTIONS_CHARS
    assert "which is {:,} characters long".format(len(instructions)) in GUIDE
    assert instructions.strip() == pb.instructions_from(GUIDE).strip()


def test_the_instructions_name_every_project_file():
    instructions = pb.instructions_from(GUIDE)
    for name, _, _, _ in SKILLS:
        assert "%s.txt" % name in instructions, name


def test_the_guide_quotes_each_vendor_page_with_its_address_and_date():
    for url in ("https://help.openai.com/en/articles/10169521-projects-in-chatgpt",
                "https://help.openai.com/en/articles/8555545-uploading-files-and-audio-to-chatgpt",
                "https://support.claude.com/en/articles/9519177-how-can-i-create-and-manage-projects",
                "https://support.claude.com/en/articles/8241126-uploading-files-to-claude",
                "https://help.openai.com/en/articles/8096356-custom-instructions-for-chatgpt"):
        assert url in GUIDE, url
    assert "29 November 2026" in GUIDE
    for quote in ("Free: 5 files per project", "only 10 files can be uploaded at the same time",
                  "Free users are limited to 3 file uploads per day", "30MB per file",
                  "Free and Go users can save up to 1,500 characters in custom instructions."):
        assert quote in " ".join(GUIDE.split()), quote


def test_the_guide_s_first_question_has_a_known_answer():
    assert "Where can I look up a legal entity identifier?" in GUIDE and "CORP-03" in GUIDE
    catalogue = (ROOT / "docs" / "sources" / "Data_Catalogue.md").read_text(encoding="utf-8")
    assert re.search(r"^\| CORP-03 \| \[GLEIF\]", catalogue, re.M)


def test_the_guide_names_the_download_the_build_writes():
    assert pb.bundle_name("X") == "latentrace-X-project.zip"
    assert "latentrace-<version>-project.zip" in GUIDE


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Latent Trace", "-c", "user.email=info@latentrace.org",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("body, note, reads", [
    ("Run `py -3.13 tools/x.py` first.", "a note long enough to pass the length check, and no more", ""),
    ("Open `docs/codex.md` before you answer.", "a note long enough to pass the length check, and no more", ""),
    ("Text only.", "", ""),
    ("Text only.", "a note long enough to pass the length check, and no more", "hooks/hooks.json"),
])
def test_the_build_refuses_a_command_an_uncovered_path_a_missing_note_or_a_hook(tmp_path, body, note, reads):
    listing = "lt-x | %s | %s |\n" % ("B" if reads else "T", reads)
    if note:
        listing += "@project lt-x | %s\n" % note
    files = {"skills/lt-x/SKILL.md": "---\nname: lt-x\ndescription: d\n---\n\n" + body + "\n",
             "tools/directory_skills.txt": listing, "docs/project.md": "```text\nUse lt-x.txt.\n```\n",
             ".claude-plugin/plugin.json": json.dumps({"name": "x", "version": "0.0.1"}),
             "LICENSE": "a", "LICENSE-docs": "b", "NOTICE": "c", "REUSE.toml": "version = 1\n",
             "hooks/hooks.json": "{}"}
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "fixture")
    source = dp.Source(tmp_path)
    text = source.read("tools/directory_skills.txt").decode("utf-8")
    with pytest.raises(dp.PackageError):
        pb.build(source, dp.read_skill_list(text), pb.read_notes(text), tmp_path / "out.zip")
