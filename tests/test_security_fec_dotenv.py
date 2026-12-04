"""Sec-hardening #5: fec_client._load_dotenv's no-argument default must resolve
to the repo-root .env (wt.paths.ROOT/.env), where the project's credentials file
actually lives — not the fec package directory, against which it silently
no-op'd. Frozen synthetic .env in a temp dir; the real package/repo .env is never
touched (ROOT is monkeypatched to tmp)."""
import os

from wt.sources.fec import fec_client

_PROBE = "WT_FEC_DOTENV_PROBE"


def test_load_dotenv_default_reads_repo_root(tmp_path, monkeypatch):
    monkeypatch.setattr(fec_client, "WORK", tmp_path / "work")
    (tmp_path / ".env").write_text(f"{_PROBE}=present\n", encoding="utf-8")
    monkeypatch.delenv(_PROBE, raising=False)
    try:
        fec_client._load_dotenv()                       # no path -> ROOT/.env
        assert os.environ.get(_PROBE) == "present"
    finally:
        os.environ.pop(_PROBE, None)                    # setdefault is not auto-restored


def test_load_dotenv_default_silent_noop_when_root_env_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(fec_client, "WORK", tmp_path / "work")   # tmp_path has no .env
    monkeypatch.delenv(_PROBE, raising=False)
    fec_client._load_dotenv()                           # must not raise
    assert _PROBE not in os.environ
