"""SplitPart — split이 세우는 node 하나의 재료.

part는 넷으로 이뤄진다: 요지, 그 부분에 대한 추가설명, 원문에서 잘라 낸 청크들(원문
차례), 그 node가 받을 X의 자식들. 본문은 추가설명과 청크를 이은 글이고, 그 조립은
이 한 자리가 진다 — 두 part가 같은 꼴로 서야 두 node의 본문이 같은 규칙으로 읽힌다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from lncontext.body.chunk_partition import joined


@dataclass(frozen=True)
class SplitPart:
    """요지·추가설명·청크 열·자식 번호들 — split이 세울 node 하나."""

    summary_text: str
    addition_text: str
    chunk_texts: Tuple[str, ...]
    child_nos: Tuple[int, ...] = ()

    def body_text(self) -> str:
        """node의 본문 — 추가설명, 줄바꿈, 청크를 원문 차례로 이은 글."""
        return f"{self.addition_text.strip()}\n{joined(self.chunk_texts)}"


__all__ = ["SplitPart"]
