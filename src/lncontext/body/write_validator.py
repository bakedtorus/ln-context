"""WriteValidator — 쓰기 검증 전수의 **입구**. 판정만 하고 쓰지 않는다.

이 파일은 문 하나하나의 정책을 들고 있지 않다 — 배역별 모듈을 세워 두고 일곱
공개 문을 한 줄로 넘긴다. 어느 모듈이 무엇을 지는지는 아래 지도가 답한다.

세 규율이 이 검증 무리 전체의 형태를 정한다:

- **전수 수집** — 첫 실패에서 끊지 않고 위반 전량을 모아 한 번에 돌려
  준다(왕복 1회). 단 **선행 사실이 성립할 때만 도는 검사**가 있다(예: 예약이
  열려 있지 않으면 제시 집합 대조 R10은 «본 적 없는 번호»가 아니라 «예약이
  없음»의 그림자다) — 종속 검사를 무조건 돌리면 거짓 위반이 섞여 loud가 소음이
  된다. 어느 검사가 무엇에 종속인지는 각 자리에 적었다.
- **거절은 코드 + 값** — 위반마다 «그래서 무엇을 하는가»의 응대
  패턴 하나와 그 응대가 쓸 값(허용 전량·현행 본문·상태·번호들)이 실린다.
- **번호로 구조를 추론하지 않는다** — 조상·후손은 언제나 ``descendants``
  조회다. 번호 비교가 서는 자리는 **시간의 조건 둘**뿐이다: 덮음(Projection
  이 진다)과 대체의 «후계가 대상보다 나중». 둘 다 묻는 것이
  구조가 아니라 차례라 번호가 바로 그 답이다.

배역 지도:

- :mod:`~lncontext.body.write_checks` — 문들이 **공유하는 검사 어휘**(실재·전이
  표·CAS·병립 조건).
- :mod:`~lncontext.body.reservation_validation` — 예약.
- :mod:`~lncontext.body.registration_validation` — 등록.
- :mod:`~lncontext.body.cancellation_validation` — 취소.
- :mod:`~lncontext.body.relocation_validation` — 재배치.
- :mod:`~lncontext.body.concept_move_validation` — 컨셉을 뿌리로 하는 subtree의
  이동(설계와 그 보완).
- :mod:`~lncontext.body.supersession_validation` — 대체(문 하나).
- :mod:`~lncontext.body.followup_validation` — 반성 결론 인수 연결(등록의
  ``followed_up_reflection_nos`` 와 사후 표시 문).

★**삭제와 정정의 문이 걷혔다**: 하나는 요건이 공집합이라
열린 적이 없었고, 다른 하나는 대체가 같은 일을 더 정직하게 한다.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

from lncontext.body.cancel_reason import CancelReason
from lncontext.body.cancellation_validation import CancellationValidation
from lncontext.body.concept_move_validation import ConceptMoveValidation
from lncontext.body.edge_store import EdgeStore
from lncontext.body.followup_validation import FollowupValidation
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.refusal import Refusal
from lncontext.body.register_request import RegisterRequest
from lncontext.body.registration_validation import RegistrationValidation
from lncontext.body.relocation_validation import RelocationValidation
from lncontext.body.reservation_ledger import ReservationLedger
from lncontext.body.reservation_validation import ReservationValidation
from lncontext.body.reserved_drafts import ReservedDrafts
from lncontext.body.split_part import SplitPart
from lncontext.body.split_validation import SplitValidation
from lncontext.body.supersession_validation import SupersessionValidation
from lncontext.body.write_checks import WriteChecks


class WriteValidator:
    """쓰기 문 전량의 판정 — 저장은 op이, 판단은 배역별 모듈이 한다."""

    def __init__(
        self,
        process_definition: ProcessDefinition,
        projection: Projection,
        item_store: ItemStore,
        edge_store: EdgeStore,
        reservation_ledger: ReservationLedger,
        reserved_drafts: ReservedDrafts,
        closure: ReflectionClosure,
    ) -> None:
        checks = WriteChecks(
            process_definition, projection, item_store, edge_store
        )
        self._reservation = ReservationValidation(checks)
        self._registration = RegistrationValidation(
            checks,
            process_definition,
            item_store,
            reservation_ledger,
            # 확정 재료의 자리(ReservedDrafts) — 저장된 사실이 아니라 이
            # 서버 수명의 메모리다. 검증이 이걸 보는 자리는 등록의 둘뿐이다:
            # as_reserved의 재료 유무와 표류의 기준 본문.
            reserved_drafts,
        )
        self._cancellation = CancellationValidation(checks, reservation_ledger)
        self._relocation = RelocationValidation(
            checks, process_definition, projection, item_store, edge_store
        )
        self._concept_move = ConceptMoveValidation(
            checks, process_definition, projection, item_store
        )
        self._supersession = SupersessionValidation(
            checks, process_definition, projection, item_store, edge_store
        )
        self._split = SplitValidation(
            checks, process_definition, projection, item_store, edge_store
        )
        self._followup = FollowupValidation(
            checks,
            process_definition,
            projection,
            item_store,
            closure.roles(),
        )

    # ------------------------------------------------------- 예약

    def validate_reservation(
        self,
        stage_tag: str,
        parent_no: int,
        replaces_no: Optional[int] = None,
        adopted_child_nos: Sequence[int] = (),
    ) -> Tuple[Refusal, ...]:
        """예약 검증 — :class:`ReservationValidation` 이 진다."""
        return self._reservation.validate_reservation(
            stage_tag, parent_no, replaces_no, adopted_child_nos
        )

    # ------------------------------------------------------- 등록

    def validate_registration(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """등록 검증 — :class:`RegistrationValidation` 이 지고, 결론 인수를 실은
        요청이면 :class:`FollowupValidation` 의 판정이 같은 전수 수집에 더해진다."""
        refusals = self._registration.validate_registration(request)
        if not request.followed_up_reflections:
            return refusals
        return refusals + self._followup.validate_registration(request)

    # ------------------------------------------------- 반성 결론 인수

    def validate_followup_mark(
        self,
        reflection_no: int,
        followup_no: int,
        reflection_current_body: str,
        followup_current_body: str,
    ) -> Tuple[Refusal, ...]:
        """이미 누운 인용에 결론 인수 역할을 다는 검증 — :class:`FollowupValidation`."""
        return self._followup.validate_mark(
            reflection_no,
            followup_no,
            reflection_current_body,
            followup_current_body,
        )

    # ------------------------------------------------------- 취소

    def validate_cancellation(
        self, reservation_no: int, reason: CancelReason
    ) -> Tuple[Refusal, ...]:
        """취소 검증 — :class:`CancellationValidation` 이 진다."""
        return self._cancellation.validate_cancellation(reservation_no, reason)

    # ------------------------------------------------------------ 재배치

    def validate_relocation(
        self,
        item_no: int,
        current_body: str,
        new_parent_ref: int,
        new_stage_tag: Optional[str] = None,
    ) -> Tuple[Refusal, ...]:
        """재배치 검증 — :class:`RelocationValidation` 이 진다."""
        return self._relocation.validate_relocation(
            item_no, current_body, new_parent_ref, new_stage_tag
        )

    # ------------------------------------------------------ 컨셉 이동

    def validate_concept_move(
        self, concept_no: int, current_body: str, new_parent_ref: int
    ) -> Tuple[Refusal, ...]:
        """컨셉 이동 검증 — :class:`ConceptMoveValidation` 이 진다."""
        return self._concept_move.validate_concept_move(
            concept_no, current_body, new_parent_ref
        )

    # ----------------------------------------------------------- 대체

    def validate_replacement_reason(
        self, target_no: int, successor_no: int, reason_no: int
    ) -> Tuple[Refusal, ...]:
        """밝힌 대체를 물리는 근거의 자격 — 대체 문의 근거 규칙 그대로."""
        return self._supersession.validate_reason(target_no, successor_no, reason_no)

    def validate_split(
        self,
        target_no: int,
        target_current_body: str,
        successor: SplitPart,
        sibling: SplitPart,
    ) -> Tuple[Refusal, ...]:
        """split 검증 — :class:`SplitValidation` 이 진다."""
        return self._split.validate_split(
            target_no, target_current_body, successor, sibling
        )

    def validate_existing_supersession(
        self,
        target_no: int,
        successor_no: int,
        target_current_body: str,
        successor_current_body: str,
        knot_no: int,
    ) -> Tuple[Refusal, ...]:
        """대체 검증 — :class:`SupersessionValidation` 이 진다."""
        return self._supersession.validate_existing_supersession(
            target_no,
            successor_no,
            target_current_body,
            successor_current_body,
            knot_no,
        )
