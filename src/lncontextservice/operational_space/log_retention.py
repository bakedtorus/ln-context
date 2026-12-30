"""LogRetention — 저장소 옆 ``log_retention.json`` 이 드는 **슬롯 블록 로그의 한도**.

슬롯 수와 블록 크기 상한은 코드 상수가 아니라 기본값이 있는 설정값이다. 설정 파일은
저장소 파일 옆의 ``log_retention.json`` 하나이고(``reminder_policy.json`` 과 같은 꼴),
없으면 기본값을 쓴다::

    {"hook_journal": {"slot_count": 14, "block_byte_cap": 4194304}, "fault_log": {"slot_count": 30}}

키는 :data:`SETTING_KEYS` 둘이고 각각 생략할 수 있다(생략 → 기본값). 항목 하나는
``slot_count`` 와 ``block_byte_cap`` 중 하나 또는 둘을 준다(준 것만 기본값을 덮는다).

★**엄격하다**: 모르는 키, 틀린 형(정수가 아닌 값·``true``), 양수가 아닌 값, 너무 큰
파일, JSON 이 아닌 내용은 ``ValueError`` 로 올린다 — 조용히 기본값으로 접지 않는다.

★**기본값은 정책 표에 산다**: 기본 한도의 정본은
:mod:`~lncontextservice.operational_space.space_policy` 의 두 상수이고(잠정값 — 실측 뒤
마지막에 조정한다), 이 모듈은 그것을 설정 키에 짝지을 뿐이다. 의존은
이 모듈 → 정책 표 한 방향이다.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

from lncontextservice.operational_space.space_policy import (
    FAULT_LOG_ROTATION,
    HOOK_JOURNAL_ROTATION,
    BlockLimits,
)
from lnsettings.layered_policy import LAYER_CODE
from lnsettings.settings_area import FileLayer, SettingsArea
from lnsettings.settings_reader import shared_reader

logger = logging.getLogger(__name__)

SETTINGS_FILE_NAME = "log_retention.json"
# 로그 보존의 설정 구역 이름.
SETTINGS_AREA_NAME = "log_retention"
# 설정 파일의 상한 — 키 둘에 숫자 둘씩이면 수백 바이트다.
SETTINGS_MAX_BYTES = 4096

HOOK_JOURNAL_SETTING = "hook_journal"
FAULT_LOG_SETTING = "fault_log"

FIELD_SLOT_COUNT = "slot_count"
FIELD_BLOCK_BYTE_CAP = "block_byte_cap"
_FIELDS = (FIELD_SLOT_COUNT, FIELD_BLOCK_BYTE_CAP)

DEFAULT_LIMITS: Mapping[str, BlockLimits] = {
    HOOK_JOURNAL_SETTING: HOOK_JOURNAL_ROTATION,
    FAULT_LOG_SETTING: FAULT_LOG_ROTATION,
}
SETTING_KEYS: Tuple[str, ...] = tuple(DEFAULT_LIMITS)


def _limits_of(key: str, entry: Mapping[str, int]) -> BlockLimits:
    default = DEFAULT_LIMITS[key]
    return BlockLimits(entry.get(FIELD_SLOT_COUNT, default.slot_count),
                       entry.get(FIELD_BLOCK_BYTE_CAP, default.block_byte_cap))


def _entry_refusal(key: str, entry: object) -> Optional[str]:
    """Why the entry of the log *key* cannot stand, or ``None`` — the check of the area «log_retention»."""
    if not isinstance(entry, dict):
        return f"{key} must be an object with {list(_FIELDS)}"
    unknown_fields = sorted(set(entry) - set(_FIELDS))
    if unknown_fields:
        return f"{key} has unknown fields {unknown_fields}; the known ones are {list(_FIELDS)}"
    try:
        _limits_of(key, entry)
    except ValueError as refused:
        return f"{key} — {refused}"
    return None


class LogRetention:
    """로그마다의 한도 한 벌 — 설정 파일을 읽은 값, 또는 기본값."""

    def __init__(
        self, limits: Mapping[str, BlockLimits], source: Optional[Path] = None,
    ) -> None:
        if set(limits) != set(SETTING_KEYS):
            raise ValueError(
                f"log retention needs exactly the keys {list(SETTING_KEYS)}, "
                f"not {sorted(limits)}"
            )
        self._limits: Dict[str, BlockLimits] = dict(limits)
        self._source = source

    @classmethod
    def defaults(cls) -> "LogRetention":
        return cls(DEFAULT_LIMITS)

    @classmethod
    def beside(cls, database_path: str) -> "LogRetention":
        """저장소 파일 옆의 설정 — 파일이 없으면 기본값."""
        return cls.in_directory(Path(database_path).resolve().parent)

    @classmethod
    def in_directory(cls, directory: Path) -> "LogRetention":
        """*directory* 의 ``log_retention.json`` — 없으면 기본값, 틀리면 층과 경로를 단
        :class:`~lnsettings.layered_policy.LayeredPolicyError`(:class:`ValueError`).

        구역 «log_retention» 은 지역 층(저장소 옆 파일)만 있다. 키는 로그 이름이고 값은 기본값을
        덮을 칸만 담은 객체다. 부를 때마다 리더에 묻고, 리더는 파일이 바뀐 때만 다시 읽는다.
        """
        path = Path(directory) / SETTINGS_FILE_NAME
        area = SettingsArea(
            SETTINGS_AREA_NAME, {key: {} for key in SETTING_KEYS}, _entry_refusal,
            local_source=FileLayer(path), max_bytes=SETTINGS_MAX_BYTES,
        )
        merged = shared_reader(area).values()
        limits = {key: _limits_of(key, entry) for key, entry in merged.values.items()}
        if all(source == LAYER_CODE for source in merged.sources.values()) and not path.exists():
            logger.debug("log retention — no %s; the defaults hold", path)
            return cls.defaults()
        logger.debug("log retention read from %s — %s", path, limits)
        return cls(limits, path)

    def limits_of(self, key: str) -> BlockLimits:
        """로그 하나의 한도 — 모르는 키는 올린다."""
        try:
            return self._limits[key]
        except KeyError:
            raise KeyError(f"no log retention setting is named {key!r}") from None

    def source(self) -> Optional[Path]:
        """읽은 설정 파일 — 기본값이면 ``None``."""
        return self._source


__all__ = [
    "DEFAULT_LIMITS",
    "FAULT_LOG_SETTING",
    "FIELD_BLOCK_BYTE_CAP",
    "FIELD_SLOT_COUNT",
    "HOOK_JOURNAL_SETTING",
    "LogRetention",
    "SETTINGS_FILE_NAME",
    "SETTINGS_MAX_BYTES",
    "SETTING_KEYS",
]
