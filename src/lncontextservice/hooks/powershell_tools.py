"""A literal Get/Set/Add-Content subset, not a PowerShell interpreter.

No execution, filesystem access, variable expansion or diagnostic input echo.
Read operands remain candidates. A write is eligible for success evidence only
with -ErrorAction Stop; ordinary PowerShell errors can be non-terminating.
"""

from __future__ import annotations

from dataclasses import dataclass
import ntpath
import posixpath
from pathlib import PureWindowsPath


@dataclass(frozen=True)
class _Word:
    value: str
    quoted: bool = False


def literal_words(command: str) -> tuple[_Word, ...]:
    if not isinstance(command, str) or len(command) > 100000:
        raise ValueError("Missing or oversized PowerShell command")
    if any(ord(char) < 32 and char != "\t" for char in command):
        raise ValueError("Multiline/control input is not a literal command")
    words = []
    offset = 0
    while offset < len(command):
        if command[offset].isspace():
            offset += 1
            continue
        quote = command[offset] if command[offset] in "'\"" else ""
        value = []
        if quote:
            offset += 1
            while offset < len(command):
                char = command[offset]
                offset += 1
                if char == quote:
                    if offset < len(command) and command[offset] == quote:
                        value.append(quote)
                        offset += 1
                        continue
                    break
                if quote == '"' and char in "$`":
                    raise ValueError("Expandable PowerShell strings are unsupported")
                value.append(char)
            else:
                raise ValueError("Unterminated PowerShell quote")
            if offset < len(command) and not command[offset].isspace():
                raise ValueError("Mixed quoted/unquoted operands are unsupported")
        else:
            while offset < len(command) and not command[offset].isspace():
                char = command[offset]
                if char in "'\"$`;|&<>(){}[]@#,\u2018\u2019\u201c\u201d":
                    raise ValueError("PowerShell expression/compound syntax is unsupported")
                value.append(char)
                offset += 1
        words.append(_Word("".join(value), bool(quote)))
    return tuple(words)


@dataclass(frozen=True)
class ContentCommand:
    path: str
    writing: bool
    error_stop: bool


def parse_content_command(command: str) -> ContentCommand:
    words = literal_words(command)
    if not words or words[0].quoted:
        raise ValueError("No supported PowerShell cmdlet")
    name = words[0].value.lower()
    prefix = "microsoft.powershell.management\\"
    if name.startswith(prefix):
        name = name[len(prefix):]
    if name not in {"get-content", "set-content", "add-content"}:
        raise ValueError("Unsupported PowerShell cmdlet")
    writing = name != "get-content"
    switches = {"force", "nonewline", "passthru"} if writing else {"force", "raw"}
    valued = {"path", "literalpath", "encoding", "erroraction"}
    valued |= {"value"} if writing else {"totalcount", "tail", "readcount"}
    parameters: dict[str, str] = {}
    offset = 1
    while offset < len(words):
        word = words[offset]
        offset += 1
        if not word.quoted and word.value.startswith("-"):
            key = word.value[1:].lower()
            if key in switches:
                value = "true"
            elif key in valued and offset < len(words):
                operand = words[offset]
                offset += 1
                if not operand.quoted and operand.value.startswith("-"):
                    raise ValueError("Missing PowerShell parameter value")
                value = operand.value
            else:
                # Includes WhatIf, Confirm, Wait, Stream, aliases and abbreviations.
                raise ValueError("Unsupported PowerShell parameter")
        else:
            key = "path" if "path" not in parameters else "value"
            if key == "value" and not writing:
                raise ValueError("Multiple PowerShell file operands")
            value = word.value
        literal = key == "literalpath"
        if literal:
            key = "path"
            parameters["literal"] = "true"
        if key in parameters:
            raise ValueError("Duplicate/ambiguous PowerShell parameter")
        parameters[key] = value
    path = parameters.get("path", "")
    if not path.strip() or (writing and "value" not in parameters):
        raise ValueError("Missing PowerShell path or value")
    if "literal" not in parameters and any(char in path for char in "*?[]"):
        raise ValueError("Wildcard PowerShell paths are unsupported")
    for key in {"totalcount", "tail", "readcount"} & parameters.keys():
        if not parameters[key].isascii() or not parameters[key].isdigit():
            raise ValueError("A literal non-negative count is required")
    action = parameters.get("erroraction", "continue").lower()
    if action not in {"stop", "continue", "silentlycontinue", "ignore"}:
        raise ValueError("Unsupported PowerShell error action")
    _validate_path(path)
    return ContentCommand(path, writing, action == "stop")


def _validate_path(path: str) -> None:
    win = PureWindowsPath(path)
    if path.startswith("~") or "::" in path or path.startswith(("\\\\?\\", "\\\\.\\")):
        raise ValueError("Provider/home/device paths are unsupported")
    remainder = path[2:] if len(path) >= 2 and path[0].isascii() and path[0].isalpha() and path[1] == ":" else path
    if ":" in remainder or (win.drive and not win.is_absolute()):
        raise ValueError("Provider, alternate-stream or drive-relative path")
    if path.startswith("\\") and not win.drive:
        raise ValueError("A root-relative path needs unknown drive state")


def absolute_path(path: str, cwd: str, *, windows: bool) -> str:
    """String-only normalization for the hook's native filesystem."""
    _validate_path(path)
    flavour = ntpath if windows else posixpath
    if windows:
        if PureWindowsPath(path).is_absolute():
            return ntpath.normpath(path)
        if path.startswith("/") or not PureWindowsPath(cwd).is_absolute():
            raise ValueError("No absolute Windows execution directory")
    else:
        if PureWindowsPath(path).drive or "\\" in path:
            raise ValueError("Windows operand on a non-Windows filesystem")
        if posixpath.isabs(path):
            return posixpath.normpath(path)
        if not posixpath.isabs(cwd):
            raise ValueError("No absolute execution directory")
    return flavour.normpath(flavour.join(cwd, path))
