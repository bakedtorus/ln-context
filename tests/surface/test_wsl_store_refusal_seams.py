"""the seams its own tests leave out: the main checkout's candidate and the carriers of the reason.

The WSL share is a Windows path form, so on this machine ``wsl_share_of`` is stood in by answering only for the chosen
store directory; the discovery, git and the MCP refusal are the real ones.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from git_layouts import repository, stand_store, worktree_of

from lncontext.store import store_discovery
from lncontextservice.surface.mcp_server import _store_absent_refusal
from lncontext.store.store_discovery import ABSENT_ON_WSL_FILE_SYSTEM, discover_store


def _share_at(monkeypatch: pytest.MonkeyPatch, directory: Path) -> None:
    on_share = str(directory)
    monkeypatch.setattr(store_discovery, "wsl_share_of",
                        lambda path: ("Ubuntu", "/root/main/.ln_context") if path == on_share else None)


def test_a_worktree_whose_main_checkout_store_is_on_the_share_is_refused_with_the_main_checkout(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """The main checkout's .ln_context is the second candidate, and it is judged the same way."""
    main = repository(tmp_path / "main")
    store = stand_store(main).resolve()
    side = worktree_of(main, tmp_path / "side")
    _share_at(monkeypatch, store)
    with caplog.at_level(logging.ERROR, logger=store_discovery.__name__):
        resolution = discover_store(side)
    assert not resolution.found() and resolution.directory is None
    assert resolution.absence_reason == ABSENT_ON_WSL_FILE_SYSTEM
    assert resolution.halted_at == str(store)
    assert resolution.main_checkout == str(main.resolve())
    assert resolution.repair_first()
    assert any("why=store_on_wsl_file_system" in record.getMessage() for record in caplog.records)


def test_the_main_checkout_store_off_the_share_is_still_chosen_from_the_worktree(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main = repository(tmp_path / "main")
    store = stand_store(main).resolve()
    side = worktree_of(main, tmp_path / "side")
    _share_at(monkeypatch, tmp_path / "elsewhere")
    resolution = discover_store(side)
    assert resolution.found() and resolution.directory == str(store)


def test_the_mcp_refusal_for_the_reason_carries_the_statement_and_no_founding_command(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The reason is in REPAIR_FIRST_REASONS, so the MCP refusal prescribes no command that stands a store."""
    project = tmp_path / "project"
    store = stand_store(project).resolve()
    _share_at(monkeypatch, store)
    resolution = discover_store(project)
    refusal = _store_absent_refusal(resolution.statement(), resolution.absence_reason)
    text = repr(refusal)
    assert "remedy_command" not in text, text
    assert ABSENT_ON_WSL_FILE_SYSTEM in text and "WSL's file system" in text, text
