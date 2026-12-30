"""SpliceManifest — 이번 압축이 한 편집 전부의 대장.

splice 단일 권한(:class:`~lncontext.window.message_splicer.MessageSplicer`)이
성공한 편집마다 한 줄씩 눕힌다. 필터가 리스트를 직접 수술하면 이 대장에 구멍이
생기는데, 그 구멍은 «어떤 필터가 아무것도 안 한 것처럼 보임»으로만 드러난다.

대장은 **압축 한 번의 수명**이다 — 저장되지 않는다. 여기 적히는 것은 진단과
시험의 재료이지 영속 지식이 아니다(영속의 자리는 항목이다).
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from lncontext.window.splice_record import SpliceRecord


class SpliceManifest:
    """이번 판의 편집 기록들 — 붙이는 문 하나, 읽는 문 몇."""

    def __init__(self) -> None:
        self._records: List[SpliceRecord] = []

    def add(self, record: SpliceRecord) -> None:
        self._records.append(record)

    def records(self) -> Tuple[SpliceRecord, ...]:
        return tuple(self._records)

    def count(self) -> int:
        """편집 횟수."""
        return len(self._records)

    def removed(self) -> int:
        """걷어낸 메시지 수 합계."""
        return sum(record.removed() for record in self._records)

    def credit(self) -> int:
        """번 토큰 합계."""
        return sum(record.credit for record in self._records)

    def by_filter(self) -> Dict[str, int]:
        """필터별 편집 횟수 — 어느 층이 실제로 일했는지 한눈에."""
        counted: Dict[str, int] = {}
        for record in self._records:
            counted[record.by] = counted.get(record.by, 0) + 1
        return counted

    def audit_by_filter(self) -> Dict[str, Dict[str, int]]:
        """필터별 편집·제거·크레딧 — 합계만으로 숨는 비용을 펼친다."""
        audited: Dict[str, Dict[str, int]] = {}
        for record in self._records:
            row = audited.setdefault(
                record.by, {"edits": 0, "removed": 0, "credit": 0}
            )
            row["edits"] += 1
            row["removed"] += record.removed()
            row["credit"] += record.credit
        return audited

    def summary(self) -> str:
        """로그 한 줄 — 편집 수·걷어낸 수·번 토큰·필터별 내역."""
        return (
            f"{self.count()} edits · {self.removed()} messages removed"
            f" · credit {self.credit()} tokens · by filter"
            f" {self.audit_by_filter()}"
        )
