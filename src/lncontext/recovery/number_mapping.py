"""NumberMapping — 원본 번호 → 대상 번호의 **대응표**.

세 갈래가 한 표에 산다:

- **뿌리** — 원본의 프로젝트 루트 0 은 언제나 대상의 루트 0 이다(둘 다 «프로젝트
  루트»이고 번호 0 은 발급 범위 밖이다).
- **대응**(corresponded) — 이미 대상에 있는 항목으로 판정된 원본 번호: 앞선 복구의
  영속 출처 대응, 동일 이력 재사용, 검토자가 «이 상위는 대상의 그 번호다»라고
  근거와 함께 말한 상위 접점.
- **편입**(imported) — 새 번호를 받는 원본 항목. 번호는 대상의 항목·예약 최댓값
  **뒤**에서 원본 번호 오름차순으로 발급된다 — 원본 번호의 대소가 새 번호에서도
  보존된다.

대응표 digest 는 영수증에 실려 «같은 계획인가»의 재료가 된다.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from lncontext.body.schema import (
    PROVENANCE_CORRESPONDED,
    PROVENANCE_IMPORTED,
    ROOT_ITEM_NO,
)

KIND_ROOT = "root"


class NumberMapping:
    """원본 번호 → (대상 번호, 종류). 편입 번호는 :meth:`assign_imported` 가 발급한다."""

    def __init__(self) -> None:
        self._entries: Dict[int, Tuple[int, str]] = {ROOT_ITEM_NO: (ROOT_ITEM_NO, KIND_ROOT)}

    # ------------------------------------------------------------ 쓰기

    def correspond(self, source_no: int, target_no: int) -> None:
        """원본 *source_no* 는 대상의 *target_no* 다 — 이미 다른 값이면 loud."""
        standing = self._entries.get(source_no)
        if standing is not None and standing != (target_no, PROVENANCE_CORRESPONDED):
            raise ValueError(
                f"source node {source_no} is already mapped to {standing[0]} "
                f"({standing[1]}); it cannot also correspond to {target_no}"
            )
        self._entries[source_no] = (target_no, PROVENANCE_CORRESPONDED)

    def assign_imported(self, source_nos: Iterable[int], first_free: int) -> int:
        """편입 항목들에 *first_free* 부터 원본 번호 오름차순으로 새 번호 — 다음 빈 번호를 답한다."""
        cursor = first_free
        for no in sorted(set(source_nos)):
            standing = self._entries.get(no)
            if standing is not None:
                if standing[1] == PROVENANCE_IMPORTED:
                    continue
                raise ValueError(
                    f"source node {no} corresponds to target {standing[0]} and "
                    "cannot also be imported under a new number"
                )
            self._entries[no] = (cursor, PROVENANCE_IMPORTED)
            cursor += 1
        return cursor

    # ------------------------------------------------------------ 조회

    def target_of(self, source_no: int) -> Optional[int]:
        found = self._entries.get(source_no)
        return None if found is None else found[0]

    def kind_of(self, source_no: int) -> Optional[str]:
        found = self._entries.get(source_no)
        return None if found is None else found[1]

    def is_resolved(self, source_no: int) -> bool:
        return source_no in self._entries

    def imported(self) -> Tuple[Tuple[int, int], ...]:
        """(원본, 대상) 편입 쌍 — 원본 번호 오름차순."""
        return tuple(
            (no, target)
            for no, (target, kind) in sorted(self._entries.items())
            if kind == PROVENANCE_IMPORTED
        )

    def corresponded(self) -> Tuple[Tuple[int, int], ...]:
        return tuple(
            (no, target)
            for no, (target, kind) in sorted(self._entries.items())
            if kind == PROVENANCE_CORRESPONDED
        )

    def digest(self) -> str:
        payload = json.dumps(
            [[no, target, kind] for no, (target, kind) in sorted(self._entries.items())],
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def as_dict(self) -> Dict[str, Any]:
        return {str(no): [target, kind] for no, (target, kind) in sorted(self._entries.items())}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "NumberMapping":
        mapping = cls()
        for key, (target, kind) in raw.items():
            mapping._entries[int(key)] = (int(target), str(kind))
        return mapping
