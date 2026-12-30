"""DerivationPair — 파생 간선의 (생성·현재) 부모 쌍.

파생은 항목당 최대 1인데 부모가 **둘**이다: 생성 부모는 불변이고, 현재 부모만
대체 이행 때 시스템이 갱신한다(행위자의 재부모화 동사는 없다). 핀포인트가
«항상 둘 다» 싣는 이유가 여기 있다 — 쌍이 어긋나 있다는 사실 자체가 «이행됨»
표식이다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DerivationPair:
    """한 항목의 파생 참조. 루트는 이 행이 아예 없다."""

    item_no: int
    born_parent: int
    current_parent: int

    def has_migrated(self) -> bool:
        """이행됨 — 쌍의 불일치가 그 표식이다(응답 행)."""
        return self.born_parent != self.current_parent
