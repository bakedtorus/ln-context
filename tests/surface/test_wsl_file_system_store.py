"""Windows refuses a local store on WSL's file system before anything opens it — the design.

The WSL share is a Windows path form (``\\\\wsl.localhost\\<distro>\\…``), so on this machine the judgement is stood in by
answering ``wsl_share_of`` for the chosen store directory; everything else is the real discovery over real directories.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest
from git_layouts import stand_store

from lncontext.store import store_discovery
from lncontext.store.store_discovery import (
    ABSENT_ON_WSL_FILE_SYSTEM,
    discover_store,
    founding_refused,
)

SOURCE = Path(__file__).resolve().parents[2] / "src"


def _share_at(monkeypatch: pytest.MonkeyPatch, directory: Path) -> None:
    on_share = str(directory)
    monkeypatch.setattr(store_discovery, "wsl_share_of",
                        lambda path: ("Ubuntu", "/root/project/.ln_context") if path == on_share else None)


def test_a_local_store_on_wsl_file_system_is_refused_with_the_reason_and_the_way(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    project = tmp_path / "project"
    store = stand_store(project).resolve()
    _share_at(monkeypatch, store)
    with caplog.at_level(logging.ERROR, logger=store_discovery.__name__):
        resolution = discover_store(project)
    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_ON_WSL_FILE_SYSTEM and resolution.halted_at == str(store)
    assert founding_refused(resolution.absence_reason)
    statement = resolution.statement()
    assert "WSL's file system" in statement and "inside WSL" in statement
    assert "no store is created there" in statement
    assert any("why=store_on_wsl_file_system" in record.getMessage() for record in caplog.records)


def test_a_local_store_off_the_share_opens_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    store = stand_store(project).resolve()
    _share_at(monkeypatch, tmp_path / "elsewhere")
    resolution = discover_store(project)
    assert resolution.found() and resolution.directory == str(store)


def test_the_wsl_share_is_judged_only_in_wsl_link_path() -> None:
    """no module but wsl_link_path compiles a pattern that names the WSL share."""
    found = []
    for path in SOURCE.rglob("*.py"):
        if path.name == "wsl_link_path.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "compile"
                    and any(isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "wsl" in arg.value.lower()
                            for arg in node.args)):
                found.append(f"{path.relative_to(SOURCE)}:{node.lineno}")
    assert found == []
