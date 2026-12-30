"""A whole file is replaced through lnportableio.replacing_file; os.replace elsewhere names its reason.

The gate reads src with ``ast`` and finds every ``os.replace`` call as ``file::function``. Outside ``lnportableio``
each must stand in :data:`ALLOWED` — an os.replace that is not a whole replacement of data this code holds, with the
reason. A new hand-made whole replacement fails here: write it with ``replace_bytes``/``replace_text``. An allowed
place that is gone fails too, so the list never names what is not there.
"""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

ALLOWED = {
    # The staged centroid file is written by another writer (the index build) and only named here.
    "lnsealedrecord/index_layout.py::install_centroids": "names a file another writer staged",
    # The staged config is compared with the file read before; a change in between replaces nothing.
    "lncontextservice/installer/codex_wiring.py::_rewire": "a compare-before-replace step sits between the write and the rename",
}


def os_replace_places(src: Path) -> list[str]:
    """``file::function`` of every ``os.replace(...)`` call under *src*, outside ``lnportableio``."""
    found = []
    for path in sorted(src.rglob("*.py")):
        relative = path.relative_to(src).as_posix()
        if relative.startswith("lnportableio/") or ".egg-info/" in relative:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "replace"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "os"):
                inside = [f for f in functions if f.lineno <= node.lineno <= (f.end_lineno or f.lineno)]
                name = min(inside, key=lambda f: (f.end_lineno or f.lineno) - f.lineno).name if inside else "<module>"
                found.append(f"{relative}::{name}")
    return found


def test_os_replace_in_src_is_only_in_lnportableio_and_the_allowed_places() -> None:
    places = os_replace_places(SRC)
    stray = sorted(set(places) - set(ALLOWED))
    assert not stray, "write these with lnportableio.replacing_file, or add them to ALLOWED with the reason: " + \
        ", ".join(stray)
    gone = sorted(set(ALLOWED) - set(places))
    assert not gone, "these allowed places have no os.replace any more — take them off ALLOWED: " + ", ".join(gone)


def test_the_gate_finds_a_planted_hand_made_replacement(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "bad.py").write_text(textwrap.dedent('''
        """os.replace(a, b) in a doc is not a call."""
        import os

        def write(path, temporary):
            os.replace(temporary, path)

        class Store:
            def save(self):
                def inner():
                    os.replace("a", "b")
                inner()

        "x".replace("a", "b")
    '''), encoding="utf-8")
    (tmp_path / "lnportableio").mkdir()
    (tmp_path / "lnportableio" / "replacing_file.py").write_text("import os\nos.replace('a', 'b')\n",
                                                                  encoding="utf-8")
    assert os_replace_places(tmp_path) == ["pkg/bad.py::write", "pkg/bad.py::inner"]
