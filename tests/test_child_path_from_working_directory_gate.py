"""Gate: no test builds a child process's import path from the working directory.

A test that starts a child Python process and gives it ``PYTHONPATH`` (or a ``sys.path`` entry) built from
``Path.cwd`` or ``os.getcwd`` passes only when pytest runs from the repository root: run from ``tests/``, the child
cannot import ``lncontext``. The source tree is found from the test file's own place instead
(``Path(__file__).resolve.parents[N] / "src"``).

The gate reads every Python file under ``tests/`` with :mod:`ast` (docstrings and comments are not code) and reports
a working-directory call that becomes a child's import path — the value assigned to ``env["PYTHONPATH"]``, the value
of a ``"PYTHONPATH"`` dict key or keyword, an argument of ``sys.path.insert``/``append``/``extend`` — and the
expression ``<working directory> / "src"`` anywhere. :func:`working_directory_child_paths` takes the directory as an argument,
so the gate's own test proves it on a file it writes.
"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent


def _is_working_directory_call(node: ast.AST) -> bool:
    """``Path.cwd`` (also ``pathlib.Path.cwd``) or ``os.getcwd``."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    owner, name = node.func.value, node.func.attr
    if name == "cwd":
        return (isinstance(owner, ast.Name) and owner.id == "Path") or (
            isinstance(owner, ast.Attribute) and owner.attr == "Path")
    return name == "getcwd" and isinstance(owner, ast.Name) and owner.id == "os"


def _is_source_under_working_directory(node: ast.AST) -> bool:
    return (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
            and _is_working_directory_call(node.left)
            and isinstance(node.right, ast.Constant) and node.right.value == "src")


def _calls_working_directory(node: ast.AST | None) -> bool:
    return node is not None and any(_is_working_directory_call(inner) for inner in ast.walk(node))


def _is_pythonpath_key(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value == "PYTHONPATH"


def _child_path_lines(tree: ast.AST) -> set[int]:
    """The lines where a working-directory call becomes a child's import path, or ``<working directory> / "src"``."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if _is_source_under_working_directory(node):
            lines.add(node.lineno)
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if (any(isinstance(target, ast.Subscript) and _is_pythonpath_key(target.slice) for target in targets)
                    and _calls_working_directory(node.value)):
                lines.add(node.lineno)
        elif isinstance(node, ast.Dict):
            if any(_is_pythonpath_key(key) and _calls_working_directory(value)
                   for key, value in zip(node.keys, node.values)):
                lines.add(node.lineno)
        elif isinstance(node, ast.Call):
            if any(keyword.arg == "PYTHONPATH" and _calls_working_directory(keyword.value)
                   for keyword in node.keywords):
                lines.add(node.lineno)
            function = node.func
            # sys.path.insert / append / extend with a working-directory argument.
            if (isinstance(function, ast.Attribute) and function.attr in ("insert", "append", "extend")
                    and isinstance(function.value, ast.Attribute) and function.value.attr == "path"
                    and isinstance(function.value.value, ast.Name) and function.value.value.id == "sys"
                    and any(_calls_working_directory(argument) for argument in node.args)):
                lines.add(node.lineno)
    return lines


def working_directory_child_paths(directory: Path) -> list[str]:
    """``<file>:<line>: <source line>`` for every working-directory child path under *directory*."""
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        if "cwd" not in text:
            continue
        lines = text.splitlines()
        found += [f"{path.relative_to(directory)}:{line}: {lines[line - 1].strip()}"
                  for line in sorted(_child_path_lines(ast.parse(text, filename=str(path))))]
    return found


def test_no_test_builds_a_child_import_path_from_the_working_directory():
    found = working_directory_child_paths(TESTS)
    assert found == [], ("child import paths built from the working directory — compute them from the test file "
                         "(Path(__file__).resolve().parents[N] / 'src'):\n" + "\n".join(found))


def test_the_gate_reports_each_shape_and_passes_the_file_side_form(tmp_path):
    (tmp_path / "test_child.py").write_text(
        '"""Path.cwd() / "src" in a docstring is not code."""\n'
        "import os\n"
        "import sys\n"
        "from pathlib import Path\n"
        "SOURCE = Path.cwd() / \"src\"\n"
        "env = {}\n"
        "env[\"PYTHONPATH\"] = os.pathsep.join([str(os.getcwd()), 'x'])\n"
        "sys.path.insert(0, str(Path.cwd()))\n"
        "child = dict(PYTHONPATH=os.getcwd())\n"
        "state = {\"cwd\": os.getcwd(), \"pythonpath\": os.environ.get(\"PYTHONPATH\", \"\")}\n"
        "GOOD = Path(__file__).resolve().parents[3] / \"src\"\n"
        "env[\"PYTHONPATH\"] = str(GOOD)\n",
        encoding="utf-8")
    # The child's own record of its working directory (line 10) is no import path.
    assert [entry.split(":")[1] for entry in working_directory_child_paths(tmp_path)] == ["5", "7", "8", "9"]
