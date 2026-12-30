"""Structure tests of the installer's error and warning lines and its input path.

* Every ``[failed]``, ``[different]`` and ``WARNING`` line of the installer package is made by
  :func:`lninstallbase.problem_report.problem_lines`, which needs a cause and an action: no other string literal
  of the package starts a line with one of those marks (docstrings excepted — they describe the lines).
* No module of the installer package reads the standard input: no ``input(...)`` call and no ``sys.stdin`` /
  ``stdin`` attribute read in its code.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import lncontextservice.installer as installer_package
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.problem_report import Problem, problem_lines

PACKAGE = Path(installer_package.__file__).parent
PROBLEM_MODULE = "problem_report.py"
# A mark at the start of a line of a literal (after spaces): what a printed error or warning line looks like.
MARK_AT_LINE_START = re.compile(r"(?:^|\n)[ \t]*(?:\[failed\]|\[different\]|WARNING)")


def _modules() -> list[Path]:
    return sorted(PACKAGE.glob("*.py"))


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def test_only_the_problem_module_starts_a_line_with_an_error_or_warning_mark() -> None:
    offenders: list[str] = []
    for path in _modules():
        if path.name == PROBLEM_MODULE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
                    and MARK_AT_LINE_START.search(node.value)):
                offenders.append(f"{path.name}:{node.lineno}: {node.value[:60]!r}")
    assert offenders == []
    assert len(_modules()) > 20  # the scan reads the package, not an empty directory


def test_the_installer_package_never_reads_the_standard_input() -> None:
    offenders: list[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "input":
                offenders.append(f"{path.name}:{node.lineno}: input()")
            if isinstance(node, ast.Attribute) and node.attr in ("stdin", "isatty"):
                offenders.append(f"{path.name}:{node.lineno}: .{node.attr}")
    assert offenders == []


@pytest.mark.parametrize("missing", ["cause", "action"])
def test_a_problem_line_cannot_be_made_without_its_cause_and_action(missing: str) -> None:
    given = {"cause": "the cause", "action": "the action", missing: "  "}
    with pytest.raises(ValueError, match=missing):
        problem_lines("[failed]", "somewhere — something", cause=given["cause"], action=given["action"])
    with pytest.raises(ValueError, match=missing):
        Problem.warning("somewhere — something", cause=given["cause"], action=given["action"])
    with pytest.raises(ValueError, match=missing):
        InstallOutcome.failure("somewhere", "something", cause=given["cause"], action=given["action"])


def test_a_problem_line_carries_its_cause_and_action_lines_under_the_mark() -> None:
    lines = problem_lines("[different]", "place — it differs", cause="a is 1, expected 2", action="leave it",
                          detail=("more",))
    assert lines == ("[different] place — it differs", "    cause: a is 1, expected 2", "    action: leave it",
                     "    more")
