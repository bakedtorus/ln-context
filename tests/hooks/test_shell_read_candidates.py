"""셸은 실행하지 않는다 — 리터럴 후보·미지원 구문·완료 봉투의 경계를 증명한다."""

from __future__ import annotations

import pytest

from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.observed_path import OP_READ_CANDIDATE
from lncontextservice.hooks.shell_read_candidates import MAX_COMMAND_CHARS, observe


@pytest.mark.parametrize(
    "command, paths",
    [
        ("cat a.py b.py", ["/work/a.py", "/work/b.py"]),
        ("cat -n 'a b.py'", ["/work/a b.py"]),
        ('cat "literal[1].py"', ["/work/literal[1].py"]),
        ("cat a.py a.py", ["/work/a.py"]),
        ("nl -ba '한 글.py'", ["/work/한 글.py"]),
        ("nl -b a -w 3 -s ': ' a.py", ["/work/a.py"]),
        ("sed -n '1,12p' a.py b.py", ["/work/a.py", "/work/b.py"]),
        ("sed -n -e '12p' a.py", ["/work/a.py"]),
        ("rg -n 'hello.*world' a.py", ["/work/a.py"]),
        ("rg -e '-pattern' a.py", ["/work/a.py"]),
        ("rg -- '-pattern' a.py", ["/work/a.py"]),
        ("cat /elsewhere/a.py", ["/elsewhere/a.py"]),
        ("tail -n 22 'a b.log'", ["/work/a b.log"]),
        ("head -n12 a.py b.py", ["/work/a.py", "/work/b.py"]),
        ("tail -c +4 a.py", ["/work/a.py"]),
        ("head -q -c4 a.py", ["/work/a.py"]),
        ("tail a.py", ["/work/a.py"]),
        ("head -- ./-n", ["/work/-n"]),
        (["/bin/zsh", "-lc", "cat a.py"], ["/work/a.py"]),
    ],
)
def test_literal_candidates(command: object, paths: list[str]) -> None:
    found, reason = observe({"command": command}, "/work", 1.0, "success")
    assert reason is None
    assert [one.path for one in found] == paths
    assert {one.op for one in found} == {OP_READ_CANDIDATE}
    assert {one.evidence for one in found} == {"literal command operand"}


@pytest.mark.parametrize(
    "command",
    [
        "cat a.py && cat b.py",
        "false && cat a.py",
        "cat a.py; cat b.py",
        "cat a.py | head",
        "cat < a.py",
        "cat a.py > b.py",
        "cat a.py &",
        "cat $(find .)",
        "cat `find .`",
        "cat $FILE",
        'cat "$FILE"',
        "cat *.py",
        "cat a?.py",
        "cat a[12].py",
        "cat {a,b}.py",
        "cat ~/a.py",
        "cat a.py\ncat b.py",
        "cat a.py # b.py",
        "cat a\\ b.py",
        "cat 'open",
        "cat",
        "cat -",
        "cat .",
        "cat src/",
        "cat --unknown a.py",
        "rg --files",
        "rg --files a.py",
        "rg -l needle a.py",
        "rg -q needle a.py",
        "rg needle",
        "rg -f patterns.txt a.py",
        "rg -g '*.py' needle .",
        "rg needle a.py --files",
        "sed -i '1p' a.py",
        "sed 'w out.py' a.py",
        "sed '1p; r b.py' a.py",
        "sed -f script.sed a.py",
        "nl -b pfoo a.py",
        "nl -b",
        "nl a.py b.py",
        "tail -f a.py",
        "tail -F a.py",
        "tail -r a.py",
        "tail -n",
        "tail -n a.py",
        "tail -n 1k a.py",
        "tail -n 2 a.py -f",
        "tail -n 2 -",
        "tail -22 a.py",
        "head --unknown a.py",
        "head -c",
        "head -n 2",
        "python read.py",
        "env cat a.py",
        ["cat", "a.py"],
        ["/bin/sh", "-c", "cat a.py", "extra"],
        None,
        "cat " + "x" * MAX_COMMAND_CHARS,
    ],
)
def test_unsupported_never_becomes_read(command: object) -> None:
    found, reason = observe({"command": command}, "/work", 1.0, "success")
    assert found == ()
    assert reason and "unavailable" in reason


