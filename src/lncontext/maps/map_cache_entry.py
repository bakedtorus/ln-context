"""MapCacheEntry — 캐시에 눕는 산문 한 편.

한 줄 = 한 편이다(JSONL). 실리는 것은 **산물과 그 재료의 주소**뿐이고, «신선함»·
«언제 낳았나» 같은 칸은 없다 — 전자는 계산이 답하고(:mod:`~lncontext.maps.
map_address`) 후자는 이 층이 답할 물음이 아니다(캐시는 이력이 아니다).

:attr:`over_window` 는 산문이 창(≈900자)을 넘겼다는 **관측**이다. 넘겼다고 자르지
않는다 — 묶음을 가르면 응답 조립과 압축기가 같은 묶음 축을 쓴다는 계약이
깨지므로, 넘친 사실을 표기해 남기고 자르기·가르기는 하지 않는다(설계의 창 조항과
설계의 묶음 조항이 만나는 자리 — 구현이 만난 갈림).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple


@dataclass(frozen=True)
class MapCacheEntry:
    """묶음 하나의 산문 — 식별자 · 자리 · 구성원 · 내용 주소 · 문면."""

    bundle_key: str
    parent_no: Optional[int]
    member_nos: Tuple[int, ...]
    content_address: str
    prose: str
    over_window: bool = False

    def size(self) -> int:
        """예산에서 먹는 글자 수 = 산문 문면 그대로(번호는 문면 안에 있다)."""
        return len(self.prose)

    def as_dict(self) -> Dict[str, Any]:
        """JSONL 한 줄이 될 dict — 칸 이름이 곧 파일 계약이다."""
        return {
            "bundle_key": self.bundle_key,
            "parent_no": self.parent_no,
            "member_nos": list(self.member_nos),
            "content_address": self.content_address,
            "prose": self.prose,
            "over_window": self.over_window,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "MapCacheEntry":
        """dict 한 줄 → 항. 꼴이 아니면 :class:`ValueError` 로 **올린다**.

        읽는 쪽이 그 예외를 잡아 그 줄만 loud하게 버린다 — 여기서 기본값으로
        메우면 «반쯤 읽힌 산문»이 정상으로 위장한다(조용한 폴백 금지).
        """
        key = payload.get("bundle_key")
        address = payload.get("content_address")
        prose = payload.get("prose")
        members = payload.get("member_nos")
        parent = payload.get("parent_no")
        if not isinstance(key, str) or not key:
            raise ValueError(f"bundle_key is not a string: {key!r}")
        if not isinstance(address, str) or not address:
            raise ValueError(
                f"content_address is not a string: {address!r}"
            )
        if not isinstance(prose, str):
            raise ValueError(f"prose is not a string: {prose!r}")
        if not isinstance(members, list) or not all(
            isinstance(one, int) for one in members
        ):
            raise ValueError(
                f"member_nos is not a list of numbers: {members!r}"
            )
        if parent is not None and not isinstance(parent, int):
            raise ValueError(
                f"parent_no is neither a number nor None: {parent!r}"
            )
        return cls(
            bundle_key=key,
            parent_no=parent,
            member_nos=tuple(int(one) for one in members),
            content_address=address,
            prose=prose,
            over_window=bool(payload.get("over_window", False)),
        )
