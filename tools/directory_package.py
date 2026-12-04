"""Build the ZIP that OpenAI's Plugins Directory imports: the Claude Code plugin's manifest, the skills listed in
tools/directory_skills.txt, the files those skills read, and the licence files.

OpenAI refuses a package with lifecycle hooks, so the hooks, the marketplace file, any MCP configuration and the
workflows stay out, and the build stops if one would go in. It reads every file from one commit (HEAD unless --rev
names another), sorts the entries and fixes their dates and modes, so two builds of one commit give the same bytes.

    py -3.13 tools/directory_package.py                  (python3 on macOS and Linux)
    py -3.13 tools/directory_package.py --out <file.zip> --rev v0.2.0

Standard library only. It reads the repository and writes the one ZIP; it sends nothing anywhere."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_LIST = Path("tools") / "directory_skills.txt"
MANIFEST = ".claude-plugin/plugin.json"
ICON = ".claude-plugin/icon.png"
LICENCE_FILES = ("LICENSE", "LICENSE-docs", "NOTICE", "REUSE.toml")
LICENCE_DIR = "LICENSES/"
CLASSES = ("T", "B")
# Never in the package: OpenAI refuses hooks, and the rest is Claude Code's or the repository's own plumbing.
REFUSED = (re.compile(r"(^|/)hooks(/|$)"), re.compile(r"(^|/)\.mcp\.json$"), re.compile(r"(^|/)marketplace\.json$"),
           re.compile(r"^\.github/"), re.compile(r"(^|/)\.env"), re.compile(r"\.(key|pem|p12)$"))
REFUSED_KEYS = ("hooks", "mcpServers", "lspServers")
# A command that runs code on the user's computer. A mention of one in a listed skill fails the build.
LOCAL_COMMAND = re.compile(
    r"\bpy -3|\bpython3?\b|\buvx?\b|`lt |\blt (run|doctor|source|catalogue)\b|\bpip install\b|\bnpx\b|"
    r"\bnode [\w./-]+\.js\b|\btools/[\w./-]+\.(py|js|sh|ps1)\b|-m (wt|tools)\.|\bwt/[\w/]+\.py\b|"
    r"\bbash [\w./-]+\.sh\b|\bpowershell\b|\bpwsh\b")
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


class PackageError(SystemExit):
    """A package that would break OpenAI's rule or this repository's: the message says which file and why."""

    def __init__(self, message):
        super().__init__("directory_package: " + message)


def read_description(text):
    """The package's own description, from the list's `@description | ...` line. The plugin's description names the
    guardrails, which the package leaves out, so the package says what it carries instead."""
    for line in text.splitlines():
        if line.startswith("@description"):
            cells = [c.strip() for c in line.split("|", 1)]
            if len(cells) == 2 and cells[1]:
                return cells[1]
    raise PackageError("%s has no @description line" % SKILL_LIST.as_posix())


def read_skill_list(text):
    """[(skill, class, [files it reads], aside or '')] from tools/directory_skills.txt's text."""
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith(("#", "@")):
            continue
        cells = [c.strip() for c in line.split("|")]
        if len(cells) != 4:
            raise PackageError("%s line %d has %d cells, not 4" % (SKILL_LIST.as_posix(), n, len(cells)))
        name, cls, reads, aside = cells
        if not re.fullmatch(r"lt-[a-z0-9-]+", name):
            raise PackageError("%s line %d: %r is not a skill name" % (SKILL_LIST.as_posix(), n, name))
        if cls not in CLASSES:
            raise PackageError("%s line %d: class %r; only T and B go in the package" % (SKILL_LIST.as_posix(), n, cls))
        rows.append((name, cls, reads.split(), aside))
    if not rows:
        raise PackageError("%s lists no skill" % SKILL_LIST.as_posix())
    return rows


def local_commands(text, aside=""):
    """The local commands a skill's text names, after its one allowed aside is taken out word for word."""
    if aside:
        text = text.replace(aside, "")
    return sorted({m.group(0).strip() for m in LOCAL_COMMAND.finditer(text)})


