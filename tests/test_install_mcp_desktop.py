"""tools/install_mcp_desktop.py: the Claude Desktop block is merged, kept idempotent, backed up,
and refused on a malformed config. Everything under tmp_path; no real config is touched."""
import importlib.util
import json
import pathlib

_ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("install_mcp_desktop", _ROOT / "tools" / "install_mcp_desktop.py")
im = importlib.util.module_from_spec(spec)
spec.loader.exec_module(im)


def test_the_block_matches_the_beat_book_on_windows_and_posix(tmp_path):
    # exact on either host: the block is spelled for the target OS, never for the machine running the test
    win = im.server_block(r"C:" r"\Users\x\Latent Trace", system="Windows")
    assert win == {"command": "py", "args": ["-3.13", r"C:" r"\Users\x\Latent Trace\wt\mcp_canon\server.py",
                                              "--db", r"C:" r"\Users\x\Latent Trace\work\canon.db"]}
    posix = im.server_block("/home/u/toolkit", system="Linux")
    assert posix == {"command": "python3", "args": ["/home/u/toolkit/wt/mcp_canon/server.py",
                                                     "--db", "/home/u/toolkit/work/canon.db"]}
    assert im.server_block("/r", db="/elsewhere/canon.db", system="Linux")["args"][-1] == "/elsewhere/canon.db"
    assert im.server_block(r"C:" r"\r", db=r"D:" r"\canon.db", system="Windows")["args"][-1] == r"D:" r"\canon.db"


def test_default_config_path_follows_the_os(tmp_path):
    assert im.default_config_path("Windows", {"APPDATA": str(tmp_path)}) == tmp_path / "Claude" / "claude_desktop_config.json"
    assert im.default_config_path("Linux", {"XDG_CONFIG_HOME": str(tmp_path)}) == tmp_path / "Claude" / "claude_desktop_config.json"
    assert im.default_config_path("Darwin", {}).name == "claude_desktop_config.json"


def test_install_merges_keeps_other_servers_backs_up_and_is_idempotent(tmp_path):
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}), encoding="utf-8")
    block = im.server_block("/r", system="Linux")
    changed, backup, merged = im.install(cfg, block)
    assert changed and backup is not None and backup.exists()
    on_disk = json.loads(cfg.read_text(encoding="utf-8"))
    assert on_disk["mcpServers"]["other"] == {"command": "x"} and on_disk["theme"] == "dark"
    assert on_disk["mcpServers"]["lt-canon"] == block and on_disk == merged
    again = im.install(cfg, block)
    assert again[0] is False and again[1] is None            # current: nothing written, no second backup
    assert len(list(tmp_path.glob("*.bak.*"))) == 1


def test_install_creates_a_missing_config_and_dry_run_writes_nothing(tmp_path):
    cfg = tmp_path / "Claude" / "claude_desktop_config.json"
    block = im.server_block("/r", system="Linux")
    changed, backup, merged = im.install(cfg, block, dry_run=True)
    assert changed and backup is None and not cfg.exists() and merged["mcpServers"]["lt-canon"] == block
    changed, backup, merged = im.install(cfg, block)
    assert changed and backup is None and json.loads(cfg.read_text(encoding="utf-8")) == merged


def test_a_malformed_config_is_refused_and_untouched(tmp_path, capsys):
    cfg = tmp_path / "c.json"
    cfg.write_text("[1, 2]", encoding="utf-8")
    assert im.main(["--config", str(cfg), "--repo", "/r"]) == 1
    assert "REFUSED" in capsys.readouterr().out and cfg.read_text(encoding="utf-8") == "[1, 2]"
    cfg.write_text("{not json", encoding="utf-8")
    assert im.main(["--config", str(cfg), "--repo", "/r"]) == 1


def test_cli_dry_run_then_write(tmp_path, capsys):
    cfg = tmp_path / "c.json"
    assert im.main(["--config", str(cfg), "--repo", "/r", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "lt-canon" in out and not cfg.exists()
    assert im.main(["--config", str(cfg), "--repo", "/r"]) == 0
    out = capsys.readouterr().out
    assert "WROTE lt-canon" in out and "Restart Claude Desktop" in out
    assert im.main(["--config", str(cfg), "--repo", "/r"]) == 0 and "CURRENT" in capsys.readouterr().out
