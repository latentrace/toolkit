"""Canaries for wt.dossier.source_annex, the registry-driven source annex generator
(one project's retro, 2026-09-05).

A tiny registry and a two-file source folder are built under tmp_path (no canon, no
network). The build renders the annex, rewrites the source-file headers,
writes the README manifest, and refuses on each self-check by name; verify_folder audits
a delivered folder against its README.
"""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from wt.dossier import source_annex as sa


def _capture(folder: Path, num: str, title: str) -> Path:
    p = folder / f"{num}_{title.lower().replace(' ', '_')}.md"
    text = (f"# {title}\n\nCapture held by Latent Trace. old wording\n\n"
            f"Source URL(s): placeholder\n\nBody of file {num}.\n")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


def _registry(folder: Path, out_md: Path, listing=None) -> dict:
    return {
        "out_md": str(out_md),
        "head": {"org": "LATENT TRACE", "title": "Source annex: test",
                 "subtitle": "**Companion to the test map, October 10, 2026**",
                 "meta": "label=SOURCE ANNEX; series=Test; published=2026-09-05; asof=2026-09-04; version=1.0"},
        "tiles": [[["{n_caps}", "{n_links}", "{n_sources}"],
                   ["source files held", "links", "sources"],
                   ["the text of the records reviewed (section 02)", "every source below is linked",
                    "numbered in section 01"]]],
        "front": [{"p": "This annex lists {n_sources} sources and {n_caps} source files; "
                        "{n_links} links were checked."}, {"hr": True}],
        "chapters": [
            {"num": "01", "title": "The record", "claim": "Two records were reviewed.", "blocks": [
                {"p": "Custodian: the parish."},
                {"sources": {"widths": "0.06,0.42,0.15,0.18,0.19",
                             "columns": ["ID", "Record or source", "Date", "Status", "Notes"],
                             "entries": [
                                 ["MIN", "Minutes, [notice 1](https://example.org/1)", "June 11, 2026",
                                  "Reviewed, official record", "Source folder, file 01"],
                                 ["AGENDA", "Agenda, [posted](https://example.org/2) and [mirror](https://example.org/3)",
                                  "July 21, 2026", "Reviewed, official record", "Source folder, file 02"],
                                 ["LEAD", "A directory listing at [example](https://example.org/4)", "undated",
                                  "Not reviewed, lead only", "Identity lead; see {{MIN}}"]]}}]},
            {"num": "02", "title": "Source files and checksums",
             "claim": "Two source files accompany this annex.", "blocks": [
                {"p": "The folder [{folder_name}]({folder_url}) holds {n_caps} files."},
                {"manifest": {"widths": "0.07,0.43,0.10,0.20,0.20",
                              "columns": ["File", "Record", "Bytes", "SHA-256 (first 16)", "Reviewed"]}}]},
            {"num": None, "title": "Methodology",
             "blocks": [{"p": "Records were reviewed on October 9, 2026."}]},
        ],
        "footer": "Latent Trace, test annex.",
        "folder": {"path": str(folder), "name": "test_folder",
                   "url": "https://drive.example.org/folders/TEST",
                   "header_line": "Source file held by Latent Trace: the text of a public record as reviewed.",
                   "titles": {"01": "Minutes", "02": "Agenda"},
                   "reviewed": {"01": "October 9, 2026", "02": "October 9, 2026"},
                   "readme_title": "Test source files",
                   "readme_intro": "Companion folder; published at {folder_url} .",
                   "listing": listing},
    }


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / "src"
    folder.mkdir()
    _capture(folder, "01", "Minutes")
    _capture(folder, "02", "Agenda")
    out_md = tmp_path / "annex.md"
    # the listing a real registry carries is read back from the uploaded folder, whose files
    # are the BUILT ones (headers rewritten); a scratch build gives the fixture those sizes
    scratch = tmp_path / "scratch"
    shutil.copytree(folder, scratch)
    spath = tmp_path / "scratch_registry.json"
    spath.write_text(json.dumps(_registry(scratch, tmp_path / "scratch_annex.md", listing=[])), encoding="utf-8")
    sa.build(spath)
    listing = [[p.name, p.stat().st_size] for p in sorted(scratch.glob("*.md")) if p.name != "README.md"]
    reg = _registry(folder, out_md, listing=listing)
    reg_path = tmp_path / "registry.json"
    reg_path.write_text(json.dumps(reg), encoding="utf-8")
    return {"folder": folder, "out": out_md, "reg": reg, "reg_path": reg_path}


