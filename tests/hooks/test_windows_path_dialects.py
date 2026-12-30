"""A POSIX shell does not imply a POSIX filesystem (Git Bash on Windows)."""
import pytest

from lncontextservice.hooks.shell_read_candidates import observe


@pytest.mark.parametrize("cwd, expected", [
    ("/work/한 글", "/work/한 글/b.py"),
    (r"C:\work\한 글", r"C:\work\한 글\b.py"),
    (r"\\server\share\한 글", r"\\server\share\한 글\b.py"),
])
def test_literal_bash_read_uses_execution_filesystem(cwd, expected):
    rows, reason = observe({"command": "cat ./a/../b.py"}, cwd, 1.0, "success")
    assert reason is None
    assert [row.path for row in rows] == [expected]


@pytest.mark.parametrize("cwd", ["/work/한 글", r"C:\work\한 글", r"\\server\share\한 글"])
def test_explicit_posix_absolute_operand_keeps_its_spelling_under_any_cwd(cwd):
    """an explicitly POSIX absolute operand is never joined onto a Windows cwd."""
    rows, reason = observe({"command": "cat /etc/./한/../hosts"}, cwd, 1.0, "success")
    assert reason is None
    assert [row.path for row in rows] == ["/etc/hosts"]
