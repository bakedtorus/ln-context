"""쓰기 층 시험의 무대 — 실 sqlite·실 스키마·실 op.

가짜 연결도 가짜 스토어도 쓰지 않는다(tests/body/conftest.py의 규율과 같다):
이 층의 계약 절반이 저장 형태(CHECK·UNIQUE·재귀 CTE)와 **한 트랜잭션**에 살아
있어서, 흉내낸 자원으로 시험하면 *시험만 통과하는 코드*가 된다.

대역은 둘뿐이고 둘 다 **다음 단계(2c)의 주입점**이다:

- :class:`FakeConfrontation` — 검색 한 벌(Confrontation). 실 배선은 2c.
- :class:`RecordingIndexer` — 색인(CorpusIndexer). **호출 순서를 기록**해서
  «철거가 편입보다 먼저·같은 op»을 증명할 수 있게 한다.

시각은 주입이다(순서는 시각이 아니라 큐가 정한다) — 무대가 단조 시계를 준다.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    GENERATION_ID,
    IDEA_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    PROJECT_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.body_assembly import build_body_context
from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.register_outcome import RegisterOutcome
from lncontext.body.register_request import RegisterRequest
from lncontext.body.register_op import RegisterOp
from lncontext.body.reserve_op import ReserveOp
from lncontext.body.reserve_outcome import ReserveOutcome
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_definition import StageDefinition, StageRecord
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.body.supersede_outcome import SupersedeOutcome


# 사슬 어휘(기본 사슬) — **어휘의 정본은 카탈로그다**. 시험이
# 낱말을 손으로 베끼면 어휘가 바뀌는 날 시험만 옛말을 하게 된다.
GENERATION = GENERATION_ID
STOREHOUSE = IDEA_ID  # 기본 표에 내장된 창고 갈래(뿌리에서 작업 갈래와 나란히)
CONCEPT = CONCEPT_ID
STRUCTURE = STRUCTURE_ID
BEHAVIOUR = BEHAVIOUR_ID
IMPLEMENTATION = IMPLEMENTATION_ID
INTEGRATION = INTEGRATION_ID
REFLECTION = REFLECTION_ID
LADDER: Tuple[str, ...] = (
    STRUCTURE,
    BEHAVIOUR,
    IMPLEMENTATION,
    INTEGRATION,
)

# 뿌리에서 갈래진 표(2026-08-17) — 작업 갈래(반성 종단)와 창고 갈래(자기 중첩)가
# 나란히 선다. 창고 태그를 반성 앞에 두는 것은 지도 절 순서의 어휘일 뿐이다.
WAREHOUSE = "stg_warehouse0"
WAREHOUSE_ORDER: Tuple[str, ...] = (
    PROJECT_ID,
    GENERATION,
    WAREHOUSE,
    CONCEPT,
    STRUCTURE,
    BEHAVIOUR,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
)
WAREHOUSE_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    PROJECT_ID: (GENERATION,),
    GENERATION: (CONCEPT, WAREHOUSE),
    WAREHOUSE: (WAREHOUSE,),
    CONCEPT: (STRUCTURE,),
    STRUCTURE: (BEHAVIOUR,),
    BEHAVIOUR: (IMPLEMENTATION,),
    IMPLEMENTATION: (INTEGRATION,),
    INTEGRATION: (REFLECTION,),
    REFLECTION: (),
}


def warehouse_definition() -> ProcessDefinition:
    """작업 갈래 ⊥ 창고 갈래가 한 표에 선 정의 — 갈래 시험의 재료."""
    return ProcessDefinition(
        chain_order=WAREHOUSE_ORDER, transitions=WAREHOUSE_TRANSITIONS, disposition_tags=(REFLECTION,)
    )


def warehouse_stage_definition() -> StageDefinition:
    """같은 표를 저장소의 정의로 — 이름은 식별자에서 지은 글이다."""
    process = warehouse_definition()
    kinds = {GENERATION: "division", CONCEPT: "decision", INTEGRATION: "proof"}
    return StageDefinition(
        stages=tuple(
            StageRecord(tag, f"name of {tag}", kind=kinds.get(tag), recursive=process.allows(tag, tag))
            for tag in WAREHOUSE_ORDER
        ),
        transitions={tag: process.allowed_from(tag) for tag in WAREHOUSE_ORDER},
    )


class FakeConfrontation:
    """검색 한 벌의 대역 — 무엇을 물었는지 기록하고 정해진 히트를 준다.

    ★**대면에 실릴 것을 정하는 자리는 이 대역 하나다** — 형제를 따로 얹는
    몫이 없으므로 이 대역이 빈손이면 대면도 빈손이다. 형제가 유사도로 왔을 때를
    세우려면 :meth:`WriteStage.will_meet` 로 그 번호를 이 대역에 심는다.
    """

    def __init__(self, hits: Sequence[ConfrontationHit] = ()) -> None:
        self.hits: Tuple[ConfrontationHit, ...] = tuple(hits)
        self.queries: List[Tuple[str, str, str, Optional[int]]] = []
        self.boundary: Dict[str, Any] = {
            "population": 0,
            "verbatim_count": 0,
            "above_threshold_count": 0,
            "is_everything_flag": True,
        }

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
    ) -> ConfrontationResult:
        self.queries.append((gist, body, stage_tag, parent_ref))
        return ConfrontationResult(
            hits=self.hits,
            above_threshold=len(self.hits),
            boundary=dict(self.boundary),
        )


class RecordingIndexer:
    """색인 대역 — ``admit``/``retract`` 를 **부른 순서 그대로** 적는다.

    ``chunk_count`` 는 편입이 답할 조각 수다. 조각내기 규칙을 여기서
    다시 구현하면 그 사본이 실물과 갈리므로, 대역은 규칙 대신 **답을 세운다** —
    조각이 둘 이상인 자리를 보는 시험만 이 값을 올린다.
    """

    def __init__(self) -> None:
        self.calls: List[Tuple[str, int]] = []
        self.chunk_count = 1

    def admit(self, item_no: int, gist: str, body: str) -> int:
        self.calls.append(("admit", item_no))
        return self.chunk_count

    def retract(self, item_no: int) -> None:
        self.calls.append(("retract", item_no))


class WriteStage:
    """실 컨텍스트 + 두 대역 + 단조 시계 — op을 직접 ``apply`` 로 민다.

    라이터 스레드 없이 op을 직접 부르는 이유: 여기서 보는 것은 **op의 계약**
    (검증·트랜잭션·간선)이고, 큐 의미(직렬화·경합 재시도)는 라이터의 계약이라
    ``tests/store/test_durable_writer.py`` 가 따로 본다(무대 분리).
    """

    def __init__(
        self,
        database_path: str = ":memory:",
        initial_definition: Optional[StageDefinition] = None,
    ) -> None:
        self.ctx: BodyContext = build_body_context(
            database_path,
            initial_definition,
            wall_ns=lambda: 0,
            monotonic_ns=lambda: 0,
        )
        self.confrontation = FakeConfrontation()
        self.corpus = RecordingIndexer()
        self._clock = 1_000.0
        self._generation: Optional[int] = None

    def generation(self) -> int:
        """기본 세대 — 컨셉의 파생 부모(«세대» 신설).

        세대는 메이저 버전이자 최상위 구분자라 대부분의 시험에서 과녁이 아니다
        — 한 벌을 lazy하게 세워 두고, 부모 없이 놓인 비-세대 항목은 그 아래로
        붙인다. 세대 자체가 과녁인 시험은 ``plant(..., GENERATION)`` 으로 직접
        세우면 되고, 그때만 뿌리 선언이 일어난다.
        """
        if self._generation is None:
            self._generation = self.plant("기본 세대", GENERATION)
        return self._generation

    def _under_generation(
        self, stage_tag: str, parent: Optional[int]
    ) -> int:
        """부모를 안 준 항목의 자리는 **표가 정한다**.

        뿌리 태그 아래 곧바로 설 수 있는 태그(세대·창고 갈래의 첫 칸)면 프로젝트
        루트 아래이고, 아니면 기본 세대 아래다. 태그 이름을 손으로 비교하면 표가
        갈래질 때 무대만 옛 사슬 위에서 돈다(SSOT 한 자리). 어휘 밖 태그는
        여기서 판정하지 않는다 — 그 거절은 op의 몫이다.
        """
        if parent is not None:
            return parent
        process = self.ctx.process_definition()
        if process.is_known(stage_tag) and process.allows(
            process.root_tag(), stage_tag
        ):
            return ROOT_ITEM_NO
        return self.generation()

    def tick(self) -> float:
        """다음 시각 — 판·사건의 ``captured_at`` 이 겹치지 않게."""
        self._clock += 1.0
        return self._clock

    def now(self) -> float:
        return self._clock

    # ------------------------------------------------------------ 표면

    def will_meet(self, *numbers: int, ground: str = "벡터") -> None:
        """다음 대면부터 검색 한 벌이 이 번호들을 돌려주게 세운다.

        형제도 같은 눈금으로 경쟁하므로 «닮아서 왔다»가 유일한 경로다 — 무대는
        그 경로를 흉내낼 뿐, 히트를 op 밖에서 얹지 않는다(그렇게 하면 걷어낸
        규칙이 시험 안에서 되살아난다).
        """
        projection = self.ctx.projection()
        hits: List[ConfrontationHit] = []
        for number in numbers:
            current = projection.current_of(number)
            assert current is not None, f"항목 {number}이 현행이 아니다"
            hits.append(
                ConfrontationHit(
                    item_no=number,
                    gist=current.gist,
                    excerpt=current.body,
                    stage_tag=projection.stage_tag_of(number),
                    current_parent=projection.current_parent_of(number),
                    similarity_ground=ground,
                )
            )
        self.confrontation.hits = tuple(hits)

    def reserve(
        self,
        gist: str,
        stage_tag: str,
        parent: Optional[int] = None,
        body: Optional[str] = None,
        window: float = 60.0,
    ) -> ReserveOutcome:
        op = ReserveOp(
            gist=gist,
            body=body if body is not None else f"{gist}의 본문",
            stage_tag=stage_tag,
            parent_no=self._under_generation(stage_tag, parent),
            confrontation=self.confrontation,
            now=self.tick(),
            expiry_window=window,
            actor="시험",
        )
        return op.apply(self.ctx)

    def register(
        self,
        request: RegisterRequest,
        caller_key: Optional[str] = None,
        session_of: Optional[Callable[[str], str]] = None,
    ) -> RegisterOutcome:
        op = RegisterOp(
            request=request,
            corpus=self.corpus,
            confrontation=self.confrontation,
            now=self.tick(),
            caller_key=caller_key,
            session_of=session_of,
        )
        return op.apply(self.ctx)

    def body_of(self, item_no: int) -> str:
        """그 항목의 현행 본문 — 두 CAS를 실제로 읽어 오는 자리."""
        current = self.ctx.projection().current_of(item_no)
        assert current is not None, f"항목 {item_no}이 현행이 아니다"
        return current.body

    def supersede(
        self, target: int, successor: int, knot: int
    ) -> SupersedeOutcome:
        """대체 한 번을 **실제 문으로** 지난다.

        시험이 «물러난 상태»를 재료로 쓰는 자리가 여럿인데, 그 재료도 정본의
        문을 지나야 시스템이 실제로 만들 수 있는 그래프 위에서 시험하게 된다.
        """
        op = SupersedeWithExistingOp(
            target_no=target,
            successor_no=successor,
            target_current_body=self.body_of(target),
            successor_current_body=self.body_of(successor),
            knot_no=knot,
            corpus=self.corpus,
            now=self.tick(),
            actor="시험",
        )
        return op.apply(self.ctx)

    # -------------------------------------------------------- 재료 세우기

    def plant(
        self,
        gist: str,
        stage_tag: str,
        parent: Optional[int] = None,
        disposition: Optional[str] = None,
        body: Optional[str] = None,
        caller_key: Optional[str] = None,
        citations: Sequence[int] = (),
    ) -> int:
        """2스텝을 **실제로 지나** 항목 하나를 세운다 — 시험의 재료도 정본으로.

        *caller_key* 는 그 판을 쓴 호출자, *citations* 는 확정이 눕히는 인용이다.

        손으로 판·간선을 조립하면 검증을 지나지 않은 트리 위에서 시험하게 되고,
        그 트리는 시스템이 실제로 만들 수 있는 트리가 아니다.
        """
        text = body if body is not None else f"{gist}의 본문"
        resolved = self._under_generation(stage_tag, parent)
        # 옛 저장의 changed 는 정상 등록으로 설 수 없다 — done 으로
        # 세운 뒤 저장 칸만 고쳐 옛 판을 재현한다(:meth:`stamp_stored_verdict`).
        stored_only = (
            disposition is not None
            and disposition
            not in self.ctx.process_definition().disposition_write_vocabulary()
            and disposition
            in self.ctx.process_definition().disposition_vocabulary()
        )
        outcome = self.reserve(gist, stage_tag, resolved, body=text)
        registered = self.register(
            RegisterRequest(
                reservation_no=outcome.reservation_no,
                gist=gist,
                body=text,
                stage_tag=stage_tag,
                derivation_ref=resolved,
                disposition=(
                    self.ctx.process_definition().written_disposition()
                    if stored_only
                    else disposition
                ),
                actor="시험",
                citations=tuple(citations),
            ),
            caller_key=caller_key,
        )
        if stored_only:
            assert disposition is not None
            self.stamp_stored_verdict(registered.item_no, disposition)
        return registered.item_no

    def ladder(
        self,
        parent: int,
        tags: Optional[Sequence[str]] = None,
        prefix: str = "칸",
    ) -> Tuple[int, ...]:
        """사다리를 한 칸씩 채운다(사다리 강제) — 매듭이 설 자리까지.

        *tags* 를 안 주면 **전이 표에서 읽는다** — 시험이 사슬을 손으로 베끼면
        표를 갈았을 때 시험만 옛 사슬 위에서 돈다(SSOT 한 자리).
        """
        rungs = tags if tags is not None else self._remaining_rungs(parent)
        planted: List[int] = []
        current = parent
        for tag in rungs:
            current = self.plant(f"{prefix} {tag}", tag, current)
            planted.append(current)
        return tuple(planted)

    def stamp_stored_verdict(self, item_no: int, disposition: str) -> None:
        """옛 저장소의 처분 판을 재현한다 — add 판의 처분 칸을 직접 고쳐 쓴다.

        쓰기 어휘가 done 하나라 changed 판은 이제 정상 등록으로 설 수
        없다. 그 판을 담은 옛 저장소가 그대로 읽히고 근거가 되는지를 무는 시험만
        이 잔손으로 저장 어휘 안의 값을 박는다(칸 제약은 저장 어휘를 그대로 본다).
        """
        connection = self.ctx._connection  # 무대의 재료 — 옛 저장을 흉내 내는 자리.
        connection.execute(
            "UPDATE item_revision SET disposition = ? "
            "WHERE item_no = ? AND verb = 'add'",
            (disposition, item_no),
        )
        connection.commit()

    def knot_under(
        self, target: int, disposition: str = "done", prefix: str = "매듭길"
    ) -> int:
        """*target* 을 덮는 매듭 하나 — 사다리를 채우고 종단에 매듭을 세운다.

        덮음(K,X)의 조건 넷을 실제로 만족시킨다: 매듭 ∧ ¬삭제됨 ∧ X의 현재-축
        후손 ∧ no(K) > no(X)(정상 등록에서는 항등적으로 참).
        """
        rungs = self.ladder(target, prefix=prefix)
        return self.plant(
            f"{prefix} 매듭", REFLECTION, rungs[-1], disposition=disposition
        )

    def _remaining_rungs(self, parent: int) -> Tuple[str, ...]:
        """*parent* 의 태그 다음 칸부터 종단 **직전**까지 — 표를 걸어서 읽는다.

        어휘의 차례를 잘라 쓰면 갈래진 표에서 남의 갈래를 밟는다(창고 태그가
        어휘 사이에 서 있으면 그 자리로 사다리가 꺾인다). 사슬의 보증이 있는
        갈래 = 처분 층에 닿는 전이만 따라간다.
        """
        process = self.ctx.process_definition()
        tag = self.ctx.projection().stage_tag_of(parent)
        assert tag is not None, "세워진 항목은 add 판에 태그를 갖는다"
        rungs: List[str] = []
        current = tag
        while not process.is_terminal(current):
            following = tuple(
                child
                for child in process.allowed_from(current)
                if child != current and process.can_reach_disposition(child)
            )
            assert following, f"{current!r}에서 종단으로 가는 길이 없다"
            current = following[0]
            if process.is_terminal(current):
                break
            rungs.append(current)
        return tuple(rungs)
