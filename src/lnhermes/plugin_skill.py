"""과거 import 경로를 보존하는 호환 다리 — 정본은 lncontext에 있다."""

from __future__ import annotations

from lncontextservice.plugin_skill import (
    MANUAL_MAX_CHARS,
    RUNTIME_END,
    RUNTIME_MAX_CHARS,
    RUNTIME_START,
    SKILL_RESOURCE,
    PluginSkillError,
    extract_runtime_contract,
    skill_text,
    warm_up_manual as _common_manual,
)


def warm_up_manual() -> str:
    """공통 사용법과 Hermes의 도구 호출 안내를 함께 공급한다."""
    return _common_manual("hermes")

__all__ = (
    "MANUAL_MAX_CHARS",
    "RUNTIME_END",
    "RUNTIME_MAX_CHARS",
    "RUNTIME_START",
    "SKILL_RESOURCE",
    "PluginSkillError",
    "extract_runtime_contract",
    "skill_text",
    "warm_up_manual",
)
