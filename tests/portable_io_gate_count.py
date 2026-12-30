"""The count behind the portable I/O gate: direct platform file I/O calls per src file, from the AST.

Counted, outside ``lnportableio``: ``os.open``; ``os.fdopen`` and builtin ``open`` calls whose mode is not binary;
attribute ``.open`` calls that show they open text — a mode string without ``b``, or an ``encoding``, ``newline`` or
``errors`` argument (other ``.open`` calls are not file opens); ``.read_text`` and ``.write_text`` calls;
``subprocess`` calls given ``text=``, ``universal_newlines=`` or ``encoding=``. A mode is binary when it is a string
constant of mode characters holding ``b``, or a conditional whose branches all are. Binary-mode opens and ``read_bytes``/``write_bytes`` translate
nothing on any platform and are not counted. The AST is read, nothing is imported, so module docs that name these
calls are not counted.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

PACKAGE = "lnportableio"
_TEXT_KEYWORDS = frozenset({"text", "universal_newlines", "encoding"})
_TEXT_OPEN_KEYWORDS = frozenset({"encoding", "newline", "errors"})
_MODE_CHARACTERS = frozenset("rwxabt+")


def _mode_string(node: ast.expr | None) -> str | None:
    """The mode a string constant spells, or ``None`` when *node* is not one (``"result"`` is not a mode)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value \
            and set(node.value) <= _MODE_CHARACTERS:
        return node.value
    return None


def _mode_is_binary(node: ast.expr | None) -> bool:
    if isinstance(node, ast.IfExp):
        return _mode_is_binary(node.body) and _mode_is_binary(node.orelse)
    mode = _mode_string(node)
    return mode is not None and "b" in mode


def _shows_text(call: ast.Call, mode: ast.expr | None) -> bool:
    if any(keyword.arg in _TEXT_OPEN_KEYWORDS for keyword in call.keywords):
        return True
    spelled = _mode_string(mode)
    return spelled is not None and "b" not in spelled


def _mode_of(call: ast.Call, position: int) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == "mode":
            return keyword.value
    return call.args[position] if len(call.args) > position else None


def _counted(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name) and func.id == "open":
        return None if _mode_is_binary(_mode_of(call, 1)) else "open (text mode)"
    if not isinstance(func, ast.Attribute):
        return None
    owner = func.value.id if isinstance(func.value, ast.Name) else None
    if owner == "os" and func.attr == "open":
        return "os.open"
    if owner == "os" and func.attr == "fdopen":
        return None if _mode_is_binary(_mode_of(call, 1)) else "os.fdopen (text mode)"
    if owner == "subprocess":
        if any(keyword.arg in _TEXT_KEYWORDS for keyword in call.keywords):
            return f"subprocess.{func.attr} (text)"
        return None
    if func.attr == "open":
        return ".open (text mode)" if _shows_text(call, _mode_of(call, 0)) else None
    if func.attr in ("read_text", "write_text"):
        return f".{func.attr}"
    return None


def direct_io_calls(root: Path) -> dict[str, list[tuple[int, str]]]:
    """``{relative path: [(line, kind), …]}`` for every counted call under *root* (a src directory)."""
    found: dict[str, list[tuple[int, str]]] = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if relative.split("/", 1)[0] == PACKAGE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = [(node.lineno, kind) for node in ast.walk(tree) if isinstance(node, ast.Call)
                 for kind in (_counted(node),) if kind is not None]
        if calls:
            found[relative] = sorted(calls)
    return found


def _has_encoding(call: ast.Call, position: int) -> bool:
    """Whether *call* names its text encoding: an ``encoding=`` keyword, or a positional at *position*."""
    return any(keyword.arg == "encoding" for keyword in call.keywords) or len(call.args) > position


def _encodingless(call: ast.Call) -> str | None:
    """A text read, write or child output that leaves the encoding to the platform's locale."""
    func = call.func
    if isinstance(func, ast.Name) and func.id == "open":
        mode = _mode_of(call, 1)
        return None if _mode_is_binary(mode) or _has_encoding(call, 3) else "open (no encoding)"
    if not isinstance(func, ast.Attribute):
        return None
    owner = func.value.id if isinstance(func.value, ast.Name) else None
    if owner == "os" and func.attr == "fdopen":
        return None if _mode_is_binary(_mode_of(call, 1)) or _has_encoding(call, 3) else "os.fdopen (no encoding)"
    if owner == "subprocess":
        texts = any(keyword.arg in ("text", "universal_newlines") for keyword in call.keywords)
        return f"subprocess.{func.attr} (text, no encoding)" if texts and not _has_encoding(call, 99) else None
    if func.attr == "open":
        mode = _mode_of(call, 0)
        shows_text = _mode_string(mode) is not None and "b" not in (_mode_string(mode) or "")
        return ".open (no encoding)" if shows_text and not _has_encoding(call, 2) else None
    if func.attr == "read_text":
        return None if _has_encoding(call, 0) else ".read_text (no encoding)"
    if func.attr == "write_text":
        return None if _has_encoding(call, 1) else ".write_text (no encoding)"
    return None


def encodingless_text_calls(root: Path) -> dict[str, list[tuple[int, str]]]:
    """``{relative path: [(line, kind), …]}`` for every text call under *root* (the tests tree) that names no
    encoding. Unlike :func:`direct_io_calls`, a call that names its encoding is not counted: the tests
    may open text directly, but never in the platform's locale encoding."""
    found: dict[str, list[tuple[int, str]]] = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = [(node.lineno, kind) for node in ast.walk(tree) if isinstance(node, ast.Call)
                 for kind in (_encodingless(node),) if kind is not None]
        if calls:
            found[relative] = sorted(calls)
    return found


def direct_io_counts(root: Path) -> dict[str, int]:
    return {relative: len(calls) for relative, calls in direct_io_calls(root).items()}


def kinds_of(root: Path) -> Counter[str]:
    return Counter(kind for calls in direct_io_calls(root).values() for _, kind in calls)