def _write_reg(world, reg):
    world["reg_path"].write_text(json.dumps(reg), encoding="utf-8")


# ---------- the build ----------

def test_build_renders_ids_in_registry_order_and_resolves_tokens(world):
    res = sa.build(world["reg_path"])
    text = world["out"].read_text(encoding="utf-8")
    assert res["sources"] == 3 and res["files"] == 2 and res["links"] == 5
    assert "| S01 | Minutes, [notice 1](https://example.org/1) |" in text
    assert "| S03 | A directory listing" in text
    assert "Identity lead; see S01" in text          # {{MIN}} resolved
    assert "This annex lists 3 sources and 2 source files; 5 links were checked." in text
    assert "| 2 | 5 | 3 |" in text                    # the tile values
    assert "[test_folder](https://drive.example.org/folders/TEST) holds 2 files." in text
    assert text.endswith("Latent Trace, test annex.\n")


def test_id_base_numbers_sources_from_the_base_so_a_briefing_can_share_them(world):
    # a briefing's ledger and exhibits must carry the SAME ids as its annex (the deliverable
    # standard's coupling rule), and the briefing lint recognizes S-ids of 3 or 4 digits only
    reg = dict(world["reg"], id_base=401)
    _write_reg(world, reg)
    res = sa.build(world["reg_path"])
    text = world["out"].read_text(encoding="utf-8")
    assert res["sources"] == 3
    assert "| S" "401 | Minutes, [notice 1](https://example.org/1) |" in text
    assert "| S" "403 | A directory listing" in text
    assert "Identity lead; see S" "401" in text          # {{MIN}} resolves to the based id
    assert "| S01 |" not in text


def test_assign_ids_default_is_unchanged_and_a_bad_base_refuses():
    chapters = [{"blocks": [{"sources": {"entries": [["A", "", "", "", ""], ["B", "", "", "", ""]]}}]}]
    assert sa.assign_ids(chapters) == {"A": "S01", "B": "S02"}
    assert sa.assign_ids(chapters, base=401) == {"A": "S" "401", "B": "S" "402"}
    for bad in (0, -5, 99, "401"):
        with pytest.raises(sa.RegistryError):
            sa.assign_ids(chapters, base=bad)


def test_build_writes_manifest_readme_and_source_file_headers(world):
    sa.build(world["reg_path"])
    folder = world["folder"]
    minutes = (folder / "01_minutes.md").read_text(encoding="utf-8")
    agenda = (folder / "02_agenda.md").read_text(encoding="utf-8")
    assert "Source file held by Latent Trace: the text of a public record as reviewed." in minutes
    assert "Capture held by" not in minutes
    assert "Source URL(s): https://example.org/1\n" in minutes
    assert "Source URL(s): https://example.org/2 ; https://example.org/3\n" in agenda
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Test source files\n\nCompanion folder; published at "
                             "https://drive.example.org/folders/TEST .")
    digest = hashlib.sha256((folder / "01_minutes.md").read_bytes()).hexdigest()
    size = (folder / "01_minutes.md").stat().st_size
    assert f"| 01_minutes.md | Minutes | {size:,} | {digest} | October 9, 2026 | https://example.org/1 |" in readme
    annex = world["out"].read_text(encoding="utf-8")
    assert f"| 01 | Minutes | {size:,} | {digest[:16]} | October 9, 2026 |" in annex


