"""Static gate: no `with sqlite3.connect(...)` anywhere, and no hard-coded `dir="/tmp"` in tests.

`with sqlite3.connect(...) as db` only ends the transaction; it does not close the connection. The connection then
lives in a cycle with its statement cache and keeps its file handle until a cyclic collection runs, and on Windows
the teardown unlink of that file fails with WinError 32. The closing form is
`with closing(sqlite3.connect(...)) as db, db`, or a name bound in the function and closed there. This gate refuses
every `with` item whose context expression is a call to `sqlite3.connect` (under any alias of the module) or to a
`connect` name imported from sqlite3, in src/ and tests/. It checks that one shape only; whether a caller closes a
connection a helper returned is measured by the gc-off Windows run, not here.

The short temp parent for socket roots is chosen by tests/short_temp_parent.py ("/tmp" on POSIX,
tempfile.gettempdir on Windows). A string "/tmp" given as `dir=` to a tempfile function in tests/
stops on Windows at setup, so the gate refuses it too.

This file imports no test module and no test support module: removing it leaves every other test as it was.
The scan reads files with `ast`; nothing is imported or executed.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Callable, Iterable, List

REPOSITORY = Path(__file__).resolve().parents[1]
SCANNED_FOR_CONNECT = (REPOSITORY / "src", REPOSITORY / "tests")
SCANNED_FOR_TEMP_DIR = (REPOSITORY / "tests",)
TEMPFILE_FUNCTIONS = frozenset({"TemporaryDirectory", "mkdtemp", "mkstemp", "NamedTemporaryFile", "TemporaryFile",
                                "SpooledTemporaryFile"})


def _module_aliases(tree: ast.AST, module: str) -> set[str]:
    return {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
            for alias in node.names if alias.name == module}


def _imported_names(tree: ast.AST, module: str, names: Iterable[str]) -> set[str]:
    wanted = frozenset(names)
    return {alias.asname or alias.name for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == module and node.level == 0
            for alias in node.names if alias.name in wanted}


def _calls_named(call: ast.expr, modules: set[str], names: set[str], attributes: frozenset[str]) -> bool:
    if not isinstance(call, ast.Call):
        return False
    function = call.func
    if isinstance(function, ast.Attribute):
        return (function.attr in attributes and isinstance(function.value, ast.Name)
                and function.value.id in modules)
    return isinstance(function, ast.Name) and function.id in names


def unclosed_connect_lines(source: str, filename: str = "<source>") -> List[int]:
    """Line numbers of `with` items whose context expression calls sqlite3.connect."""
    tree = ast.parse(source, filename)
    modules = _module_aliases(tree, "sqlite3")
    names = _imported_names(tree, "sqlite3", ("connect",))
    return sorted(item.context_expr.lineno for node in ast.walk(tree) if isinstance(node, (ast.With, ast.AsyncWith))
                  for item in node.items
                  if _calls_named(item.context_expr, modules, names, frozenset({"connect"})))


def hard_coded_tmp_dir_lines(source: str, filename: str = "<source>") -> List[int]:
    """Line numbers of tempfile calls given the string "/tmp" as dir=."""
    tree = ast.parse(source, filename)
    modules = _module_aliases(tree, "tempfile")
    names = _imported_names(tree, "tempfile", TEMPFILE_FUNCTIONS)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _calls_named(node, modules, names, TEMPFILE_FUNCTIONS):
            for keyword in node.keywords:
                value = keyword.value
                if (keyword.arg == "dir" and isinstance(value, ast.Constant) and isinstance(value.value, str)
                        and value.value.rstrip("/") == "/tmp"):
                    found.append(value.lineno)
    return sorted(found)


def _scan(roots: Iterable[Path], finder: Callable[[str, str], List[int]]) -> List[str]:
    sites = []
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            for line in finder(path.read_text(encoding="utf-8"), str(path)):
                sites.append(f"{path.relative_to(REPOSITORY).as_posix()}:{line}")
    return sites


def test_no_with_statement_opens_a_sqlite_connection_it_does_not_close() -> None:
    sites = _scan(SCANNED_FOR_CONNECT, unclosed_connect_lines)
    assert not sites, ("`with sqlite3.connect(...)` does not close the connection; use "
                       "`with closing(sqlite3.connect(...)) as db, db`:\n" + "\n".join(sites))


def test_no_test_hard_codes_tmp_as_a_temporary_parent() -> None:
    sites = _scan(SCANNED_FOR_TEMP_DIR, hard_coded_tmp_dir_lines)
    assert not sites, ('dir="/tmp" does not exist on Windows; use short_temp_parent() from '
                       "tests/short_temp_parent.py:\n" + "\n".join(sites))


# ── The finders on small sources: each refused shape, and the shapes that pass.

def test_finder_refuses_the_with_form_under_every_import_shape() -> None:
    source = (
        "import sqlite3\n"
        "import sqlite3 as lite\n"
        "from sqlite3 import connect\n"
        "from sqlite3 import connect as open_db\n"
        "with sqlite3.connect('a') as db:\n"
        "    pass\n"
        "with lite.connect('a') as db, open('x') as f:\n"
        "    pass\n"
        "with connect('a') as db:\n"
        "    pass\n"
        "async def f():\n"
        "    async with open_db('a') as db:\n"
        "        pass\n"
    )
    assert unclosed_connect_lines(source) == [5, 7, 9, 12]


def test_finder_passes_the_closing_forms_and_other_connects() -> None:
    source = (
        "import sqlite3\n"
        "from contextlib import closing\n"
        "with closing(sqlite3.connect('a')) as db, db:\n"
        "    pass\n"
        "db = sqlite3.connect('a')\n"
        "db.close()\n"
        "with socket.connect('a') as s:\n"
        "    pass\n"
    )
    assert unclosed_connect_lines(source) == []


def test_finder_refuses_tmp_given_to_tempfile_functions_only() -> None:
    source = (
        "import tempfile\n"
        "import tempfile as tf\n"
        "from tempfile import mkdtemp\n"
        "tempfile.TemporaryDirectory(prefix='p', dir='/tmp')\n"
        "tf.mkstemp(dir='/tmp/')\n"
        "mkdtemp(dir=\"/tmp\")\n"
        "tempfile.TemporaryDirectory(dir=short_temp_parent())\n"
        "run(cwd='/tmp', dir='/tmp')\n"
        "tempfile.TemporaryDirectory(dir='/tmp/sub')\n"
    )
    assert hard_coded_tmp_dir_lines(source) == [4, 5, 6]
