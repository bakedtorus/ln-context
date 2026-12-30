"""MapProse — 응답에 실리는 **지도 산문 한 편**.

응답의 해상도가 넷이 된다: 상위는 **전문**, 그 뒤 꼬리는 **카드**(부모 요지 +
구성원의 요지·번호), 그 뒤는 이 **산문**(묶음 하나의 안내판), 그 밖은 **번호**.

★**조립은 벗기지도 더하지도 않는다**(설계 «지도 얼굴은 산물의 성질»): 여기 실리는
:attr:`text` 는 압축기가 낳아 캐시에 눕힌 그대로다. 응답 안에서 자르거나 다듬으면
같은 산문이 자리마다 다른 얼굴을 갖고, 방어·주의 문구를 얹으면 그 문구가 편 수만큼
곱해진다 — 성질의 고지는 **도구 설명**이 한 번 나른다.

★**접힘은 빈 문면이다**: 같은 수명에 이미 실린 산문은 다시 안 싣고(키 = 내용 주소),
그 자리에는 **덮인 번호만** 남는다 — :attr:`text` 가 빈 편이 그 자리다. 빈 편은
예산을 먹지 않는다(먹을 문면이 없다).

★**저장되지 않는다**: 카드와 같이 조립의 산물이라 항목 장부에도 색인에도 서지
않는다 — 산문이 실렸다는 사실을 무는 것은 산문 키의 수명 장부 하나뿐이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class MapProse:
    """지도 한 편 — 어느 묶음의 것인가 · 무엇을 덮나 · 무엇이 실리나."""

    bundle_key: str
    content_address: str
    numbers: Tuple[int, ...]
    text: str

    def is_folded(self) -> bool:
        """이번 수명에 이미 실려 문면이 접혔는가 — 그 자리엔 번호만 남는다."""
        return not self.text

    def size(self) -> int:
        """예산에서 먹는 글자 수 — 접힌 편은 0이다(번호는 어느 해상도에서든 난다)."""
        return len(self.text)
