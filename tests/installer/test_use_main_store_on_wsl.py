"""the installer's project layer at a worktree whose main checkout's store is on WSL's share.

The store place check refuses only a new local store. With --use-main-store the store discovery check meets the new reason instead;
its action line carries WSL's way. ``wsl_share_of`` is stood in for the main checkout's store directory only.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

from lncontextservice.installer import project_layer
from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.output_sections import ERRORS_TITLE, sections_of
from lninstallbase.problem_report import ACTION_LABEL, CAUSE_LABEL
from lninstallbase.installer_names import USE_MAIN_STORE
from lncontext.store import store_discovery
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


def test_use_main_store_at_a_main_store_on_the_share_is_refused_before_any_write_and_names_the_reason(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    assert cli.main([PROJECT_VERB], sink=io.StringIO(), cwd=main, run_log_directory=tmp_path / "logs") == 0
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", str(side), "-b", "side")
    on_share = str((main / STORE_DIRECTORY_NAME).resolve())
    monkeypatch.setattr(store_discovery, "wsl_share_of",
                        lambda path: ("Ubuntu", "/root/main/.ln_context") if path == on_share else None)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, USE_MAIN_STORE], sink=sink, cwd=side, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 1, text
    errors = sections_of(text).split(ERRORS_TITLE, 1)[1].splitlines()
    index = next(i for i, line in enumerate(errors) if line.startswith(f"[failed] {project_layer.STORE_DISCOVERY_CHECK_WHERE}"))
    cause, action = errors[index + 1].strip(), errors[index + 2].strip()
    assert cause.startswith(CAUSE_LABEL) and "WSL's file system" in cause, errors
    # the action line is WSL's way, the same words as the new-store refusal
    assert action == f"{ACTION_LABEL} {project_layer.WSL_FILE_SYSTEM_ACTION}", errors
    assert "a .ln_context/ of its own" not in action, errors
    assert not (side / "CLAUDE.md").exists() and not (side / STORE_DIRECTORY_NAME).exists()
