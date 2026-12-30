"""content_address — 묶음 한 벌의 **내용 주소**.

산문 캐시의 신선도를 판정하는 한 자리다. 캐시 항은 제 재료 — «묶음의 구성원
번호들과 그 판 지문» — 를 이 주소 하나로 물고, 응답 조립은 **지금의 검색 가능
현행**에서 같은 주소를 다시 계산해 견준다. 어긋나면 그 항은 실리지 않는다.

★**판 지문 = 판 서수**(``ItemRevision.ordinal``): 항목의 내용이든 자리(층 태그)든
무언가 새로 눕는 순간 서수가 오르므로, 본문만 바뀌고 요지가 그대로인 개정도 여기서
잡힌다. 본문 digest를 쓰지 않는 이유는 그것이 **요지·태그의 변경을 못 잡기**
때문이고(재분류 판은 digest를 승계한다), 수명 장부가 같은 이유로 이미 (번호, 판
서수)를 키로 쓴다 — 눈금이 둘이 되면 한쪽이 조용히 낡는다.

★**부모의 요지는 주소에 없다**: 주소의 재료는 설계가 적은 그대로 «구성원 번호들과
그 판 지문»이다. 부모 요지는 묶음의 머리 문면에 실리지만 구성원이 아니고, 그 자리를
주소에 들이면 재료의 정의가 설계 문면과 갈린다(부모 요지만 고쳐진 자리의 산문이
낡은 채 실릴 수 있다는 것은 **관측된 대가**이지 숨긴 폴백이 아니다 — 재론 조건: 그
자리가 실제로 관측되면).

★**순수 함수다**: 저장소도 파일도 안 본다. 본체와 압축기가 **같은 이 함수**를 부르는
것이 계약의 전부이고, 각자 계산하면 두 벌의 «신선함»이 서로를 못 알아본다.
"""

from __future__ import annotations

import hashlib
from typing import Iterable, List, Tuple

# 재료 한 줄의 꼴 — 이 구분자가 곧 주소의 일부라 바꾸면 캐시 전량이 낡는다.
_FIELD = ":"
_PAIR = "|"


def content_address(materials: Iterable[Tuple[int, int]]) -> str:
    """(항목 번호, 판 서수) 쌍들 → sha256 hex 한 줄.

    쌍은 **번호 오름차순으로 정렬**해서 넣는다 — 부르는 쪽의 차례가 주소를 가르면
    같은 재료가 자리마다 다른 주소를 갖는다(묶음 안의 차례는 문면이 이미 진다).

    빈 재료와 번호 중복은 **그 자리에서 올린다**: 전자는 묶음이 아니고
    후자는 재료를 세는 쪽의 버그라, 조용히 접으면 «주소는 같은데 내용이 다른» 항이
    캐시에 눕는다.
    """
    pairs: List[Tuple[int, int]] = sorted(materials)
    if not pairs:
        raise ValueError(
            "the content address has no materials; a bundle with no "
            "members cannot have an address (node 388)"
        )
    numbers = [item_no for item_no, _ordinal in pairs]
    if len(set(numbers)) != len(numbers):
        raise ValueError(
            f"the content address materials repeat a number: {numbers}. "
            "Folding duplicates writes cache entries that share an address "
            "but differ in content."
        )
    joined = _PAIR.join(
        f"{item_no}{_FIELD}{ordinal}" for item_no, ordinal in pairs
    )
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()
