"""ItemRevision — 항목 판 열의 한 줄.

판은 노드가 아니다 — 그래서 이 값객체는 정체성을 주장하지 않고 «그때 그
항목이 이랬다»는 사실만 나른다. 불변(frozen)인 이유도 같다: 판 열은 append-only라
줄이 사후에 바뀌는 일이 없고, 바꿀 수 있는 사본을 돌려주면 그 규율이 소비자
쪽에서 흐려진다.

칸의 의미는 표가 정본이다. 특히:

- ``stage_tag`` 는 **태그를 싣는 판**에만 실린다 — 출생(``add``)과 재분류
  (``retag``). 태그는 «내용의 개정»으로는 바뀌지 않으므로 ``modify``·
  ``delete`` 판에는 실릴 수 없다(저장 형태의 CHECK가 그 보장을 진다).
- ``body_digest`` 는 무절단 sha256·정규화 없음. ``delete`` 판은 삭제 직전 현행의
  digest를 승계하고, ``retag`` 판도 승계한다(내용이 안 바뀌어 값이 같다).
- ``knot_ref`` 는 ``modify``·``delete`` 판의 근거 매듭(두 번째 기둥).
  ``retag`` 판에는 없다 — 재배치가 근거 매듭을 요구하지 않기 때문이다.
- ``disposition`` 은 매듭 항목의 ``add`` 판에만.
- ``note`` 는 ``retag`` 판의 **사유**(자유 산문·필수). 다른 판에는 없다.
- ``actor`` 는 쓰는 쪽이 스스로 적은 ``author_text`` 이고, ``caller_key`` 는 그 판을 쓴
  호출을 호출 귀속이 정한 호출자 key 다. 둘은 섞지 않는다 — 자기 신고는
  작성자 판별의 근거가 될 수 없다. 귀속되지 않은 호출·루트·내부 쓰기의 판은 비어 있다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lncontext.body.schema import VERB_DELETE, VERB_RETAG
from lncontext.interface_text import BODY_WHOLE
from lncontext.store.birth import Birth


@dataclass(frozen=True)
class ItemRevision:
    """한 판 = 판 열의 한 줄. 현행이든 과거든 꼴이 같다(창구가 갈릴 뿐)."""

    birth: Birth
    item_no: int
    ordinal: int
    verb: str
    stage_tag: Optional[str]
    gist: str
    body: str
    body_digest: bytes
    knot_ref: Optional[int]
    disposition: Optional[str]
    captured_at: float
    actor: Optional[str]
    note: Optional[str] = None
    caller_key: Optional[str] = None
    body_state: str = BODY_WHOLE

    def is_deletion(self) -> bool:
        """이 판이 삭제 판인가 — 현행 투영이 «삭제됨»으로 접는 조건."""
        return self.verb == VERB_DELETE

    def is_retag(self) -> bool:
        """이 판이 재분류 판인가 — 층 태그가 바뀐 자리.

        내용은 그대로 승계되므로 «본문이 같은 판»으로 보이지만, 이 판은 내용의
        개정이 아니라 **항목의 성격이 달라진 사실**이다. 이력이 그 둘을 다른
        문장으로 말해야 «어쩌다 여기 매달렸나»와 «왜 성격이 바뀌었나»가 갈린다.
        """
        return self.verb == VERB_RETAG
