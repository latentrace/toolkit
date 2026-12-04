"""Pins for the .env presence check (wt.graphdb._env, 2026-09-08).

The reader is injected, so nothing here touches a real .env, and the
one property that matters is pinned: the output names PRESENT/ABSENT and never
carries a value."""
from wt.graphdb import _env


def _reader(mapping):
    return lambda key, default=None: mapping.get(key, default)


def test_presence_reports_by_exact_name_only():
    res = _env.presence(["OPENCORPORATES_API_KEY", "OPENCORPORATES_API_TOKEN"],
                        reader=_reader({"OPENCORPORATES_API_KEY": "sekrit"}))
    assert res == {"OPENCORPORATES_API_KEY": "PRESENT",
                   "OPENCORPORATES_API_TOKEN": "ABSENT"}


def test_presence_never_returns_the_value():
    res = _env.presence(["K"], reader=_reader({"K": "sekrit"}))
    assert "sekrit" not in repr(res)


def test_empty_string_counts_as_absent():
    assert _env.presence(["K"], reader=_reader({"K": ""}))["K"] == "ABSENT"


def test_cli_exits_nonzero_when_anything_is_absent(monkeypatch, capsys):
    monkeypatch.setattr(_env, "env", _reader({"A": "x"}))
    assert _env._main(["A", "B"]) == 1
    out = capsys.readouterr().out
    assert "A" in out and "PRESENT" in out and "ABSENT" in out
    assert "x" not in out.split()  # the value is not printed


def test_cli_exits_zero_when_all_present(monkeypatch):
    monkeypatch.setattr(_env, "env", _reader({"A": "x", "B": "y"}))
    assert _env._main(["A", "B"]) == 0


def test_cli_with_no_names_is_a_usage_error():
    assert _env._main([]) == 2


def test_env_matches_names_case_insensitively(tmp_path, monkeypatch):
    """A secret held as OPENSKY_API_Client_Secret is the same variable as
    OPENSKY_API_CLIENT_SECRET, as Windows treats it; the reader must agree. Uses a
    throwaway .env under tmp_path, never the real one."""
    (tmp_path / ".env").write_text("OPENSKY_API_Client_Secret=sekrit\nOTHER=1\n",
                                   encoding="utf-8")
    monkeypatch.setattr(_env.paths, "WORK", tmp_path / "work")
    monkeypatch.delenv("OPENSKY_API_CLIENT_SECRET", raising=False)
    assert _env.env("OPENSKY_API_CLIENT_SECRET") == "sekrit"
    assert _env.env("opensky_api_client_secret") == "sekrit"
    assert _env.env("OPENSKY_API_CLIENT_ID") is None
    assert _env.key_names() == ["OPENSKY_API_Client_Secret", "OTHER"]  # names verbatim


def test_key_kinds_reports_names_and_kinds_never_values(tmp_path, monkeypatch):
    """doctor asks which keys still hold plaintext. A throwaway .env."""
    (tmp_path / ".env").write_text("A_KEY=sekrit\nB_KEY=\nC_KEY=${FROM_VAULT}\n# c\nD=op://v/i/f\n",
                                   encoding="utf-8")
    monkeypatch.setattr(_env.paths, "WORK", tmp_path / "work")
    kinds = _env.key_kinds()
    assert kinds == [("A_KEY", "literal"), ("B_KEY", "empty"), ("C_KEY", "ref"), ("D", "ref")]
    assert "sekrit" not in repr(kinds)


def test_absent_names_is_case_insensitive_and_ordered():
    present = ["OPENSKY_API_Client_Secret", "FEC_API_KEY"]
    assert _env.absent_names(["FEC_API_KEY", "OPENSKY_API_CLIENT_SECRET",
                              "SAM_GOV_API_KEY"], present) == ["SAM_GOV_API_KEY"]
