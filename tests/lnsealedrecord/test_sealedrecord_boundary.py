"""lnsealedrecord는 표준 라이브러리, numpy, lnportableio와 자기 자신만 import 한다.

lncontext가 이 패키지를 import 하고 이 패키지는 lncontext를 import 하지 않는다. 계산은 ast로 하므로 import 부작용이 없다.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "lnsealedrecord"


def _imported_roots() -> dict:
    found = {}
    for path in sorted(PACKAGE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                found.setdefault(name.split(".")[0], set()).add(path.name)
    return found


ALLOWED = {"lnsealedrecord", "numpy", "lnportableio", "__future__"}


def test_the_package_imports_only_the_standard_library_numpy_and_lnportableio() -> None:
    roots = _imported_roots()
    foreign = {
        root: files
        for root, files in roots.items()
        if root not in ALLOWED and root not in sys.stdlib_module_names
    }
    assert foreign == {}


def test_no_upper_layer_is_named() -> None:
    roots = _imported_roots()
    assert not {"lncontext", "lncontextservice", "lnhermes"} & set(roots)
