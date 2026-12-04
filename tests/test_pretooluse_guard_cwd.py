"""Canaries for the cwd rule in tools/hooks/pretooluse_guard.py: `cd`/`pushd` as a command word is refused in any segment of a Bash or
PowerShell call, base class; `git -C <dir>`, a subshell and a mention inside quotes pass.
Synthetic inputs only."""
import importlib.util
import pathlib

import pytest

_GUARD = (pathlib.Path(__file__).resolve().parents[1]
          / "tools" / "hooks" / "pretooluse_guard.py")
_spec = importlib.util.spec_from_file_location("pretooluse_guard_cwd", _GUARD)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


def code(tool, **tool_input):
    return guard.decide({"tool_name": tool, "tool_input": tool_input}, enforce=False)[0]


def test_cd_refused_in_any_segment_even_unenforced():
    assert code("Bash", command="cd work/some_job/leg 2>/dev/null || true; python3 -m foo") == 2
    assert code("Bash", command="ls -la && cd /tmp") == 2
    assert code("Bash", command="WT_BANNER=1 pushd work") == 2
    assert code("PowerShell", command="Set-Location work; Get-ChildItem") == 2


def test_git_dash_c_subshell_and_a_mention_pass():
    assert code("Bash", command="git -C /home/user/toolkit status --short") == 0
    assert code("Bash", command="(cd work && ls)") == 0
    assert code("Bash", command="python3 tools/lt_doc_pdf.py docs/cd_report.md out.pdf") == 0
    assert code("Bash", command="echo 'cd is not run here'") == 0


# A heredoc BODY is data: the calling shell writes it to a file or pipes it to another command's
# stdin and never executes it, so a `cd` inside one cannot drift this session's cwd. Refusing it
# would block writing any helper script that changes directory. This canary holds a heredoc
# body as data for the cwd rule.
def test_cd_inside_a_heredoc_body_is_data_not_a_cwd_change():
    assert code("Bash", command="cat > /tmp/s.sh <<'EOF'\ncd /tmp\necho hi\nEOF") == 0
    assert code("Bash", command="cat > /tmp/s.sh <<EOF\ncd /tmp\nEOF") == 0
    assert code("Bash", command='cat > /tmp/s.sh <<"EOF"\ncd /tmp\nEOF') == 0
    assert code("Bash", command="cat > /tmp/s.sh <<-EOF\n\tcd /tmp\n\tEOF") == 0
    assert code("Bash", command="cat > /a <<'A'\nx\nA\ncat > /b <<'B'\ncd /tmp\nB") == 0
    assert code("Bash", command="cat > /tmp/s.sh <<'EOF'\npushd /tmp\nEOF") == 0


def test_heredoc_stripping_never_hides_a_real_cwd_change():
    """A cd outside a heredoc body is still refused."""
    # a real cd after the heredoc closes
    assert code("Bash", command="cat > /a <<'EOF'\nx\nEOF\ncd /tmp") == 2
    # a cd on the opener line itself
    assert code("Bash", command="cd /tmp <<'EOF'\nx\nEOF") == 2
    # a cd between two heredocs
    assert code("Bash", command="cat <<'A'\nx\nA\ncd /tmp\ncat <<'B'\ny\nB") == 2
    # an UNTERMINATED heredoc must fail closed, not swallow the rest
    assert code("Bash", command="cat > /a <<'EOF'\ncd /tmp") == 2
    # a near-miss terminator (EOFX) does not close the heredoc early
    assert code("Bash", command="cat > /a <<'EOF'\nEOFX\nEOF\ncd /tmp") == 2
    # `<<<` is a herestring, not a heredoc: nothing is stripped
    assert code("Bash", command='cat <<<"x"\ncd /tmp') == 2
    assert code("Bash", command="cat <<<EOF\ncd /tmp") == 2
