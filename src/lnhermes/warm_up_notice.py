"""Hermes warm-up 봉투 — 플러그인 스킬 전문을 매 문맥에 싣는다."""

from __future__ import annotations


class HermesWarmUpNotice:
    """새 모델 문맥에 스킬 전문을 싣는다.

    설명서 읽기는 무조건이지만 계산 좌표를 함께 주지는 않는다. 좌표까지 주면 금지
    계약이 있어도 인사에 항목·개수를 누출하는 실측이 반복됐다. 좌표는 관련 사용자
    요청 뒤 플러그인 도구가 읽는다.
    """

    def __init__(self, manual: str) -> None:
        self._manual = manual.strip()

    def text(self) -> str:
        """정본 설명서 한 벌."""
        return self._manual
