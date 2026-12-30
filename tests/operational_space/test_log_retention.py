"""LogRetention — 저장소 옆 log_retention.json: 없으면 기본값 · 준 것만 덮는다 · 틀리면 올린다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from lncontextservice.operational_space.log_retention import (
    FAULT_LOG_SETTING,
    HOOK_JOURNAL_SETTING,
    SETTING_KEYS,
    SETTINGS_FILE_NAME,
    SETTINGS_MAX_BYTES,
    LogRetention,
)
from lncontextservice.operational_space.space_policy import BlockLimits

MIB = 1024 * 1024


def _write(directory: Path, value: Any) -> None:
    (directory / SETTINGS_FILE_NAME).write_text(json.dumps(value), encoding="utf-8")


def test_an_absent_file_gives_the_defaults(tmp_path: Path) -> None:
    retention = LogRetention.beside(str(tmp_path / "store.sqlite3"))
    assert retention.source() is None
    assert set(SETTING_KEYS) == {HOOK_JOURNAL_SETTING, FAULT_LOG_SETTING}
    for key in SETTING_KEYS:
        assert retention.limits_of(key) == BlockLimits(14, 4 * MIB)
    with pytest.raises(KeyError):
        retention.limits_of("hooks")


def test_an_entry_overrides_only_what_it_names(tmp_path: Path) -> None:
    _write(tmp_path, {
        "hook_journal": {"slot_count": 30, "block_byte_cap": 1024},
        "fault_log": {"slot_count": 7},
    })
    retention = LogRetention.in_directory(tmp_path)
    assert retention.source() == tmp_path / SETTINGS_FILE_NAME
    assert retention.limits_of(HOOK_JOURNAL_SETTING) == BlockLimits(30, 1024)
    assert retention.limits_of(FAULT_LOG_SETTING) == BlockLimits(7, 4 * MIB)


@pytest.mark.parametrize(
    "value, message",
    [
        ({"hooks": {}}, "unknown fields"),
        ({"hook_journal": {"slots": 3}}, "unknown fields"),
        ({"hook_journal": 3}, "must be an object"),
        ([1, 2], "not a JSON object"),
        ({"hook_journal": {"slot_count": 0}}, "slot_count"),
        ({"fault_log": {"block_byte_cap": -1}}, "block_byte_cap"),
        ({"fault_log": {"slot_count": "14"}}, "slot_count"),
        ({"fault_log": {"slot_count": 2.0}}, "slot_count"),
        ({"fault_log": {"slot_count": True}}, "slot_count"),
    ],
)
def test_a_wrong_file_is_refused_loudly(tmp_path: Path, value: Any, message: str) -> None:
    _write(tmp_path, value)
    with pytest.raises(ValueError, match=message):
        LogRetention.in_directory(tmp_path)


def test_a_file_that_is_not_json_or_too_large_is_refused(tmp_path: Path) -> None:
    (tmp_path / SETTINGS_FILE_NAME).write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="unreadable"):
        LogRetention.in_directory(tmp_path)
    (tmp_path / SETTINGS_FILE_NAME).write_text(" " * (SETTINGS_MAX_BYTES + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="byte limit"):
        LogRetention.in_directory(tmp_path)


def test_the_value_object_needs_every_key() -> None:
    with pytest.raises(ValueError, match="exactly the keys"):
        LogRetention({HOOK_JOURNAL_SETTING: BlockLimits(1, 1)})
