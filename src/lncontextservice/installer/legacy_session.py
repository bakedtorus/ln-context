"""Recognise issued SessionStart shapes without freezing machine paths."""

from __future__ import annotations

import ast
import ntpath
import re
import shlex
from collections.abc import Mapping
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

from lncontextservice.installer.post_tool_merge import handler_is_issued, ms_crt_argv
from lncontextservice.installer.wiring_intent import WiringIntent


def _absolute(path: str) -> bool:
    return PureWindowsPath(path).is_absolute() or PurePosixPath(path).is_absolute()


def _same_path(left: str, right: str) -> bool:
    if PureWindowsPath(left).is_absolute():
        return ntpath.normcase(ntpath.normpath(left)) == ntpath.normcase(
            ntpath.normpath(right)
        )
    return left == right


def is_legacy_session(group: Any, intent: WiringIntent) -> bool:
    """Unknown fields, mixed modules, wrappers and user options fail closed."""
    if not isinstance(group, Mapping) or set(group) != {"matcher", "hooks"}:
        return False
    handlers = group["hooks"]
    if not isinstance(handlers, list) or len(handlers) != 1:
        return False
    handler = handlers[0]
    if not isinstance(handler, Mapping):
        return False
    fields = {
        k: v for k, v in handler.items() if k not in {"command", "commandWindows"}
    }
    if fields != {
        "type": "command",
        "timeout": 15,
        "statusMessage": "restoring work context from ln-context",
        "additionalContextLimit": 5000,
    }:
        return False
    command = handler.get("command")
    if not isinstance(command, str):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if len(tokens) != 4 or not tokens[0].startswith("PYTHONPATH=") or tokens[2] != "-m":
        return False
    source, interpreter, module = tokens[0][11:], tokens[1], tokens[3]
    shapes = {
        ("^compact$", "lncontextservice.hooks.session_start"),
        ("^compact$", "lncontextservice.hooks.codex_session_start"),
        ("^(startup|clear|compact)$", "lncontextservice.hooks.codex_session_start"),
    }
    if (
        not isinstance(group["matcher"], str)
        or (group["matcher"], module) not in shapes
    ):
        return False
    if not _absolute(source) or not _absolute(interpreter):
        return False
    if not re.fullmatch(
        r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?",
        PureWindowsPath(interpreter).name,
        re.IGNORECASE,
    ):
        return False
    if not handler_is_issued(handler, module):
        return False
    if "commandWindows" not in handler:
        return True
    windows = handler["commandWindows"]
    if not isinstance(windows, str):
        return False
    argv = ms_crt_argv(windows)
    if not argv or not _same_path(argv[0], interpreter):
        return False
    # Never erase a caller's custom cache during a whole-group migration.
    caches = [
        arg.removeprefix("pycache_prefix=")
        for arg in argv
        if arg.startswith("pycache_prefix=")
    ]
    allowed = {
        intent.bytecode_cache,
        intent.runtime_bytecode_cache(),
    }
    if any(not any(_same_path(cache, value) for value in allowed) for cache in caches):
        return False
    if "-c" in argv:
        try:
            tree = ast.parse(argv[argv.index("-c") + 1])
            call = tree.body[1]
            if not isinstance(call, ast.Expr) or not isinstance(call.value, ast.Call):
                return False
            root = ast.literal_eval(call.value.args[1])
            return isinstance(root, str) and _same_path(root, source)
        except (ValueError, SyntaxError, IndexError, TypeError):
            return False
    return argv[-2:] == ["-m", module]
