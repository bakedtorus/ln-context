"""DocumentChunk — 문서가 갈라진 **한 조각**.

파일 축의 색인 단위가 *파일*에서 *조각*으로 내려온다(**중간
층**). 한 조각은 두 가지를 안다 — **어디인가**(`region` = 제목 계보 라벨)와
**무엇인가**(그 대목의 원문). 이 둘이 붙어 있어야 소환이 *"어느 절"*까지
짚어 줄 수 있다(인용에 자리 좌표가 없던 것이 여기서 풀린다).

★**왜 조각이 자기 해시를 아는가**: 해시는 *그 텍스트의* 파생값이라 텍스트를
가진 쪽이 답하는 것이 자연스럽다(Tell-Don't-Ask). 밖에서 계산해 함께
들고 다니면 텍스트와 해시가 어긋날 자리가 생긴다.

상태는 private, 개념적 읽기로만 노출.
"""

from __future__ import annotations

import hashlib


class DocumentChunk:
    """색인되는 한 대목: 자리 라벨(region) + 원문 + 그 원문의 해시."""

    def __init__(self, region: str, text: str) -> None:
        self._region = region
        self._text = text

    def region(self) -> str:
        """이 조각의 자리 라벨(제목 계보·없으면 빈 문자열).

        같은 파일 안에서 **유일**하다 — 벡터 색인이 (path, region)으로 키를
        잡으므로, 한 절이 여럿으로 갈리면 :meth:`part`가 부분 표시를 붙여
        유일성을 지킨다.
        """
        return self._region

    def text(self) -> str:
        """임베드·인용되는 원문 그대로(요약이 아니다)."""
        return self._text

    def content_hash(self) -> str:
        """이 대목 원문의 해시 — 변경 신호 겸 조회 키."""
        return hashlib.sha256(
            self._text.encode("utf-8")
        ).hexdigest()[:16]

    def part(self, order: int, total: int, text: str) -> "DocumentChunk":
        """이 절의 *order*/*total* 번째 토막 — 자리 라벨에 부분을 표시한다.

        한 절이 창을 넘어 갈릴 때만 쓴다. 라벨이 *"어느 절의 몇 번째"*까지
        말해야 (path, region)이 유일해지고, 읽는 쪽도 **부분임을 안다**
        (전체인 척하지 않는다).
        """
        return DocumentChunk(self._labelled(f"({order}/{total})"), text)

    def repeated(self, order: int) -> "DocumentChunk":
        """같은 라벨이 이 파일에서 *order*번째로 나왔다 — 번호를 붙인다.

        한 문서에 같은 제목 계보가 두 번 나오는 일은 흔하다(`### 예`). 라벨이
        같으면 색인 키가 같아 **앞엣것이 조용히 덮인다** — 조용한 유실을
        막으려고 여기서 갈라 둔다.
        """
        return DocumentChunk(self._labelled(f"#{order}"), self._text)

    def _labelled(self, mark: str) -> str:
        return f"{self._region} {mark}" if self._region else mark
