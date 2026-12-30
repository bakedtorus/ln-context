"""A backup made before the definition is the only one a project has until it exports again.

The command that pours a backup into an empty store refuses it and names no way on. Merging it is a way
(``plan_recovery_merge`` with the person's answers), but the refusal does not say so.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Tuple

from surface_stage import CONCEPT, SurfaceStage
from test_recovery_stage_merge import Opened, _as_old_backup, _export
from test_recovery_stage_merge import opened as opened  # noqa: PLC0414

SRC = Path(__file__).resolve().parents[2] / "src"


def _poured(target: Path, backup: Path) -> Tuple[int, str]:
    target.parent.mkdir(parents=True)
    done = subprocess.run(
        [sys.executable, "-m", "lncontext.archive.cli", "import", str(target), str(backup)],
        capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONPATH": str(SRC)}, check=False,
    )
    return done.returncode, done.stdout + done.stderr


def _store(opened: Opened) -> SurfaceStage:
    stage = opened("home")
    stage.number_of("결정", CONCEPT, stage.generation())
    return stage


def test_a_backup_of_this_version_is_poured(opened: Opened, tmp_path: Path) -> None:
    code, told = _poured(tmp_path / "new" / "store.sqlite3", _export(_store(opened)))
    assert code == 0, told


def test_a_backup_from_before_the_definition_is_poured_or_told_the_way_on(opened: Opened, tmp_path: Path) -> None:
    old = _as_old_backup(_export(_store(opened)), tmp_path / "old")
    code, told = _poured(tmp_path / "poured" / "store.sqlite3", old)
    last = told.strip().splitlines()[-1]
    assert code == 0 or "plan_recovery_merge" in last, last