@pytest.mark.parametrize("outcome", ["success", "failure", "unknown"])
def test_command_result_does_not_confirm_read(outcome: str) -> None:
    found, _ = observe({"command": "cat a.py"}, "/work", 1.0, outcome)
    assert found[0].op == OP_READ_CANDIDATE
    assert found[0].outcome == outcome


def test_running_waits_and_unknown_cwd_never_uses_hook_process_cwd() -> None:
    assert observe({"command": "cat a.py"}, "/work", 1.0, "running")[0] == ()
    assert observe({"command": "cat a.py"}, "", 1.0, "unknown")[0] == ()
    assert observe({"command": "cat /a.py"}, "", 1.0, "unknown")[0][0].path == "/a.py"


@pytest.mark.parametrize(
    "response, expected",
    [
        ({"exit_code": 0}, "success"),
        ({"exit_code": 1}, "failure"),
        ({"exit_code": None, "session_id": 17}, "running"),
        ({"exit_code": True}, "unknown"),
        ({"output": "Exit code: 0"}, "unknown"),
        (
            "Chunk ID: abc\nWall time: 0.1 seconds\nProcess exited with code 0\nFinal output:\na",
            "success",
        ),
        ("Exit code: 2\nWall time: 0.1 seconds\nOutput:\nerror", "failure"),
        ("Process running with session ID 17\nOutput:\na", "running"),
        ("Output:\nExit code: 0", "unknown"),
        ("Exit code: 0", "unknown"),
        (None, "unknown"),
    ],
)
def test_completion_envelopes(response: object, expected: str) -> None:
    assert HookPayload({"tool_response": response}).shell_outcome() == expected


def test_execution_directory_override() -> None:
    assert (
        HookPayload(
            {"cwd": "/project", "tool_input": {"workdir": "/other"}}
        ).execution_cwd()
        == "/other"
    )
    assert (
        HookPayload(
            {"cwd": "/project", "tool_input": {"workdir": None}}
        ).execution_cwd()
        == ""
    )


@pytest.mark.parametrize(
    "response, shape",
    [
        (None, "null"),
        ("private file contents", "text"),
        (["private file contents"], "list"),
        ({"output": "private file contents"}, "object_without_valid_exit_code"),
        ({"exit_code": True}, "object_without_valid_exit_code"),
        ({"exit_code": 1}, "object_with_exit_code"),
        (42, "other"),
    ],
)
def test_shell_diagnostics_report_shape_without_copying_values(
    response: object, shape: str
) -> None:
    payload = HookPayload(
        {
            "tool_input": {"workdir": "/private-project", "command": "private command"},
            "tool_response": response,
        }
    )
    assert payload.shell_metadata_diagnostic() == (
        f"input_workdir=absolute, input_cwd=missing, response_shape={shape}, "
        "path_base=tool_input.workdir"
    )


def test_shell_diagnostics_distinguish_missing_and_invalid_metadata() -> None:
    assert HookPayload({}).shell_metadata_diagnostic() == (
        "input_workdir=missing, input_cwd=missing, response_shape=missing, "
        "path_base=unavailable"
    )
    assert HookPayload(
        {"tool_input": {"workdir": None, "cwd": "relative"}}
    ).shell_metadata_diagnostic() == (
        "input_workdir=invalid, input_cwd=invalid, response_shape=missing, "
        "path_base=unavailable"
    )


@pytest.mark.parametrize(
    "fields, expected, source",
    [
        ({"cwd": "/project/sub"}, "/project/sub", "payload.cwd"),
        ({"cwd": "/project", "tool_input": {"cwd": "/other"}}, "/other", "tool_input.cwd"),
        (
            {"cwd": "/project", "tool_input": {"workdir": "/override", "cwd": "/other"}},
            "/override",
            "tool_input.workdir",
        ),
        ({}, "", "unavailable"),
        ({"cwd": None}, "", "unavailable"),
    ],
)
def test_execution_directory_default_and_precedence(
    fields: dict[str, object], expected: str, source: str
) -> None:
    payload = HookPayload(fields)
    assert payload.execution_cwd() == expected
    assert f"path_base={source}" in payload.shell_metadata_diagnostic()
