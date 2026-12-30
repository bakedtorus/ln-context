"""Every read-only opening of an lnctx store goes through lnportableio.sqlite_read_only.

A ``mode=ro`` connection made anywhere else leaves -wal and -shm beside a store whose owner is closed, and fails in a
directory the account cannot write. The gate reads every string a module of the lnctx packages builds — plain strings
and the literal parts of f-strings, docstrings left out — and names any that carries ``mode=ro``.

Its violation case is a success test: a throwaway tree with one such opening is named by the gate, and
the real tree passes.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import List, Set

SRC = Path(__file__).resolve().parents[1] / "src"
LNCTX_PACKAGES = ("lncontext", "lncontextservice", "lnsealedrecord", "lnhermes")
THE_ONE_PLACE = Path("lnportableio") / "sqlite_read_only.py"
URI_FLAG = "mode=ro"


def _docstrings(tree: ast.AST) -> Set[int]:
    found: Set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def read_only_openings(root: Path, packages: tuple = LNCTX_PACKAGES) -> List[str]:
    """``file:line`` of every string under *root*'s *packages* that carries the read-only URI flag."""
    found: List[str] = []
    for package in packages:
        for path in sorted((root / package).rglob("*.py")):
            if path.relative_to(root) == THE_ONE_PLACE:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            skipped = _docstrings(tree)
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped
                        and URI_FLAG in node.value):
                    found.append(f"{path.relative_to(root).as_posix()}:{node.lineno}")
    return found


def test_no_lnctx_module_opens_a_store_read_only_by_itself() -> None:
    assert read_only_openings(SRC) == []


def test_the_gate_names_an_opening_built_outside_the_one_place(tmp_path: Path) -> None:
    package = tmp_path / "lncontext"
    package.mkdir()
    (package / "clean.py").write_text(
        '"""Opens with ``mode=ro`` only through lnportableio."""\n'
        "from lnportableio.sqlite_read_only import read_read_only\n", encoding="utf-8")
    assert read_only_openings(tmp_path, ("lncontext",)) == []
    (package / "reader.py").write_text(
        "import sqlite3\n"
        "def read(path):\n"
        '    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)\n', encoding="utf-8")
    assert read_only_openings(tmp_path, ("lncontext",)) == ["lncontext/reader.py:3"]
