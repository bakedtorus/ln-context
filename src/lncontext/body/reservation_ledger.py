"""ReservationLedger — 예약 사건 열과 그 위의 상태 계산.

사건 여섯(``opened`` `presented` `answered` `committed` `cancelled` `expired``)만
저장하고 **상태는 계산한다**(«저장은 사건, 상태는 계산») — 상태 칸을 두면
취소·만료·확정이 서로를 덮어쓰며 재판단을 막는다.

두 저장 필수분이 이 열에 걸려 있다:

- ``presented`` 의 **제시 번호 집합** — 없으면 등록에서 «본 적 없는 번호에
  관계를 선언»하는 경로가 막히지 않는다(R10).
- ``opened`` 의 **만료 시각** — :meth:`due_for_expiry` 의 유일한 근거.

★**순서는 시각이 아니라 큐다** — 상태 계산은 ``at`` 이 아니라 append 순서
(``seq``)로 최신 종결 사건을 고른다. 만료 창 경계의 경합이 시각 비교로 갈리면
같은 순간의 두 사건이 서로 다른 답을 낸다.

★**커밋하지 않는다** — 트랜잭션 경계는 op(2b)의 몫이다.

**페이로드 키는 이 모듈이 계약이다**(설계가 비운 자리 — 보고 대상). 사건별 가변
필드의 *이름*을 정본이 정하지 않으므로, 계산에 실제로 쓰이는 둘만 필수로 못박고
나머지는 자유로 둔다: ``opened.expires_at``(float) · ``presented.numbers`` ·
``answered.numbers``(int 목록). 필수 키의 결손은 조용히 «빈 집합»으로 접지 않고
loud raise 한다 — 빈 집합으로 접으면 R10이 침묵한다.

★**본문·요지의 사본은 여기 눕지 않는다**(구현 국소). 이 열은 append-only라 적은
것이 영원히 남는데, 확정 재료(요지·본문·층 태그)를 읽는 코드는 «열림에서 확정
까지»라는 짧은 창에만 있다 — 그래서 그 재료는 :class:`~lncontext.body.
reserved_drafts.ReservedDrafts`(프로세스 메모리)가 들고, 여기 남는 것은 계산이
읽는 저장 필수분과 그 옆의 작은 사실들(상위 후보·행위자·취소 사유 등)이다.
**옛 저장소에 이미 누운 살찐 페이로드는 그대로 둔다** — 되읽는 코드가 그 키를
안 보므로 상향이 필요 없고, 사건 열은 «그때 그렇게 적혔다»가 곧 사실이다.

"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any, Dict, FrozenSet, Mapping, Optional, Tuple

from lncontext.body.confrontation_result import UPSTREAM_CONCEPTS_KEY
from lncontext.body.schema import RESERVATION_EVENT_KINDS

# answered 사건이 싣는 열린 reflection 의 결정 관련도 칸 — {"tag": …, "decision_no": …}.
DECISION_RELEVANCE_KEY = "decision_relevance"

logger = logging.getLogger(__name__)

# 상태를 닫는 사건들 — 최신 것 하나가 상태다.
TERMINAL_KINDS: Tuple[str, ...] = ("committed", "cancelled", "expired")
# 계산이 읽는 페이로드 키(위 도크의 계약).
EXPIRES_AT_KEY = "expires_at"
# 초안(예약)이 열려 있을 수 있는 초. **미측정** — 한 번의 쓰기 왕복보다 넉넉하고 잊힌 예약이 하루를 넘기지 않는
# 자리로 잡은 잠정이다. 표면 설정의 기본값과 자기 node를 바로 물리는 창(설계 «초안이 열려 있는 시간과 같은
# 창»)이 이 수를 받는다.
DRAFT_OPEN_SECONDS = 3600.0
NUMBERS_KEY = "numbers"
# 초안이 밝힌 대체 node — 선택 키이고, 확정의 판정이 읽는다. 장부에 두므로
# 서버가 다시 떠서 초안 글이 메모리에서 사라져도 선언은 남는다.
REPLACES_KEY = "replaces_no"
# 초안이 데려갈 concept 자식과 그 순간의 head revision 번호 — 선택 키, {"번호": 판 번호}.
# 확정의 판정이 읽고, 그 사이에 바뀐 자식은 데려가지 않는다.
ADOPTED_KEY = "adopted_child_revisions"
# 명사·컨셉 전용 문이 연 초안의 구조화 명세 — 선택 키, {"kind_tag": …, "spec_json": …}.
# 확정이 읽어 그 판의 명세와 역할 인용으로 눕힌다. 장부에 두므로 서버가 다시 떠도 명세는 남는다.
STRUCTURED_SPEC_KEY = "structured_spec"
# 열림 사건의 부모(설계의 봉인 키가 이 부모의 본문 DB 키다).
PARENT_KEY = "parent_ref"

STATE_OPEN = "open"
STATE_UNKNOWN = "unknown"

_NUMBERS_REQUIRED_KINDS = ("presented", "answered")


class ReservationLedger:
    """예약 사건의 append와 상태·제시 집합 조회. 판단은 op(2b)의 몫."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # ------------------------------------------------------------------ 쓰기

    def append(
        self,
        res_no: int,
        kind: str,
        at: float,
        payload: Mapping[str, Any],
    ) -> None:
        """사건 하나를 눕힌다 — 어휘·필수 키 위반은 loud raise.

        상태 전이의 적법성(«이미 닫힌 예약에 또 확정») 은 여기서 막지 않는다 —
        그건 :meth:`state` 를 읽는 쓰기 검증(2b)의 판정이고, 원장은 일어난 일을
        적는 자리다.
        """
        if kind not in RESERVATION_EVENT_KINDS:
            raise ValueError(
                f"draft event kind outside the vocabulary: {kind!r} - "
                f"allowed kinds are {tuple(RESERVATION_EVENT_KINDS)}"
            )
        self._require_payload(kind, payload)
        self._connection.execute(
            "INSERT INTO reservation_event (seq, res_no, kind, at, payload)"
            " VALUES (NULL, ?, ?, ?, ?)",
            (res_no, kind, at, json.dumps(payload, ensure_ascii=False)),
        )
        logger.debug(
            "draft event — number %d · %s · keys %s",
            res_no,
            kind,
            sorted(payload),
        )

    # ------------------------------------------------------------------ 조회

    def state(self, res_no: int) -> str:
        """``open`` / ``committed`` / ``cancelled`` / ``expired`` / ``unknown``.

        ``unknown`` 은 ``opened`` 가 없는 번호다 — «열린 적 없음»과 «열렸다가
        닫힘»은 다른 사유이고(R4~R7 문구가 갈린다) 뭉치면 취소·만료가 «불명»
        으로 위장된다. 종결은 **append 순서**의 최신 것이 이긴다.
        """
        rows = self._connection.execute(
            "SELECT kind FROM reservation_event WHERE res_no = ? ORDER BY seq",
            (res_no,),
        ).fetchall()
        kinds = [str(row[0]) for row in rows]
        if "opened" not in kinds:
            if kinds:
                logger.error(
                    "structural violation — draft %d has events without "
                    "an opened event: %s",
                    res_no,
                    kinds,
                )
            return STATE_UNKNOWN
        for kind in reversed(kinds):
            if kind in TERMINAL_KINDS:
                return kind
        return STATE_OPEN

    def opened_payload(self, res_no: int) -> Optional[Dict[str, Any]]:
        """열림 사건의 페이로드(만료 시각·상위 후보·행위자).

        확정 재료(요지·본문·층 태그)는 여기 없다 — 그건 초안 장부의 것이다(위
        도크). 옛 저장소의 행에는 그 키들이 남아 있을 수 있으나 읽는 코드가
        없다.

        여러 번 열린 적은 없어야 하지만, 있으면 최신을 주고 loud error.
        """
        rows = self._connection.execute(
            "SELECT payload FROM reservation_event"
            " WHERE res_no = ? AND kind = 'opened' ORDER BY seq",
            (res_no,),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            logger.error(
                "structural violation — draft %d was opened %d times",
                res_no,
                len(rows),
            )
        loaded: Dict[str, Any] = json.loads(str(rows[-1][0]))
        return loaded

    def declared_replacement(self, res_no: int) -> Optional[int]:
        """초안이 밝힌 대체 node — 밝히지 않았으면 ``None``."""
        opened = self.opened_payload(res_no)
        if opened is None or opened.get(REPLACES_KEY) is None:
            return None
        return int(opened[REPLACES_KEY])

    def declared_structured_spec(self, res_no: int) -> Optional[Tuple[str, str]]:
        """초안이 연 구조화 명세 ``(kind_tag, spec_json)`` — 전용 문이 연 초안이 아니면 ``None``."""
        opened = self.opened_payload(res_no)
        if opened is None or opened.get(STRUCTURED_SPEC_KEY) is None:
            return None
        declared = opened[STRUCTURED_SPEC_KEY]
        return str(declared["kind_tag"]), str(declared["spec_json"])

    def declared_adoption(self, res_no: int) -> Optional[Dict[int, int]]:
        """초안이 데려갈 자식과 초안을 열 때의 head revision 번호 — 밝히지 않았으면 ``None``."""
        opened = self.opened_payload(res_no)
        if opened is None or opened.get(ADOPTED_KEY) is None:
            return None
        return {int(number): int(ordinal) for number, ordinal in opened[ADOPTED_KEY].items()}

    def opened_parent(self, res_no: int) -> Optional[int]:
        """초안을 연 부모 — 열림 사건이 없으면 ``None``."""
        opened = self.opened_payload(res_no)
        if opened is None or opened.get(PARENT_KEY) is None:
            return None
        return int(opened[PARENT_KEY])

    def presented_numbers(self, res_no: int) -> FrozenSet[int]:
        """대면에서 **실제로 보인** 번호 전량(여러 대면의 합집합).

        재대면이 한 바퀴 더 돌 수 있으므로(R11) 대면은 여러 번 눕는다
        — 합집합이 아니면 두 번째 대면에서 본 번호에 답할 수 없게 된다.
        """
        return self._numbers(res_no, "presented")

    def upstream_concepts(self, res_no: int) -> FrozenSet[int]:
        """리뷰어 초안의 대면이 실은 상류 concept 번호(여러 대면의 합집합).

        확정은 이 번호마다 ``decision_fit_by_no`` 의 답을 받는다. 상류 칸이 없던 초안은 빈 집합이다.
        """
        rows = self._connection.execute(
            "SELECT payload FROM reservation_event WHERE res_no = ? AND kind = 'presented' ORDER BY seq",
            (res_no,),
        ).fetchall()
        numbers: set[int] = set()
        for row in rows:
            payload = json.loads(str(row[0]))
            numbers.update(int(number) for number in payload.get(UPSTREAM_CONCEPTS_KEY, ()))
        return frozenset(numbers)

    def decision_relevance_of(self, res_no: int) -> Optional[Tuple[str, Optional[int]]]:
        """그 번호의 확정이 답한 결정 관련도 — 없으면 ``None``."""
        found: Optional[Tuple[str, Optional[int]]] = None
        for (payload,) in self._connection.execute(
            "SELECT payload FROM reservation_event WHERE res_no = ? AND kind = 'answered' ORDER BY seq",
            (res_no,),
        ):
            relevance = json.loads(str(payload)).get(DECISION_RELEVANCE_KEY)
            if isinstance(relevance, dict) and isinstance(relevance.get("tag"), str):
                decision = relevance.get("decision_no")
                found = (relevance["tag"], None if decision is None else int(decision))
        return found

    def decision_relevances(self) -> Dict[int, Tuple[str, Optional[int]]]:
        """확정된 열린 reflection 마다 리뷰어가 답한 결정 관련도 — 번호 → (값, 결정 번호).

        할 일의 차례와 node 행이 읽는다. 답이 없는 옛 reflection 은 빠진다(차례는 «답 없음» 자리에 둔다).
        """
        found: Dict[int, Tuple[str, Optional[int]]] = {}
        for res_no, payload in self._connection.execute(
            "SELECT res_no, payload FROM reservation_event WHERE kind = 'answered' ORDER BY seq"
        ):
            relevance = json.loads(str(payload)).get(DECISION_RELEVANCE_KEY)
            if isinstance(relevance, dict) and isinstance(relevance.get("tag"), str):
                decision = relevance.get("decision_no")
                found[int(res_no)] = (relevance["tag"], None if decision is None else int(decision))
        return found

    def answered_numbers(self, res_no: int) -> FrozenSet[int]:
        """행위자가 응답한 번호 전량.

        ``presented`` ∖ ``answered`` 차집합이 «봤고 관계없음»(무관)과 «판단
        없음»(무응답)을 가르는 재료다.
        """
        return self._numbers(res_no, "answered")

    def open_reservations(self) -> Tuple[int, ...]:
        """지금 열려 있는 예약 번호 전량(번호순)."""
        rows = self._connection.execute(
            "SELECT DISTINCT res_no FROM reservation_event"
            " WHERE kind = 'opened' ORDER BY res_no"
        ).fetchall()
        return tuple(
            res_no
            for res_no in (int(row[0]) for row in rows)
            if self.state(res_no) == STATE_OPEN
        )

    def due_for_expiry(self, now: float) -> Tuple[int, ...]:
        """만료 시각이 *now* 를 지난 **열린** 예약들 — 판정만 한다.

        만료 사건의 append는 호출자(스윕 op)의 몫이다 — 판정과 쓰기가 한 자리에
        섞이면 «판정하러 읽었더니 써 버렸다»가 되고, 만료의 loud 세 표면(로그·
        사건·다음 응답 고지)을 op가 조립할 수 없다.
        """
        due = []
        for res_no in self.open_reservations():
            payload = self.opened_payload(res_no)
            assert payload is not None  # open이면 opened가 있다.
            expires_at = float(payload[EXPIRES_AT_KEY])
            if expires_at <= now:
                due.append(res_no)
        if due:
            logger.debug(
                "open drafts past the expiry window %s (now %s)", due, now
            )
        return tuple(due)

    # ------------------------------------------------------------------ 내부

    def _parent_of(
        self, res_no: int, kind: str, payload: Mapping[str, Any]
    ) -> Optional[int]:
        """그 예약의 부모 — 열림이면 이 payload 의, 아니면 이미 누운 열림 사건의 ``parent_ref``."""
        opened = payload if kind == "opened" else self.opened_payload(res_no)
        if opened is None or opened.get(PARENT_KEY) is None:
            return None
        return int(opened[PARENT_KEY])

    def _numbers(self, res_no: int, kind: str) -> FrozenSet[int]:
        rows = self._connection.execute(
            "SELECT payload FROM reservation_event"
            " WHERE res_no = ? AND kind = ? ORDER BY seq",
            (res_no, kind),
        ).fetchall()
        numbers: set[int] = set()
        for row in rows:
            payload = json.loads(str(row[0]))
            numbers.update(int(number) for number in payload[NUMBERS_KEY])
        return frozenset(numbers)

    def _require_payload(self, kind: str, payload: Mapping[str, Any]) -> None:
        if kind == "opened" and EXPIRES_AT_KEY not in payload:
            raise ValueError(
                f"the opened event carries no expiry time ({EXPIRES_AT_KEY})"
                " - it is the only ground the expiry sweep has"
            )
        if kind in _NUMBERS_REQUIRED_KINDS and NUMBERS_KEY not in payload:
            raise ValueError(
                f"the {kind} event carries no number set ({NUMBERS_KEY}) - "
                "matching shown numbers against answers (R10) hangs on "
                "this one set"
            )


__all__ = [
    "ADOPTED_KEY",
    "DECISION_RELEVANCE_KEY",
    "DRAFT_OPEN_SECONDS",
    "EXPIRES_AT_KEY",
    "NUMBERS_KEY",
    "PARENT_KEY",
    "REPLACES_KEY",
    "STRUCTURED_SPEC_KEY",
    "STATE_OPEN",
    "STATE_UNKNOWN",
    "TERMINAL_KINDS",
    "ReservationLedger",
]
