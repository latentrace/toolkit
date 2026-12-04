"""No requirement carries an AGPL package, directly or through what it pulls in. Standard library and pytest only.

A release under Apache-2.0 cannot make a reader install AGPL code to run it. PyMuPDF is the case that made this a
test: two tools use it where it is present, and each says what to install and why where it is not. The check reads
every requirements file and the pyproject, refuses a name it knows, and reads the licence fields of whatever is
installed, following each package's own requirements."""
import email.message
import importlib.metadata as metadata
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
KNOWN_AGPL = {"pymupdf", "pymupdfb", "pymupdf4llm", "pymupdfpro"}
AGPL_TEXT = re.compile(r"\bagpl|\baffero\b", re.I)
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
NOT_THE_TREES_OWN = {"fixtures", "work", "node_modules"}


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def names_in_requirements(text):
    names = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        match = NAME.match(line)
        if match:
            names.append(normal(match.group()))
    return names


def names_in_pyproject(text):
    data = tomllib.loads(text)
    project = data.get("project", {})
    specs = list(project.get("dependencies", [])) + list(data.get("build-system", {}).get("requires", []))
    for group in project.get("optional-dependencies", {}).values():
        specs += group
    return [normal(NAME.match(spec).group()) for spec in specs]


def declared(root):
    """{package: the file that names it}, from every requirements file and the pyproject under root."""
    found = {}
    for path in sorted(Path(root).rglob("requirements*.txt")):
        parts = path.relative_to(root).parts
        if any(p.startswith(".") or p in NOT_THE_TREES_OWN for p in parts):
            continue
        for name in names_in_requirements(path.read_text(encoding="utf-8")):
            found.setdefault(name, path.relative_to(root).as_posix())
    pyproject = Path(root) / "pyproject.toml"
    if pyproject.exists():
        for name in names_in_pyproject(pyproject.read_text(encoding="utf-8")):
            found.setdefault(name, "pyproject.toml")
    return found


def says_agpl(meta):
    """The licence a package names, on its first line. Some packages paste whole licence texts into the field, and
    the GPL's own text mentions the Affero licence, so reading past the first line calls numpy AGPL."""
    named = (meta.get("License") or "").strip().split("\n")[0]
    fields = [named, meta.get("License-Expression") or ""] + (meta.get_all("Classifier") or [])
    return any(AGPL_TEXT.search(field) for field in fields)


def offenders(root, lookup=metadata.distribution):
    """[(package, where it came from)] for every AGPL package the tree's requirements reach."""
    out, seen, stack = [], set(), sorted(declared(root).items())
    while stack:
        name, where = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        if name in KNOWN_AGPL:
            out.append((name, where))
            continue
        try:
            dist = lookup(name)
        except metadata.PackageNotFoundError:
            continue
        if says_agpl(dist.metadata):
            out.append((name, where))
        for requirement in dist.requires or []:
            if "extra ==" not in requirement:
                stack.append((normal(NAME.match(requirement).group()), "%s, through %s" % (where, name)))
    return sorted(out)


def test_no_requirement_carries_an_agpl_package():
    assert offenders(ROOT) == []


def test_a_planted_requirements_file_is_caught(tmp_path):
    (tmp_path / "requirements-planted.txt").write_text("# a note\nrequests==2.34.2\nPyMuPDF==1.28.2  # here\n",
                                                       encoding="utf-8")
    assert offenders(tmp_path) == [("pymupdf", "requirements-planted.txt")]


def test_a_planted_extra_in_the_pyproject_is_caught(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[project.optional-dependencies]\npdf = ["pymupdf==1.28.2"]\n', encoding="utf-8")
    assert offenders(tmp_path) == [("pymupdf", "pyproject.toml")]


def test_a_planted_build_requirement_is_caught(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["pymupdf==1.28.2"]\n[project]\nname = "x"\n', encoding="utf-8")
    assert offenders(tmp_path) == [("pymupdf", "pyproject.toml")]


def _dist(licence="", requires=()):
    meta = email.message.Message()
    if licence:
        meta["License"] = licence
    return SimpleNamespace(metadata=meta, requires=list(requires))


def test_a_licence_two_steps_down_is_caught(tmp_path):
    """The name is on no list, so only the installed package's own licence field can catch it."""
    (tmp_path / "requirements-test.txt").write_text("clean==1\n", encoding="utf-8")
    dists = {"clean": _dist("MIT", ["hidden>=1", "only-with-extra; extra == 'x'"]),
             "hidden": _dist("GNU AFFERO GPL 3.0")}

    def lookup(name):
        if name not in dists:
            raise metadata.PackageNotFoundError(name)
        return dists[name]

    assert offenders(tmp_path, lookup) == [("hidden", "requirements-test.txt, through clean")]
