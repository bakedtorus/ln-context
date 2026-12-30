"""RegisterRequest — 등록 한 번이 받는 것 전량 (계약).

계약이 정한 입력: 예약 번호 · 확정 요지·본문 · **층 태그** · 파생 상위 · 인용
참조들 · **명시 병립 지정** · **히트 응답**.

★**뿌리 선언이 걷혔다**: 파생 상위는 언제나 실려 오고, 최상위에 세울
때 적는 값이 프로젝트 루트 번호다 — «안 주면 뿌리»라는 추론이 사라져 «침묵
뿌리화»라는 물음도, 그것을 막던 검사도 함께 없어졌다.

★**대체 인자는 좁은 둘뿐이다**: 등록이 남의 자리를 물리는
일을 겸하던 일반 인자는 걷혔고, 이미 선 잎으로 물리는 대체는 :mod:`~lncontext.body.
supersede_op` 한 문이 진다. 확정이 물리는 것은 둘이다 — 같은 세션이 방금 쓴 node
(``supersedes_own_recent_no``)와, 초안이 밝힌 대체 node를 reflection 근거로 물리는 것
(``replacement_reason_no``)이다. 이행이 일어나는 것은 뒤의 길뿐이다.

★``complements`` 는 명시 인용(``citations``)과 **같은 꼴의 자리**다:
대면은 세 몫을 같은 눈금으로 고르므로 유사도에 안 걸린 형제는 히트로 안 온다 —
그 형제에도 병립(보완) 간선을 놓을 수 있어야 «도달»의 보증이 실물이 된다. 눕는
시점은 여전히 등록 순간 하나이고, 성립 조건(같은 층 태그 ∧ 같은 현재 부모 ∧
대상 실재)은 히트 응답으로 온 보완과 **한 문**을 지난다. 제시 집합의 제한
(R10)은 히트 응답에만 남는다 — 그 규율이 지키는 것은 «본 적 없는 것에 답하지
않기»이고, 번호를 직접 적는 것은 답이 아니라 지목이다.

여기 하나가 더 실린다. «표면이 계산해 op에 동봉»하는 것이라 정본이 op의 인자로
못박은 자리다:

- ``drift`` — 예약 본문 대비 확정 본문의 표류. **계량은 표면의 몫**
  이다: 원격 임베더 HTTP를 라이터 안에서 돌리면 단일 라이터가 통째로 막힌다
  («표면 사전 계산»과 같은 이유). 이 층은 실려 온 값을 문턱과 비교만 한다
  (WriteValidator). 본문이 예약과 **바이트 동일**이면 표류가 정의상 0이라
  ``None`` 이 정상이다.
- ``followed_up_reflections`` — 이 항목이 **결론을 이어받는 reflection들**(표면 이름 ``followed_up_reflection_nos``). 각 번호는 같은 요청의
  ``citations`` 에도 있어야 하고, 확정이 그 인용에 결론 인수 역할 사건을 함께
  눕힌다. 새 간선이 아니라 그 인용의 역할이다.

``hit_responses`` 는 번호 → 어휘의 map이다. 같은 번호에 두 응답을 담을 수 없는
꼴이라 «한 히트에 관련이자 보완» 같은 모호가 표현 불가능하다(의 1:1 대응).

★``as_reserved`` — **예약본 그대로 확정** 결정). 대면 결과 다듬을
것이 없으면 같은 본문을 두 번 송신하는 것이 낭비이므로(행위자 출력 토큰 2배),
절차는 2단으로 두되 요지·본문·층 태그를 **예약 초안에서 그대로** 확정한다(그
초안은 :class:`~lncontext.body.reserved_drafts.ReservedDrafts` 가 든 이 서버
수명의 재료다 — 저장되는 사실이 아니다). 참이면 그 셋은 :class:`~lncontext.body.
register_op.RegisterOp` 이 op 진입에서 채우므로 여기 실려 오는 값은 빈 문자열이다
— 그래서 셋의 기본값이 ``""`` 다. 초안이 프로세스 경계를 넘지 못한 자리는 채워지지
않고 검증이 loud로 거절한다(``RESERVED_DRAFT_ABSENT``).

**생략의 추론이 아니라 명시 선언**인 것이 요점이다: 내용이 비었다는 사실로 «예약
그대로겠지»를 접으면 진짜 결손이 조용히 예약본으로 채워진다. 확정 내용을 함께
싣는 것도 모순이라 표면이 loud로 거절한다(무엇이 확정인지 고르는 판단을 아무도
하지 않는다).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from lncontext.body.hit_response import COMPLEMENT, PROBE, REASON


@dataclass(frozen=True)
class RegisterRequest:
    """등록 요청 — 판정 재료 전량(op은 이것과 저장 사실만 본다)."""

    reservation_no: int
    derivation_ref: int
    gist: str = ""
    body: str = ""
    stage_tag: str = ""
    as_reserved: bool = False
    citations: Tuple[int, ...] = field(default_factory=tuple)
    complements: Tuple[int, ...] = field(default_factory=tuple)
    hit_responses: Mapping[int, str] = field(default_factory=dict)
    # 리뷰어 초안이 실은 상류 concept마다의 적합 답 — 번호 → fits·departs.
    decision_fits: Mapping[int, str] = field(default_factory=dict)
    # 열린 reflection 의 결정 관련도와 그 결정 — 차례에만 들고 닫힘에는 들지 않는다.
    decision_relevance_tag: Optional[str] = None
    relevance_decision_no: Optional[int] = None
    disposition: Optional[str] = None
    drift: Optional[float] = None
    actor: Optional[str] = None
    followed_up_reflections: Tuple[int, ...] = field(default_factory=tuple)
    # 확정하는 node가 제 부모를 덮었다는 신고 — 없으면 신고가 없다.
    covers_parent_tag: Optional[str] = None
    remaining_sibling_nos: Tuple[int, ...] = field(default_factory=tuple)
    # 확정하는 node가 이어받는 옛 세대의 node들 — 각각 cited_nos에도 있다.
    taken_over_nos: Tuple[int, ...] = field(default_factory=tuple)
    # 확정하는 node가 대신하는, 같은 세션이 방금 쓴 node — 없으면 대체가 없다.
    supersedes_own_recent_no: Optional[int] = None
    # 초안이 밝힌 대체를 물리는 근거 reflection — 없으면 그 길이 없다.
    replacement_reason_no: Optional[int] = None
    # 부른 쪽 역할의 TODO stage — next_work_rows를 그 몫으로 거른다. 미선언이면 거르지 않는다.
    todo_stage_tags: Optional[Tuple[str, ...]] = None
    # 명사·컨셉 전용 문의 명세 ``(kind_tag, spec_json)`` — 고쳐서 확정하는 전용 문이 싣는다.
    # 초안 그대로의 확정은 비워 두고, 확정이 초안 장부의 명세를 읽는다.
    structured_spec: Optional[Tuple[str, str]] = None
    # 그 명세가 눕히는 인용과 역할 ``(번호, 역할)`` — 확정이 명세에서 채운다(손으로 싣지 않는다).
    spec_citations: Tuple[Tuple[int, str], ...] = field(default_factory=tuple)

    def responded(self, word: str) -> Tuple[int, ...]:
        """그 어휘로 응답된 번호들(번호순) — 간선 대응의 재료(마지막)."""
        return tuple(
            sorted(
                item_no
                for item_no, response in self.hit_responses.items()
                if response == word
            )
        )

    def citation_targets(self) -> Tuple[int, ...]:
        """근거 인용의 대상 — 명시 ``cited_nos`` ∪ probe·reason 답, 중복 접고 명시가 먼저다."""
        laid: list[int] = []
        for target in (*self.citations, *self.responded(PROBE), *self.responded(REASON),
                       *(one for one, _ in self.spec_citations)):
            if target not in laid:
                laid.append(target)
        return tuple(laid)

    def citation_roles(self) -> Tuple[Tuple[int, str], ...]:
        """probe·reason으로 답한 (번호, 역할) — 그 인용 행에 달 역할 사건의 재료, 번호순."""
        return tuple(sorted({*((no, PROBE) for no in self.responded(PROBE)),
                             *((no, REASON) for no in self.responded(REASON)), *self.spec_citations}))

    def complement_targets(self) -> Tuple[int, ...]:
        """명시 병립 지정 ∪ «보완» 응답 — **중복 접힌** 한 벌.

        합집합이 여기 한 자리인 것이 요점이다: 검증(R21)과 간선 눕히기가 각자
        접으면 «검증은 봤는데 안 눕는 대상»이 생길 수 있다. 순서는 명시가
        먼저다 — 부르는 쪽이 적은 차례가 곧 그 사람이 뜻한 차례다.
        """
        laid: list[int] = []
        for target in (*self.complements, *self.responded(COMPLEMENT)):
            if target not in laid:
                laid.append(target)
        return tuple(laid)