class Source:
    """The repository's files at one commit, read through git so the working tree cannot change the package."""

    def __init__(self, root, rev="HEAD"):
        self.root, self.rev = Path(root), rev
        out = self._git("ls-tree", "-r", "-z", "--name-only", rev)
        self.paths = sorted(p for p in out.decode("utf-8").split("\0") if p)

    def _git(self, *args):
        proc = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True)
        if proc.returncode != 0:
            raise PackageError("git %s failed: %s" % (" ".join(args[:2]), proc.stderr.decode("utf-8", "replace").strip()))
        return proc.stdout

    def read(self, path):
        return self._git("cat-file", "blob", "%s:%s" % (self.rev, path))

    def under(self, folder):
        return [p for p in self.paths if p.startswith(folder)]


def plan(source, skills):
    """The package's paths, sorted, after every check passes."""
    if MANIFEST not in source.paths:
        raise PackageError("%s is missing" % MANIFEST)
    manifest = json.loads(source.read(MANIFEST).decode("utf-8"))
    if not manifest.get("description"):
        raise PackageError("%s has no description" % MANIFEST)
    for key in REFUSED_KEYS:
        if key in manifest:
            raise PackageError("%s names %r, which the package cannot carry" % (MANIFEST, key))
    paths = {MANIFEST}
    if ICON in source.paths:
        paths.add(ICON)
    for name, _, reads, aside in skills:
        files = [p for p in source.under("skills/%s/" % name) if "/evals/" not in p]
        if "skills/%s/SKILL.md" % name not in files:
            raise PackageError("skill %s has no SKILL.md at %s" % (name, source.rev))
        for path in files:
            if path.endswith((".md", ".txt", ".json", ".csv")):
                found = local_commands(source.read(path).decode("utf-8"), aside)
                if found:
                    raise PackageError("%s names a local command (%s); an L skill needs the owner's word and "
                                       "OpenAI's partner team before it goes in" % (path, ", ".join(found)))
        for path in reads:
            if path not in source.paths:
                raise PackageError("skill %s reads %s, which is not in the repository at %s" % (name, path, source.rev))
        paths.update(files)
        paths.update(reads)
    for path in LICENCE_FILES:
        if path not in source.paths:
            raise PackageError("licence file %s is missing" % path)
        paths.add(path)
    paths.update(source.under(LICENCE_DIR))
    for path in paths:
        if any(r.search(path) for r in REFUSED):
            raise PackageError("%s would enter the package, and it cannot" % path)
    return sorted(paths)


def package_manifest(source, description):
    """The manifest as the package carries it: the plugin's own, with the package's description in place of the
    plugin's and without the plugin's list of skills, which names folders the package leaves out. Written the same
    way every time."""
    manifest = json.loads(source.read(MANIFEST).decode("utf-8"))
    manifest.pop("skills", None)
    if description:
        manifest["description"] = description
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def build(source, skills, out, description=None):
    """Write the ZIP to out and return (sha256, [paths])."""
    paths = plan(source, skills)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        for path in paths:
            info = zipfile.ZipInfo(path, ZIP_DATE)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            data = package_manifest(source, description) if path == MANIFEST else source.read(path)
            zf.writestr(info, data, compresslevel=9)
    return hashlib.sha256(out.read_bytes()).hexdigest(), paths


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=str(ROOT), help="the repository (default: this tool's own)")
    ap.add_argument("--rev", default="HEAD", help="the commit or tag to build from (default HEAD)")
    ap.add_argument("--out", help="the ZIP to write (default dist/latentrace-<version>-openai.zip)")
    args = ap.parse_args(argv)
    source = Source(args.root, args.rev)
    listing = source.read(SKILL_LIST.as_posix()).decode("utf-8")
    skills, description = read_skill_list(listing), read_description(listing)
    version = json.loads(source.read(MANIFEST).decode("utf-8")).get("version", "0")
    out = Path(args.out) if args.out else Path(args.root) / "dist" / ("latentrace-%s-openai.zip" % version)
    sha, paths = build(source, skills, out, description)
    for path in paths:
        print(path)
    print("%d files, sha256 %s, %s" % (len(paths), sha, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
