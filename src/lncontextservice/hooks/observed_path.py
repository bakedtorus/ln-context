"""ObservedPath — 파일 도구 호출 하나가 남기는 관측 한 줄.

★**항목이 아니다.** 항목은 «소집된 논의의 결정»과 그 해석이 눕는 자리이고, 파일을
읽고 쓴 흔적은 그 어느 쪽도 아니다 — 결정이 아니므로 판 열에 눕을 자격이 없고,
백업(``ln_context_backup``)에 실리면 커밋마다 잡음이 자란다. 그래서 이 관측은 **DB 밖**,
저장소 옆의 운용 파일에 산다(:class:`~lncontextservice.surface.fault_log.FaultLog`·
:class:`~lncontext.maps.map_demand_file.MapDemandFile` 와 같은 자리·같은 이유).

기본 줄은 **경로·무엇을 했나·언제**다. 버전 2의 선택 필드는 호출 식별자와
세션 출처·명령 결과·관측 근거를 보존한다. 버전 3은 귀속 키의 나머지
반쪽 — 출처 이름공간(``local``)과 호스트(``claude``·
``codex``·``hermes``) — 를 더한다: session_id 는 호스트 원값 그대로
남고, 세 값이 다 있어야 그 줄이 어느 세션의 것인지 안다. 버전 1·2 줄의 session_id
문자열은 귀속을 증명하지 못하므로 legacy 로 분류하며 접두사나 tool_name 으로 호스트를
추정하지 않는다. 인자·응답·파일 본문은 복제하지 않는다. Bash의 읽기 후보는 종료
코드와 무관하게 미확정이다.

★**결과와 시도·후보는 다르다.** ``read``·``write`` 는 **결과**를 말한다 — 그
일이 실제로 일어났다는 뜻이다. ``tried to patch`` 는 **시도**를 말한다: 패치를
걸었다는 것까지만 알고 붙었는지는 모른다는 뜻이다. 「고쳤다」가 아니라 **「고치려
했다」**이고, 튕긴 패치도 이 목록에 남는다(고치려다 실패했으면 그 일이 안 끝난
것이고, 이 목록의 쓰임은 «어디서 하다 말았나»의 좌표다).

★**어느 값을 적을지는 여기가 안 정한다.** 이 모듈이 지는 것은 어휘와 그 차례뿐
이고, 관측 하나를 어느 값에 눕힐지는 :mod:`~lncontextservice.hooks.file_tool_table` 이
정한다 — 구조화된 칸을 주는 도구는 결과로, Codex의 ``apply_patch`` 는 도구의 응답이
성공을 **확인해 줄 때만** 결과로, 그 밖(실패·무변경·모르는 응답·응답 없음)은
시도로. 그래서 한 세션 안에서 같은 무대의 줄이 두 값으로 갈릴 수 있고, 그때 목록에
절이 둘 선다(:func:`grouped_by_operation`). 모르는 것을 «성공으로» 올리지 않는
것이 이 어휘가 서 있는 이유다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontextservice.hooks.supply_request import SupplyScope

# 무엇을 했나 — 결과·시도·후보. 도구 이름이 아니라 **행위**로 적는 이유는 소비처가
# 묻는 것이 «이 파일을 어디까지 했나»이지 «무슨 도구를 썼나»가 아니기 때문이다.
# ★**이 차례가 표시 차례다**: 목록의 절은 이 선언 순서로 선다(:func:
# `grouped_by_operation`) — 결과를 말하는 둘이 먼저, 시도를 말하는 것이 뒤.
OP_READ = "read"
OP_WRITE = "write"
OP_TRIED_TO_PATCH = "tried to patch"
OP_READ_CANDIDATE = "read candidate (unconfirmed)"
OPERATIONS = (OP_READ, OP_WRITE, OP_TRIED_TO_PATCH, OP_READ_CANDIDATE)

METADATA_FIELDS = (
    "session_id",
    "turn_id",
    "tool_use_id",
    "tool_name",
    "outcome",
    "evidence",
)
# 버전 3 의 귀속 칸 — 둘 다 있어야 줄이 범위를 가진다.
SCOPE_FIELDS = ("source_namespace", "host")
SUPPORTED_VERSIONS = (1, 2, 3)

FIELD_PATH = "path"
FIELD_OP = "op"
FIELD_AT = "at"


@dataclass(frozen=True)
class ObservedPath:
    """관측 하나 — 절대경로 · 행위 · 시각(epoch)."""

    path: str
    op: str
    at: float
    session_id: str = ""
    turn_id: str = ""
    tool_use_id: str = ""
    tool_name: str = ""
    outcome: str = ""
    evidence: str = ""
    source_namespace: str = ""
    host: str = ""

    def __post_init__(self) -> None:
        if not self.path.strip():
            raise ValueError(
                "the observed path is empty — an empty path is not an observation"
            )
        if self.op not in OPERATIONS:
            raise ValueError(
                f"unknown observation operation {self.op!r} — it has to be "
                f"one of {list(OPERATIONS)}"
            )

    def as_dict(self) -> Dict[str, Any]:
        document: Dict[str, Any] = {
            FIELD_PATH: self.path,
            FIELD_OP: self.op,
            FIELD_AT: self.at,
        }
        metadata = {
            name: getattr(self, name) for name in METADATA_FIELDS if getattr(self, name)
        }
        scope = {name: getattr(self, name) for name in SCOPE_FIELDS if getattr(self, name)}
        if metadata or scope:
            document.update(metadata)
            document.update(scope)
            document["version"] = 3 if scope else 2
        return document

    def scope(self) -> Optional[SupplyScope]:
        """이 줄의 범위 — 출처·호스트·세션이 다 있어야 하고, 아니면 legacy(``None``)."""
        found = SupplyScope(self.source_namespace, self.host, self.session_id)
        return found if found.is_known() else None

    def is_legacy(self) -> bool:
        return self.scope() is None

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "ObservedPath":
        """줄 하나 → 관측. **형태가 틀리면 올린다**(읽는 쪽이 loud하게 버린다)."""
        path = document.get(FIELD_PATH)
        op = document.get(FIELD_OP)
        at = document.get(FIELD_AT)
        if not isinstance(path, str):
            raise ValueError(f"field {FIELD_PATH!r} is not a string: {path!r}")
        if not isinstance(op, str):
            raise ValueError(f"field {FIELD_OP!r} is not a string: {op!r}")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            raise ValueError(f"field {FIELD_AT!r} is not a number: {at!r}")
        if document.get("version", 1) not in SUPPORTED_VERSIONS:
            raise ValueError("unsupported observation version")
        metadata = {}
        for name in METADATA_FIELDS + SCOPE_FIELDS:
            value = document.get(name, "")
            if not isinstance(value, str):
                raise ValueError(f"field {name!r} is not a string")
            metadata[name] = value
        return cls(path=path, op=op, at=float(at), **metadata)


def grouped_by_operation(
    observed: Sequence[ObservedPath],
) -> Tuple[Tuple[str, Tuple[ObservedPath, ...]], ...]:
    """관측 열 → 행위별 묶음 ``(op, 그 행위의 관측들)`` — **비지 않은 것만**.

    ★**줄마다 붙던 값을 절 하나가 진다**: 값을 줄에 실으면 그 값이 줄 수만큼
    곱해지고, 한 무대의 모든 줄이 같은 값이면(Codex에서 패치가 전부 붙었거나 전부
    튕긴 세션) 그 반복은 정보가 아니라 잡음이다(곱해지는 자리를
    먼저 줄인다). 값이 하나뿐이면 절도 하나라, 목록은 «이 아래는 전부 그것»을 한
    번만 말한다.

    ★**여기가 묶는 자리인 이유**: 절의 차례를 정하는 권위가 :data:`OPERATIONS`
    이고 그것이 이 모듈에 살기 때문이다. 문면(들여쓰기·머리글 꼴)은 이 답을 받는
    :class:`~lncontextservice.hooks.session_supply_notice.SessionSupplyNotice` 가 짓는다
    — 여기서 문자열을 지으면 값의 어휘와 주입의 문면이 한 자리에 엉킨다.

    차례는 **결정론**이다: 절은 :data:`OPERATIONS` 의 선언 순서로 서고, 절 안의
    차례는 받은 열의 차례(경로별 최신)를 그대로 보존한다.
    """
    buckets: Dict[str, List[ObservedPath]] = {op: [] for op in OPERATIONS}
    for one in observed:
        buckets[one.op].append(one)
    return tuple((op, tuple(buckets[op])) for op in OPERATIONS if buckets[op])
