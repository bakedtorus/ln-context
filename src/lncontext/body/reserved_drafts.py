"""ReservedDrafts — 예약 초안 장부, **프로세스 메모리**.

예약이 연 뒤 확정까지 들고 있어야 하는 재료(요지·본문·층 태그)가 사는 자리다.
소비자는 둘뿐이고 둘 다 **한 서버 수명 안의 일**이다: «예약본 그대로 확정»
(``as_reserved``)의 내용 출처와, 등록 표류(R11)를 재는 기준 본문.

★**원장에 두지 않는다.** :class:`~lncontext.body.reservation_ledger.
ReservationLedger` 의 저장 필수분은 셋뿐이고(``opened.expires_at`` ·
``presented.numbers`` · ``answered.numbers``) 본문·요지는 거기 없다. 사건 열은
append-only라 예약 하나가 열릴 때마다 본문 사본이 영구히 눕는데, 그 사본을 읽는
코드는 확정 전까지의 짧은 창에만 있다 — 실측에서 원장이 백업의 66%(1.5MB)를
차지했고 대부분이 이 사본이었다. **수명이 짧은 재료를 영구 열에 적는 것이
병**이고, 처방은 재료를 그 수명의 자리로 옮기는 것이다.

★**라이터 스레드가 소유한다 — 그래서 락이 없다.** 이 장부를 만지는 것은 전부
:class:`~lncontext.store.durable_writer.DurableWriter` 의 큐를 지난 op이고(읽기
op인 :class:`~lncontextservice.surface.reserved_body_probe.ReservedBodyProbe` 도 같은
큐를 지난다), 라이터는 op을 한 스레드에서 순차 실행한다. 표면 스레드가 이 객체를
직접 만지는 경로는 없다.

★**부재는 정상적으로 일어나고, 조용히 접지 않는다.** 서버가 다시 뜨거나 다른
프로세스가 연 예약이면 이 장부에 그 번호가 없다 — 예약 자체는 원장에 살아 있으므로
«없는 예약»이 아니라 «이 수명에 본문이 없다»가 그 자리의 사실이고, 그 말은 등록
검증이 loud 거절로 한다(내용을 빈 문자열로 채워 눕히면 조용한 유실이 된다).

★**정리는 종결마다.** 확정·취소·만료가 초안을 지운다. 형제 프로세스가 내 예약을
만료·확정시킨 것을 나중에 발견한 자리(등록·취소의 상태 거절)도 같이 지운다 —
그렇게 해야 장부의 크기가 «지금 이 프로세스에서 열려 있는 예약 수»로 유계다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReservedDraft:
    """예약 하나가 확정에 쓸 재료 — 요지·본문·층 태그.

    셋을 한 값객체로 묶는 이유: 확정은 이 셋을 **함께** 갈아끼우고(둘만 바꾸면
    반쪽 확정이 된다), 표류는 그중 본문 하나만 본다. 나머지 예약 사실(만료 시각·
    상위 후보)은 계산에 쓰이는 **저장된 사실**이라 원장에 남는다.
    """

    gist: str
    body: str
    stage_tag: str


class ReservedDrafts:
    """번호 → 초안. 라이터 스레드 소유라 락이 없다(위 도크)."""

    def __init__(self) -> None:
        self._drafts: Dict[int, ReservedDraft] = {}

    def seat(self, res_no: int, draft: ReservedDraft) -> None:
        """초안 하나를 앉힌다 — 같은 번호에 다시 앉히면 덮는다.

        덮는 자리가 실제로 있다: 표류 거절 뒤의 재대면이 제출 본문을 새 기준으로
        앉힌다(그 재대면이 곧 «이 내용은 정본과 마주쳤다»의 사건이다).
        """
        self._drafts[res_no] = draft
        logger.debug(
            "draft seated — number %d · stage tag %r · body %d chars "
            "· ledger %d",
            res_no,
            draft.stage_tag,
            len(draft.body),
            len(self._drafts),
        )

    def of(self, res_no: int) -> Optional[ReservedDraft]:
        """그 번호의 초안 — 이 수명에 없으면 ``None``.

        ``None`` 을 «내용 없음»으로 접지 않는 것은 부르는 쪽의 규율이다: 예약은
        원장에 살아 있을 수 있고, 그때 병은 «프로세스 경계를 넘었다» 하나다.
        """
        return self._drafts.get(res_no)

    def release(self, res_no: int) -> bool:
        """종결된 예약의 초안을 지운다 — 이미 없었으면 거짓(멱등).

        여러 자리에서 불려도 무해해야 한다: 종결 사건을 눕히는 op뿐 아니라, 형제
        프로세스가 먼저 닫은 것을 나중에 발견한 자리도 이걸 부른다.
        """
        draft = self._drafts.pop(res_no, None)
        if draft is None:
            return False
        logger.debug(
            "draft released — number %d · ledger %d", res_no, len(self._drafts)
        )
        return True

    def count(self) -> int:
        """지금 들고 있는 초안 수 — 누수 관측의 눈금(크기는 열린 예약에 유계)."""
        return len(self._drafts)
