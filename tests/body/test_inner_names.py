"""The inside handles identities only.

The design ends when a gate holds that no conversion stands outside the two doors. The gates built look for an
identity that leaks out and for an imported name; none looks for an inner module that turns an identity into a name.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Set

SRC = Path(__file__).resolve().parents[2] / "src"
# The definition itself, and what the preview and the merge screens show: the places the design lets hold both.
_HOLD_BOTH = {
    "lncontext/body/process_definition.py", "lncontext/body/role_table.py", "lncontext/body/stage_definition.py",
    "lncontext/body/stage_definition_change.py", "lncontext/body/stage_definition_migration.py",
    "lncontext/recovery/stage_matching.py",
}


def _converters() -> Set[str]:
    found: Set[str] = set()
    for inner in ("lncontext/body", "lncontext/recovery"):
        for path in sorted((SRC / inner).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "name_of":
                    found.add(path.relative_to(SRC).as_posix())
    return found


def test_the_look_finds_the_places_that_hold_both() -> None:
    assert (SRC / "lncontext/body/supersession_validation.py").exists()
    assert all((SRC / one).exists() for one in _HOLD_BOTH)


# Inner modules that compose prose: a name stands inside a sentence there, so each is an exit of its own.
# The recovery merge and its review name the stage of a parent over its child cap in the refusal's places.
_PROSE_EXITS = {
    "lncontext/body/supersession_validation.py", "lncontext/body/todo_map.py", "lncontext/recovery/bundle_planner.py",
    "lncontext/recovery/merge_op.py", "lncontext/recovery/review_frontier.py",
}


def test_the_only_inner_modules_that_turn_an_identity_into_a_name_are_the_named_exits() -> None:
    assert _converters() - _HOLD_BOTH == _PROSE_EXITS
