"""The vault runner redacts every secret value from a keyed child's output.

A keyed script's traceback can carry a key: an HTTPError message that holds the request URL, or an
http.client.InvalidURL raised on a URL built with the key. These tests plant a value in
a secret-named variable, start a real child that prints it in each of those ways, and require
that none of it reaches the runner's stdout or stderr.
"""
import io
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lt_vault  # noqa

PLANTED = "plantedKEY0123456789abcdefXYZ"  # a stand-in shaped like an api.data.gov key; never a real one


class Sink(io.BytesIO):
    """A binary stream the pumps write to."""


def _child(code, env=None):
    cmd = [sys.executable, "-I", "-c", code]
    full = dict(os.environ)
    full.update(env or {})
    return cmd, full


def _run(code, env):
    out, err = Sink(), Sink()
    cmd, full = _child(code, env)
    rc = lt_vault.run_redacted(cmd, full, str(ROOT), lt_vault.secret_values(full), out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


def test_secret_values_takes_secret_names_only():
    forms = lt_vault.secret_values({"FEC_API_KEY": PLANTED, "GOVINFO_API_KEY": "short", "PATH": "x" * 40,
                                    "BWS_ACCESS_TOKEN": "0.token-value-long", "HOME": "/home/someone"})
    assert PLANTED.encode() in forms and b"0.token-value-long" in forms
    assert b"short" not in forms and b"x" * 40 not in forms and b"/home/someone" not in forms


def test_secret_values_carries_the_url_encoded_forms():
    value = "ab/cd+ef gh=="
    forms = lt_vault.secret_values({"SOME_SECRET": value})
    assert b"ab%2Fcd%2Bef%20gh%3D%3D" in forms and b"ab%2Fcd%2Bef+gh%3D%3D" in forms


def test_redact_replaces_every_form_and_keeps_the_rest():
    forms = lt_vault.secret_values({"FEC_API_KEY": PLANTED})
    line = ("GET https://api.open.fec.gov/v1/x/?q=1&api_key=%s done\n" % PLANTED).encode()
    assert lt_vault.redact(line, forms) == b"GET https://api.open.fec.gov/v1/x/?q=1&api_key=[REDACTED] done\n"


def test_a_child_printing_the_key_on_stdout_is_redacted():
    rc, out, err = _run("import os; print('key=' + os.environ['FEC_API_KEY']); print('next line')",
                        {"FEC_API_KEY": PLANTED})
    assert rc == 0
    assert PLANTED.encode() not in out and b"key=[REDACTED]" in out and b"next line" in out


def test_the_2026_11_14_invalid_url_traceback_is_redacted():
    # a URL built with the key, with a Windows path where the endpoint should be
    code = ("import os, urllib.request\n"
            "url = '/v1C:/Program Files/Git/schedules/schedule_a/?api_key=' + os.environ['FEC_API_KEY']\n"
            "urllib.request.urlopen(urllib.request.Request('https://api.open.fec.gov' + url))\n")
    rc, out, err = _run(code, {"FEC_API_KEY": PLANTED})
    assert rc != 0
    assert b"InvalidURL" in err or b"control characters" in err
    assert PLANTED.encode() not in err and PLANTED.encode() not in out


def test_the_2026_09_08_http_error_message_is_redacted():
    code = ("import os\n"
            "raise RuntimeError('504 Server Error for url: https://api.open.fec.gov/v1/schedules/schedule_a/'"
            " + '?api_key=' + os.environ['FEC_API_KEY'])\n")
    rc, out, err = _run(code, {"FEC_API_KEY": PLANTED})
    assert rc == 1 and b"504 Server Error" in err and PLANTED.encode() not in err


def test_the_exit_code_and_a_final_line_without_newline_come_through():
    rc, out, err = _run("import os, sys; sys.stdout.write('tail ' + os.environ['X_TOKEN']); sys.exit(7)",
                        {"X_TOKEN": PLANTED})
    assert rc == 7 and out == b"tail [REDACTED]"


def test_exec_scrubbed_redacts_by_default(monkeypatch):
    # with no runner given, cmd_exec_scrubbed goes through run_redacted with the environment's values
    seen = {}
    monkeypatch.setenv("FEC_API_KEY", PLANTED)
    monkeypatch.setattr(lt_vault, "allowed_command", lambda argv, root: (True, ""))
    monkeypatch.setattr(lt_vault, "trusted_interpreter", lambda: sys.executable)

    def fake(cmd, env, cwd, secrets, **k):
        seen["secrets"] = secrets
        return 0

    monkeypatch.setattr(lt_vault, "run_redacted", fake)
    assert lt_vault.cmd_exec_scrubbed(["py", "-3.13", "tools/x.py"], ROOT) == 0
    assert PLANTED.encode() in seen["secrets"]


def test_a_multiline_secret_is_redacted_line_by_line():
    # a PEM-shaped value printed whole must leave no line of its body behind
    pem = ("-----BEGIN " "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"
           "plantedPEMbody0123456789abcdefgh\n-----END PRIVATE KEY-----")
    rc, out, err = _run("import os; print(os.environ['TEST_PRIVATE_KEY'])", {"TEST_PRIVATE_KEY": pem})
    assert rc == 0
    for line in pem.splitlines():
        assert line.encode() not in out
    assert out.count(b"[REDACTED]") == 4
