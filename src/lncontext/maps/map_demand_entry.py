"""MapDemandEntry — «이 묶음의 지도가 없다»는 수요 한 줄.

압축기는 코퍼스를 훑지 않는다 — **전수 스윕이 없다**. 수요는 실제로 응답 꼬리에 선
묶음이고, 본체가 그것을 이 한 줄로 남긴다. 실린 :attr:`content_address` 는 **지금의
검색 가능 현행 기준**이라 «무엇을 낳아야 하는가»가 그 자리에서 닫힌다(압축기가 다시
재료를 뜰 때 주소가 달라졌으면 수요 쪽이 낡은 것이고, 그때는 현행이 이긴다).

★**내구 기록이 아니다**: 잃어도 다음 조회가 같은 꼬리에서 재생한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple


@dataclass(frozen=True)
class MapDemandEntry:
    """압축기가 채워야 할 자리 하나 — 식별자 · 자리 · 구성원 · 내용 주소."""

    bundle_key: str
    parent_no: Optional[int]
    member_nos: Tuple[int, ...]
    content_address: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "bundle_key": self.bundle_key,
            "parent_no": self.parent_no,
            "member_nos": list(self.member_nos),
            "content_address": self.content_address,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "MapDemandEntry":
        """dict 한 줄 → 수요. 꼴이 아니면 :class:`ValueError` 로 올린다."""
        key = payload.get("bundle_key")
        address = payload.get("content_address")
        members = payload.get("member_nos")
        parent = payload.get("parent_no")
        if not isinstance(key, str) or not key:
            raise ValueError(f"bundle_key is not a string: {key!r}")
        if not isinstance(address, str) or not address:
            raise ValueError(
                f"content_address is not a string: {address!r}"
            )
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
        )
