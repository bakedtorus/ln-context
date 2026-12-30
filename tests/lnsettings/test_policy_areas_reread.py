"""The two policies that read their files on their own before lnsettings take an edit at the next call:
role_policy.json and log_retention.json, each a local layer beside the store, read by a shared reader.

Each test also writes a broken edit between the two good ones: the next call refuses it with the layer and the place,
and the call after the repair takes the repaired value.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from lncontextservice.operational_space.log_retention import (
    FAULT_LOG_SETTING,
    SETTINGS_FILE_NAME,
    LogRetention,
)
from lncontextservice.surface.role_gate import ROLE_POLICY_NAME, RolePolicy
from lnsettings.layered_policy import LAYER_LOCAL, LayeredPolicyError


def _edit(path: Path, value: Any, tick: int) -> None:
    """Write *value* and move the mtime on, as a later edit would on a filesystem with a coarse clock."""
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + tick * 1_000_000_000))


def test_an_edited_role_policy_stands_at_the_next_call(tmp_path: Path) -> None:
    database = str(tmp_path / "store.sqlite3")
    policy = tmp_path / ROLE_POLICY_NAME
    assert RolePolicy.beside(database).boundary == "warn"

    _edit(policy, {"boundary": "refuse"}, tick=1)
    assert RolePolicy.beside(database).boundary == "refuse"

    _edit(policy, {"boundary": "loud"}, tick=2)
    with pytest.raises(LayeredPolicyError) as refused:
        RolePolicy.beside(database)
    assert (refused.value.layer, refused.value.path) == (LAYER_LOCAL, policy.resolve())

    _edit(policy, {"boundary": "warn"}, tick=3)
    assert RolePolicy.beside(database).boundary == "warn"


def test_an_edited_log_retention_stands_at_the_next_call(tmp_path: Path) -> None:
    settings = tmp_path / SETTINGS_FILE_NAME
    assert LogRetention.in_directory(tmp_path).source() is None

    _edit(settings, {FAULT_LOG_SETTING: {"slot_count": 3}}, tick=1)
    first = LogRetention.in_directory(tmp_path)
    assert first.limits_of(FAULT_LOG_SETTING).slot_count == 3 and first.source() == settings

    _edit(settings, {FAULT_LOG_SETTING: {"slot_count": 0}}, tick=2)
    with pytest.raises(LayeredPolicyError) as refused:
        LogRetention.in_directory(tmp_path)
    assert (refused.value.layer, refused.value.path) == (LAYER_LOCAL, settings)

    _edit(settings, {FAULT_LOG_SETTING: {"slot_count": 5}}, tick=3)
    assert LogRetention.in_directory(tmp_path).limits_of(FAULT_LOG_SETTING).slot_count == 5
