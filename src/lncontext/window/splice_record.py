"""SpliceRecord — 편집 한 번이 남기는 줄 하나.

무엇이 사라졌고 **누가 왜** 그랬는지를 적는다. 이 줄이 없으면 「창이 왜 이렇게
줄었나」에 답할 수 있는 것은 결과물뿐인데, 결과물은 사라진 것을 말해 주지 않는다.

싣는 것은 다섯이다 — 행위(접힘/바꿔놓음)·누가·왜·사라진 것들의 순서·번 토큰.
원문은 안 싣는다: 사라진 원문을 여기 복사하면 이 기록이 창의 두 번째 사본이 되고,
그 사본은 압축의 목적을 정면으로 되돈다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

ACTION_PRUNED = "pruned"
ACTION_REPLACED = "replaced"


@dataclass(frozen=True)
class SpliceRecord:
    """편집 한 번의 기록 — 불변."""

    by: str
    reason: str
    action: str
    ordinals: Tuple[int, ...]
    credit: int

    def __post_init__(self) -> None:
        if not self.by.strip():
            raise ValueError("splice record has an empty «by»")
        if not self.reason.strip():
            raise ValueError("splice record has an empty «reason»")
        if self.action not in (ACTION_PRUNED, ACTION_REPLACED):
            raise ValueError(
                f"unknown splice action {self.action!r} — it must be one "
                f"of {[ACTION_PRUNED, ACTION_REPLACED]}"
            )

    def removed(self) -> int:
        """이 편집이 걷어낸 메시지 수."""
        return len(self.ordinals)
