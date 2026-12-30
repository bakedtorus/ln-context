"""The sqlite closing gate imports the standard library only, and no file imports the gate."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
TESTS_ROOT = REPOSITORY / "tests"
GATE = TESTS_ROOT / "test_sqlite_connection_closing_gate.py"
GATE_MODULE = GATE.stem


def _imported_modules(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.add("." * node.level + (node.module or ""))
    return found


def test_the_gate_imports_the_standard_library_only() -> None:
    imported = _imported_modules(ast.parse(GATE.read_text(encoding="utf-8")))
    outside = {name for name in imported if name.split(".")[0] not in sys.stdlib_module_names}
    assert not outside, outside


def test_no_file_imports_the_gate() -> None:
    importers = []
    for root in (REPOSITORY / "src", TESTS_ROOT):
        for path in sorted(root.rglob("*.py")):
            names = _imported_modules(ast.parse(path.read_text(encoding="utf-8")))
            if any(name.split(".")[-1] == GATE_MODULE for name in names):
                importers.append(path.relative_to(REPOSITORY).as_posix())
    assert not importers, importers
