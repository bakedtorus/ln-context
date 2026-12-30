"""A backup that holds its definition needs nothing beside the store.

README 4.3 says ``domain.json`` is read once, when an older store is moved, and never again; git keeps the file in the
project after that. The design leaves the answer file unread for such a backup.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Optional

import pytest
from test_old_backup_poured import _picture
from test_recovery_stage_merge import Opened, _export
from test_recovery_stage_merge import opened as opened  # noqa: PLC0414
from test_old_backup_names import FOREIGN, KOREAN, _file, _named

from lncontext.archive.cli import IMPORT
from lncontext.archive.cli import main as archive_main
from lncontext.store.store_qualification import DOMAIN_FILE_NAME


def _poured(opened: Opened, tmp_path: Path, beside: Optional[str]) -> tuple[int, str]:
    home, concept = _named(opened, FOREIGN)
    target = tmp_path / "poured"
    target.mkdir()
    if beside is not None:
        (target / DOMAIN_FILE_NAME).write_text(beside, encoding="utf-8")
    code = archive_main([IMPORT, str(target / "store.sqlite3"), str(_export(home))], sink=io.StringIO())
    return code, str(_picture(target / "store.sqlite3")[concept][0])


@pytest.mark.parametrize("beside", [None, json.dumps(_file(KOREAN), ensure_ascii=False)], ids=["no file", "an older file"])
def test_the_backup_s_own_definition_stands(opened: Opened, tmp_path: Path, beside: Optional[str]) -> None:
    assert _poured(opened, tmp_path, beside) == (0, FOREIGN["concept"])


def test_a_stage_file_that_is_not_needed_does_not_stop_the_restore(opened: Opened, tmp_path: Path) -> None:
    assert _poured(opened, tmp_path, "{") == (0, FOREIGN["concept"])
