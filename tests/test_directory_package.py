"""The package for OpenAI's Plugins Directory (tools/directory_package.py): only the listed skills, none of which runs
local code, no lifecycle hooks or MCP configuration, and the same bytes from two builds of one commit."""
import hashlib
import importlib.util
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lt_directory_package", ROOT / "tools" / "directory_package.py")
dp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dp)

LIST = ROOT / "tools" / "directory_skills.txt"
SKILLS = dp.read_skill_list(LIST.read_text(encoding="utf-8"))
DESCRIPTION = dp.read_description(LIST.read_text(encoding="utf-8"))
HAS_GIT = shutil.which("git") is not None and (ROOT / ".git").exists()


def skill_text(name):
    folder = ROOT / "skills" / name
    return {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*"))
            if p.is_file() and "evals" not in p.parts and p.suffix in (".md", ".txt", ".json", ".csv")}


def test_the_list_names_real_skills_of_class_t_or_b_only():
    names = [s[0] for s in SKILLS]
    assert len(names) == len(set(names))
    for name, cls, _, _ in SKILLS:
        assert cls in ("T", "B"), name
        assert (ROOT / "skills" / name / "SKILL.md").is_file(), name


def test_no_listed_skill_names_a_local_command():
    """An L skill needs the owner's word and OpenAI's partner contact before it goes in, so a listed skill that
    names a local command fails here. The one mention a line allows must still be in the skill, or it is stale."""
    for name, _, _, aside in SKILLS:
        texts = skill_text(name)
        for path, text in texts.items():
            assert dp.local_commands(text, aside) == [], path
        if aside:
            assert any(aside in t for t in texts.values()), (name, aside)


def test_the_check_catches_the_shapes_an_l_skill_uses():
    for line in ("Run `py -3.13 tools/lt.py doctor`.", "python3 -m wt.patterns.registry --show x",
                 "uvx some-server", "`lt run -- x`", "node tools/check_deck.js deck", "pip install x"):
        assert dp.local_commands(line), line
    assert dp.local_commands("A Python node in the graph, read in Git Bash.") == []


def test_a_class_b_skill_names_the_files_it_reads_and_they_exist():
    for name, cls, reads, _ in SKILLS:
        for path in reads:
            assert (ROOT / path).is_file(), (name, path)
            assert any(path in t for t in skill_text(name).values()), (name, path)
        if cls == "T":
            assert reads == [], name


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if not HAS_GIT:
        pytest.skip("the build reads a commit, so it needs a git checkout of this repository")
    out = tmp_path_factory.mktemp("directory")
    source = dp.Source(ROOT)
    first = dp.build(source, SKILLS, out / "one.zip", DESCRIPTION)
    second = dp.build(dp.Source(ROOT), SKILLS, out / "two.zip", DESCRIPTION)
    return out / "one.zip", first, second


def test_two_builds_of_one_commit_are_byte_identical(built):
    zpath, (sha1, paths1), (sha2, paths2) = built
    assert sha1 == sha2 and paths1 == paths2
    assert hashlib.sha256(zpath.read_bytes()).hexdigest() == sha1


def test_the_package_carries_the_listed_skills_and_nothing_openai_refuses(built):
    zpath = built[0]
    with zipfile.ZipFile(zpath) as zf:
        names = zf.namelist()
        manifest = json.loads(zf.read(".claude-plugin/plugin.json").decode("utf-8"))
        infos = zf.infolist()
    assert names == sorted(names)
    assert not any(k in manifest for k in ("hooks", "mcpServers"))
    assert manifest["description"] == DESCRIPTION
    assert not any(w in DESCRIPTION.lower() for w in ("guard", "gate", "hook", "claude"))
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    # The plugin's own list of skills names folders the package leaves out, so the package carries no list.
    assert "skills" not in manifest
    assert {k: v for k, v in manifest.items() if k != "description"} == {
        k: v for k, v in plugin.items() if k not in ("description", "skills")}
    assert {n.split("/")[1] for n in names if n.startswith("skills/")} == {s[0] for s in SKILLS}
    for refused in ("hooks/", ".mcp.json", "marketplace.json", ".github/", "/evals/", "AGENTS.md", "CLAUDE.md"):
        assert not [n for n in names if refused in n], refused
    for needed in ("LICENSE", "LICENSE-docs", "NOTICE", "docs/sources/Data_Catalogue.md"):
        assert needed in names, needed
    assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in infos)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Latent Trace", "-c", "user.email=info@latentrace.org",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("body, extra", [
    ("Run `py -3.13 tools/x.py` first.", {}),
    ("Text only.", {"hooks/hooks.json": "{}"}),
])
def test_the_build_refuses_a_local_command_or_a_hook(tmp_path, body, extra):
    files = {".claude-plugin/plugin.json": json.dumps({"name": "x", "description": "d"}),
             "skills/lt-x/SKILL.md": body, "tools/directory_skills.txt": "lt-x | T | |\n",
             "LICENSE": "a", "LICENSE-docs": "b", "NOTICE": "c", "REUSE.toml": "version = 1\n"}
    files.update(extra)
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    if extra:   # a hook folder is refused once something would carry it in: name it as a file a skill reads
        (tmp_path / "tools/directory_skills.txt").write_text("lt-x | B | hooks/hooks.json |\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "fixture")
    source = dp.Source(tmp_path)
    skills = dp.read_skill_list(source.read("tools/directory_skills.txt").decode("utf-8"))
    with pytest.raises(dp.PackageError):
        dp.build(source, skills, tmp_path / "out.zip")
