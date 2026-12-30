"""CallerScopedBodies — 열람 장부를 호출자 key 단위로 가른다.

연결 하나에 장부 하나(:class:`~lncontextservice.surface.delivered_bodies.DeliveredBodies`)였던
자리에서, 귀속된 호출(:func:`~lncontextservice.surface.call_attribution.active_caller`)은 제
호출자 key 의 장부를 쓴다 — 서브에이전트는 부모가 본 본문의 생략을 물려받지 않고,
/clear 뒤의 새 session_id 는 빈 장부로 시작한다. 귀속이 없는 호출은 연결의
장부(이 객체 자신) 그대로다 — 지금까지의 동작이다.

호출자 장부의 epoch 원천은 :class:`CallerEpochs` 다: 그 호출자의 메인 세션 번호를 표면
진입마다 읽어 바뀌었으면 비운다. 서브에이전트 칸은 메인 세션의 번호를 함께 쓰므로,
세션 epoch 초기화(startup·compact·clear)가 그 세션 key 와 딸린 에이전트 key 의 장부를
함께 비운다. 종료 세대를 읽는 자리를 받으면(direct 조립) 그 호출자의 종료 세대도 같은
토큰에 실린다 — 다른 프로세스의 훅이 그 호출자를 끝냈으면 그 호출자의 장부만 비워진다
(:mod:`~lncontextservice.surface.caller_terminations`).

호출자 장부는 메모리이고 상한이 있다(:data:`MAX_CALLER_LEDGERS`) — 넘치면 오래 안 쓴
것부터 버린다. 버린 장부의 호출자는 다음 호출에서 빈 장부로 다시 서므로 본문이 전문으로
다시 실릴 뿐이다(안전한 쪽).
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Callable, Hashable, Optional, Tuple, Union

from lncontext.body.notice import Notice
from lncontextservice.surface.call_attribution import active_caller
from lncontextservice.surface.caller_terminations import TerminationToken, TerminationWatch
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import (
    SUSPENDED_STATE_UNREADABLE,
    DeliveredBodies,
    EpochSource,
    SourceReading,
)

logger = logging.getLogger(__name__)

MAX_CALLER_LEDGERS = 64

# 메인 세션의 epoch 토큰을 읽는 자리 — 없으면 ``None``, 못 읽으면 예외.
EpochReader = Callable[[], Optional[Hashable]]
# 그 호출자의 종료 세대를 읽는 자리 — 없으면 ``None``, 못 읽으면 예외.
TerminationReader = Callable[[], Optional[TerminationToken]]


class CallerEpochs:
    """호출자 장부의 epoch 원천 — 메인 세션의 번호나 그 호출자의 종료 세대가 바뀌면 토큰이 바뀐다.

    *termination_reader* 가 없으면 토큰은 메인 세션의 번호 그대로다(종료를 같은
    프로세스의 장부에서 직접 지우는 자리). 있으면 토큰은 (메인 세션 토큰, 이미 본 가장 새 종료
    세대)다: 새 종료 세대가 보이면 토큰이 바뀌어 그 호출자의 장부만 비워지고, 같거나
    옛 세대는 토큰을 바꾸지 않는다(:class:`~lncontextservice.surface.caller_terminations.
    TerminationWatch`). 어느 쪽이든 읽기 실패는 «비웠다»가 아니라 생략 보류로 드러난다.
    """

    def __init__(
        self,
        reader: EpochReader,
        caller: str,
        termination_reader: Optional[TerminationReader] = None,
    ) -> None:
        self._reader = reader
        self._caller = caller
        self._termination_reader = termination_reader
        self._terminations = TerminationWatch(caller)

    def current(self) -> SourceReading:
        try:
            token = self._reader()
            terminated = (
                None if self._termination_reader is None else self._termination_reader()
            )
        except Exception as broken:  # noqa: BLE001 — 읽기 실패는 보류로 드러낸다.
            logger.error(
                "session epoch or termination of caller %s could not be read — %s; "
                "cross-session elision is suspended for that caller", self._caller, broken,
            )
            return SourceReading(suspended=SUSPENDED_STATE_UNREADABLE)
        if self._termination_reader is None:
            return SourceReading(token=token)
        latest = self._terminations.latest(terminated)
        if token is None and latest is None:
            return SourceReading()
        return SourceReading(token=(token, latest))

    def consume(self, token: Hashable) -> None:
        # 소비 위치는 장부 자신이 기억한다(:meth:`DeliveredBodies.refreshed` 의 ``_seen``).
        del token


class CallerScopedBodies(DeliveredBodies):
    """연결의 장부 + 호출자 key 별 장부 — 지금 호출의 귀속이 고른다."""

    def __init__(
        self,
        source: Union[CompactionMark, EpochSource, None],
        caller_epochs: Callable[[str], EpochSource],
    ) -> None:
        super().__init__(source)
        self._caller_epochs = caller_epochs
        self._callers: "OrderedDict[str, DeliveredBodies]" = OrderedDict()
        self._callers_lock = threading.Lock()

    def _for_caller(self) -> Optional[DeliveredBodies]:
        caller = active_caller()
        if not caller:
            return None
        with self._callers_lock:
            found = self._callers.pop(caller, None)
            if found is None:
                found = DeliveredBodies(self._caller_epochs(caller))
                logger.debug("caller ledger opened — %s", caller)
            self._callers[caller] = found
            while len(self._callers) > MAX_CALLER_LEDGERS:
                dropped, _ = self._callers.popitem(last=False)
                logger.info(
                    "caller ledger of %s dropped at the cap %d — its bodies are sent in "
                    "full again", dropped, MAX_CALLER_LEDGERS,
                )
        return found

    def standing_ledger_of(self, caller: str) -> Optional[DeliveredBodies]:
        """그 호출자의 장부 — 없으면 ``None`` 이다. 열지도, 쓴 차례를 바꾸지도 않는다(설계의 읽기)."""
        with self._callers_lock:
            return self._callers.get(caller)

    def forget_caller(self, caller: str) -> bool:
        """그 호출자 key 의 장부를 버린다(서브에이전트 종료) — 있었으면 참."""
        with self._callers_lock:
            return self._callers.pop(caller, None) is not None

    def caller_keys(self) -> Tuple[str, ...]:
        """지금 장부를 쥔 호출자 key — 관측용."""
        with self._callers_lock:
            return tuple(self._callers)

    # ------------------------------------------------------------ 위임

    def refreshed(self) -> Tuple[Notice, ...]:
        child = self._for_caller()
        return super().refreshed() if child is None else child.refreshed()

    def standing(self) -> Tuple[Notice, ...]:
        child = self._for_caller()
        return super().standing() if child is None else child.standing()

    def entries(self) -> int:
        child = self._for_caller()
        return super().entries() if child is None else child.entries()

    def epochs_seen(self) -> int:
        child = self._for_caller()
        return super().epochs_seen() if child is None else child.epochs_seen()

    def epoch_pending(self) -> bool:
        child = self._for_caller()
        return super().epoch_pending() if child is None else child.epoch_pending()

    def suspended_reason(self) -> str:
        child = self._for_caller()
        return super().suspended_reason() if child is None else child.suspended_reason()

    def remembers(self, item_no: int, ordinal: int) -> bool:
        child = self._for_caller()
        if child is None:
            return super().remembers(item_no, ordinal)
        return child.remembers(item_no, ordinal)

    def remembers_whole(self, item_no: int, ordinal: int) -> bool:
        child = self._for_caller()
        if child is None:
            return super().remembers_whole(item_no, ordinal)
        return child.remembers_whole(item_no, ordinal)

    def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
        child = self._for_caller()
        if child is None:
            super().record(item_no, ordinal, whole=whole)
        else:
            child.record(item_no, ordinal, whole=whole)

    def record_read(self, item_no: int, ordinal: int) -> None:
        child = self._for_caller()
        if child is None:
            super().record_read(item_no, ordinal)
        else:
            child.record_read(item_no, ordinal)

    def record_read_part(self, item_no: int, ordinal: int, start: int, end: int, *, last: bool) -> None:
        child = self._for_caller()
        if child is None:
            super().record_read_part(item_no, ordinal, start, end, last=last)
        else:
            child.record_read_part(item_no, ordinal, start, end, last=last)

    def record_draft(self, draft_no: int) -> None:
        child = self._for_caller()
        if child is None:
            super().record_draft(draft_no)
        else:
            child.record_draft(draft_no)

    def take_draft(self, draft_no: int) -> bool:
        child = self._for_caller()
        return super().take_draft(draft_no) if child is None else child.take_draft(draft_no)

    def draft_count(self) -> int:
        child = self._for_caller()
        return super().draft_count() if child is None else child.draft_count()

    def remembers_map(self, address: str) -> bool:
        child = self._for_caller()
        return super().remembers_map(address) if child is None else child.remembers_map(address)

    def record_map(self, address: str) -> None:
        child = self._for_caller()
        if child is None:
            super().record_map(address)
        else:
            child.record_map(address)

    def forget_all(self, reason: str) -> int:
        child = self._for_caller()
        return super().forget_all(reason) if child is None else child.forget_all(reason)

    def size(self) -> int:
        child = self._for_caller()
        return super().size() if child is None else child.size()

    def map_size(self) -> int:
        child = self._for_caller()
        return super().map_size() if child is None else child.map_size()


__all__ = ["CallerEpochs", "CallerScopedBodies", "MAX_CALLER_LEDGERS", "TerminationReader"]
