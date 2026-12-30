"""ArchiveManifest — 내보낸 것의 **형태 표식**.

산출물 옆에 서서 «이 텍스트가 어떤 형태의 저장소에서 나왔는가»를 말한다. 되돌릴
때 지금 코드가 기대하는 형태와 이것을 대조하고, 어긋나면 무엇이 다른지 이름으로
말하며 멈춘다 — 형태와 데이터가 어긋난 채 부어지면 그 어긋남은 한참 뒤 엉뚱한
문에서 드러난다(2026-08-13 사고).

★**시각을 담지 않는다**(구현 중 결정 · 설계의 문면에서 뺀 것): 시각이 들어가면
같은 저장소를 두 번 내보낸 결과가 달라져 «diff에 뜨는 것은 실제로 늘어난 것뿐»이라는
성질이 깨진다. 그리고 «언제 뜬 백업인가»는 그 커밋이 이미 안다 — git이 아는 것을
파일에 중복해 적지 않는다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Tuple

from lncontext.archive.sealed_record_tables import SealedTableShape

MANIFEST_NAME = "manifest.json"
# The manifest key of the sealed-record tables beside the schema; written only when there are some, so an
# unsealed store's manifest bytes stay what they were.
SEALED_TABLES_KEY = "sealed_record_tables"


@dataclass(frozen=True)
class ArchiveManifest:
    """표별 컬럼 목록과 행 수 — 산출물의 자기 기술."""

    tables: Mapping[str, "TableShape"]
    sealed_tables: Mapping[str, SealedTableShape] = field(default_factory=dict)

    def total_rows(self) -> int:
        """표 전체의 행 수 — 부르는 쪽이 합을 스스로 짓지 않게.

        같은 합을 소비처마다 지으면 «무엇을 세었나»가 조용히 갈린다(CLI의 완료
        문면과 표면 응답이 같은 수를 말해야 한다).
        """
        return sum(shape.rows for shape in self.tables.values()) + sum(
            shape.rows for shape in self.sealed_tables.values()
        )

    def as_json(self) -> str:
        """결정론적 문자열 — 키를 정렬해 같은 형태면 같은 바이트가 된다."""
        payload: Dict[str, object] = {
            name: {"columns": list(shape.columns), "rows": shape.rows}
            for name, shape in sorted(self.tables.items())
        }
        if self.sealed_tables:
            payload[SEALED_TABLES_KEY] = {
                name: {"create": shape.create, "columns": list(shape.columns), "rows": shape.rows}
                for name, shape in sorted(self.sealed_tables.items())
            }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    @classmethod
    def from_json(cls, text: str) -> "ArchiveManifest":
        raw = json.loads(text)
        sealed = raw.pop(SEALED_TABLES_KEY, {})
        return cls(
            tables={
                str(name): TableShape(
                    columns=tuple(str(c) for c in body["columns"]),
                    rows=int(body["rows"]),
                )
                for name, body in raw.items()
            },
            sealed_tables={
                str(name): SealedTableShape(
                    create=str(body["create"]),
                    columns=tuple(str(c) for c in body["columns"]),
                    rows=int(body["rows"]),
                )
                for name, body in sealed.items()
            },
        )

    def differences_from(
        self,
        expected: Mapping[str, FrozenSet[str]],
        absent_means_empty: Iterable[str] = (),
        absent_columns_tolerated: Optional[Mapping[str, FrozenSet[str]]] = None,
    ) -> List[str]:
        """기대 형태와 다른 점을 **문장 목록**으로 — 빈 목록이면 같다.

        차이를 참/거짓 하나로 접지 않는 이유는 부르는 쪽이 «무엇이 다른가»를
        그대로 사람에게 보여야 하기 때문이다(거절은 loud + 복구 경로).

        *absent_means_empty* 는 보관물에 없어도 차이가 아닌 표들이다 — 나중에 선
        표라 그것이 없는 보관물은 «그 표가 빈 저장소»의 것이다(복구 병합의 표 둘).
        그 표가 **있는데** 칸이 다르면 여전히 차이다.

        *absent_columns_tolerated* 는 표마다 «보관물에 없어도 차이가 아닌 칸»이다
        — 나중에 덧붙은 칸이고, 그 칸이 없는 옛 보관물은 부을 때 기본값으로 채워진
        뒤 다시 세워진다(파생 표의 반성 후속 칸). 모르는 칸이 **더
        있는** 것은 여전히 차이다.
        """
        tolerated = frozenset(absent_means_empty)
        late_columns = absent_columns_tolerated or {}
        said: List[str] = []
        for name in sorted(set(expected) | set(self.tables)):
            here = (
                frozenset(self.tables[name].columns)
                if name in self.tables
                else None
            )
            there = expected.get(name)
            if here is None:
                if name in tolerated:
                    continue
                said.append(f"table {name!r} is not in the backup")
                continue
            if there is None:
                said.append(
                    f"table {name!r} is unknown to the current code"
                )
                continue
            missing = " · ".join(
                sorted(there - here - late_columns.get(name, frozenset()))
            )
            extra = " · ".join(sorted(here - there))
            if missing:
                said.append(f"table {name!r} is missing columns: {missing}")
            if extra:
                said.append(f"table {name!r} has unknown columns: {extra}")
        return said


@dataclass(frozen=True)
class TableShape:
    """표 하나의 형태 — 칸 이름 순서와 행 수."""

    columns: Tuple[str, ...]
    rows: int


def rows_by_table(manifest: ArchiveManifest) -> Dict[str, int]:
    return {name: shape.rows for name, shape in manifest.tables.items()}
