"""No signal handling around the exclusive create — the installer reaches it through one function.

No module of the installer (:mod:`installer_tree`) imports ``signal``; nowhere in src is there a ``deferred_signals`` module or an
import of one; the redirect write reaches the create through ``lnportableio.exclusive_file`` alone.
"""

from __future__ import annotations

from installer_tree import installer_modules
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"


def _imported(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.add(str(node.module))
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def test_no_installer_module_imports_signal_handling() -> None:
    found = {}
    for path in installer_modules(SRC):
        hits = sorted(name for name in _imported(path)
                      if name.split(".")[0] == "signal" or name.split(".")[-1] == "deferred_signals")
        if hits:
            found[str(path.relative_to(SRC))] = hits
    assert found == {}, found


def test_the_redirect_write_reaches_the_exclusive_create() -> None:
    assert "lnportableio.exclusive_file.create_text_exclusively" in _imported(SRC / "lncontextservice" / "installer" / "project_wiring.py")


def test_src_holds_no_signal_deferral() -> None:
    assert sorted(SRC.rglob("deferred_signals.py")) == []
    found = sorted(str(path.relative_to(SRC)) for path in SRC.rglob("*.py")
                   if any(name.split(".")[-1] == "deferred_signals" for name in _imported(path)))
    assert found == [], found