def test_build_is_idempotent_and_check_reports_drift(world):
    first = sa.build(world["reg_path"])
    assert set(first["headers_changed"]) == {"01_minutes.md", "02_agenda.md"}
    second = sa.build(world["reg_path"])
    assert second["headers_changed"] == [] and second["drift"] is False
    assert sa.build(world["reg_path"], write=False)["drift"] is False
    world["out"].write_text("edited by hand\n", encoding="utf-8")
    assert sa.build(world["reg_path"], write=False)["drift"] is True
    assert world["out"].read_text(encoding="utf-8") == "edited by hand\n"   # check never writes


# ---------- the self-checks, each by name ----------

def test_duplicate_key_refuses(world):
    reg = world["reg"]
    reg["chapters"][0]["blocks"][1]["sources"]["entries"][2][0] = "MIN"
    _write_reg(world, reg)
    with pytest.raises(sa.RegistryError, match="duplicate source keys: MIN"):
        sa.build(world["reg_path"])


def test_unresolved_token_refuses(world):
    reg = world["reg"]
    reg["chapters"][0]["blocks"][1]["sources"]["entries"][2][4] = "see {{NOPE}}"
    _write_reg(world, reg)
    with pytest.raises(sa.RegistryError, match="unresolved id tokens: NOPE"):
        sa.build(world["reg_path"])


def test_row_without_a_link_refuses(world):
    reg = world["reg"]
    reg["chapters"][0]["blocks"][1]["sources"]["entries"][2][1] = "A directory listing, no link"
    _write_reg(world, reg)
    with pytest.raises(sa.RegistryError, match="row LEAD: no hyperlink"):
        sa.build(world["reg_path"])


def test_uncited_and_missing_source_files_refuse(world):
    reg = world["reg"]
    reg["chapters"][0]["blocks"][1]["sources"]["entries"][1][4] = "Source folder, file 03"
    _write_reg(world, reg)
    with pytest.raises(sa.RegistryError) as e:
        sa.build(world["reg_path"])
    msg = str(e.value)
    assert "cites file 03, which is not in the folder" in msg
    assert "file 02 (02_agenda.md) is cited by no source row" in msg


def test_deliverable_lint_gate_refuses_an_unsubstantiated_tile(world):
    reg = world["reg"]
    reg["tiles"][0][0][2] = "999"          # a tile value the body never carries
    _write_reg(world, reg)
    with pytest.raises(sa.RegistryError, match="deliverable lints failed"):
        sa.build(world["reg_path"])
    assert not world["out"].exists()       # a refused build writes no annex


# ---------- the delivered folder ----------

def test_verify_folder_passes_after_a_build_and_names_each_defect(world):
    sa.build(world["reg_path"])
    folder = world["folder"]
    assert sa.verify_folder(folder) == []
    with open(folder / "02_agenda.md", "a", encoding="utf-8", newline="\n") as f:
        f.write("tampered\n")
    problems = sa.verify_folder(folder)
    assert any("02_agenda.md: README says" in p for p in problems)
    assert any("02_agenda.md: README SHA-256 does not match" in p for p in problems)
    readme = folder / "README.md"
    lines = [ln for ln in readme.read_text(encoding="utf-8").split("\n") if not ln.startswith("| 01_minutes.md")]
    readme.write_text("\n".join(lines), encoding="utf-8")
    assert "README.md does not list 01_minutes.md" in sa.verify_folder(folder)
    (folder / "01_minutes.md").write_text("# Minutes\n\nno header lines here\n", encoding="utf-8")
    problems = sa.verify_folder(folder)
    assert any("no standard 'Source file held by' line" in p for p in problems)
    assert any("no Source URL(s) line with a link" in p for p in problems)


def test_verify_folder_reports_an_empty_folder(tmp_path):
    assert sa.verify_folder(tmp_path) == [f"no NN_*.md source files under {tmp_path}"]


def test_cli_check_and_verify_exit_codes(world):
    assert sa.main(["x", "build", str(world["reg_path"])]) == 0
    assert sa.main(["x", "check", str(world["reg_path"])]) == 0
    assert sa.main(["x", "verify", str(world["folder"])]) == 0
    world["out"].write_text("drifted\n", encoding="utf-8")
    assert sa.main(["x", "check", str(world["reg_path"])]) == 2
    assert sa.main(["x", "nope"]) == 1


# ---------- the folder link is a read-back fact, never a promise (a report's retro, 2026-09-09) ----------

def test_folder_url_without_a_read_back_listing_is_unproven_and_check_fails(world):
    reg = dict(world["reg"]); reg["folder"] = dict(reg["folder"]); reg["folder"].pop("listing", None)
    _write_reg(world, reg)
    res = sa.build(world["reg_path"])                     # drafting goes on: build reports, never blocks
    assert len(res["folder_unproven"]) == 1 and "listing" in res["folder_unproven"][0]
    assert sa.main(["x", "check", str(world["reg_path"])]) == 2   # the pre-handback gate fails


def test_folder_listing_must_cover_every_file_at_its_byte_count(world):
    reg = dict(world["reg"]); reg["folder"] = dict(reg["folder"])
    listing = [list(row) for row in reg["folder"]["listing"]]
    listing[0][1] = listing[0][1] + 7                      # a stale upload: bytes differ
    reg["folder"]["listing"] = listing[:1]                 # and the second file never went up
    _write_reg(world, reg)
    msg = "\n".join(sa.build(world["reg_path"])["folder_unproven"])
    assert "bytes locally" in msg and "not in the read-back folder listing" in msg
    assert sa.main(["x", "check", str(world["reg_path"])]) == 2


def test_folder_without_a_url_owes_no_listing(world):
    reg = dict(world["reg"]); reg["folder"] = dict(reg["folder"])
    reg["folder"].pop("listing"); reg["folder"]["url"] = ""
    reg["front"] = [{"p": "This annex lists {n_sources} sources and {n_caps} source files; {n_links} links were checked."}]
    reg["chapters"][1]["blocks"][0] = {"p": "The folder {folder_name} holds {n_caps} files."}
    _write_reg(world, reg)
    res = sa.build(world["reg_path"])
    assert res["sources"] == 3 and res["folder_unproven"] == []
    assert sa.main(["x", "check", str(world["reg_path"])]) == 0


# ---------- a held record listed as missing (one report's retro) ----------

def _held_registry(missing_rows):
    return {"chapters": [
        {"num": "01", "title": "Records", "blocks": [{"sources": {"entries": [
            ["NOTICE", "Notice and order paper for the council's sitting of May 9, 2026, [pdf](https://x.org/n)",
             "May 9, 2026", "Reviewed, official record", "held"],
            ["MIN0428", "Minutes of March 7, 2026, approved May 9, 2026, [pdf](https://x.org/a)",
             "March 7, 2026", "Reviewed, official record", "held"],
            ["MIN0611", "Minutes of the council's sitting of May 9, 2026, draft, [pdf](https://x.org/m)",
             "May 9, 2026", "Reviewed, official record", "held"]]}}]},
        {"num": "09", "title": "Not in this package", "blocks": [{"table": {
            "columns": ["Rank", "Record", "What it would establish", "Custodian"], "rows": missing_rows}}]}]}


def test_a_record_the_annex_holds_listed_as_missing_is_flagged_with_the_held_id():
    hits = sa.missing_but_held(_held_registry([
        ["1", "The posting record for the May 9 notice", "When the meeting was noticed", "The board"],
        ["2", "The approved minutes of May 9, 2026", "The adopted record", "The board"]]))
    assert len(hits) == 2
    assert "NOTICE" in hits[0] and "MIN0611" in hits[1]      # the record dated that day, not one approved then


def test_a_row_that_names_what_is_held_or_a_record_not_held_is_clean():
    assert sa.missing_but_held(_held_registry([
        ["1", "Proof of posting for the May 9 notice (held; no posting date on it)", "When it was posted", "The board"],
        ["2", "The board's by-laws", "The special-meeting rules", "The board"]])) == []
