"""DeliveredBodies — **이번 수명에 전문을 이미 건넨 것**의 장부.

한 자리에서 여러 번 예약하면 **같은 이웃이 예약마다 다시 전문으로 실린다**
(dogfood 실측 2026-08-13: 한 세션 대면 20회에 본문 171k자·그중 88%가 반복·같은
항목 최대 18회). 빠져 있던 축은 하나뿐이다 — «이번 수명에 이 본문을 이미
줬는가».

★**키는 (번호, 판 서수)다.** 번호만으로는 개정된 본문을 영영 안 주게 되고, 본문
해시로 하면 재분류 판(태그만 바뀐 판)을 못 잡는다. 판 서수는 «내용이든 자리든
무언가 새로 눕혀졌다»의 저장 사실이고, 그때는 다시 볼 값이 있다.

★**프로세스 메모리다 — DB에 눕히지 않는다.** 서버 프로세스 안에서 «이번 대화에
건넨 것»을 센다. 호스트가 서버를 세션보다 오래 살리거나 모델 문맥만 새로 여는
경계는 context epoch 표식이 명시적으로 끊는다. DB에 두면 다음 세션이(= 빈 컨텍스트로 시작한
행위자가) 영영 못 보는 항목이 생긴다. 은퇴가 그렇듯 이것도 **계산하는 것이지 기록
하는 것이 아니다**.

★**생략은 조용하지 않다**: 번호·요지·층 태그·부모·근거는 그대로 실리고
본문 자리만 비며, 그 자리에 **왜 비었고 어디로 가면 되는지**가 선다(:meth:`note`).
회수는 핀포인트 한 번이고 그 문은 검색 비용 0이다.

★**장부가 둘이다 — 본문 ⊥ 지도 산문**. 산문은 본문이 아니므로 항목
장부에 적히면 안 된다(적히면 그 항목의 전문을 준 적이 없는데 준 것이 된다). 그래서
키가 다른 두 벌이 한 객체 안에 서고 — 이쪽은 (번호, 판 서수), 저쪽은 산문의 **내용
주소** — 비우는 사건만 함께 진다(새 epoch는 앞 문맥의 노출을 잃으므로 둘 다 잊는다).

★**호출자가 써 보낸 본문도 «이미 건넨 것»이다**. 쓰기 표면이 확정 성공 뒤
그 node 의 (번호, 판 서수)를 본문 칸에 적는다. 그대로 확정하는 문은 본문을 싣지 않으므로, 셋째 칸
«이 컨텍스트에서 연 초안 번호»가 그 본문이 이 컨텍스트에 있는가를 답한다. 이 칸도 epoch 가 비운다.

★**새 context epoch는 장부를 비운다.** 물리 세션 시작이나 compact 뒤 가상 세션
시작에서 «이미 줬다»는 기억과 행위자가 실제로 쥔 것이 어긋난다. 그 순간은 훅이나
어댑터가 관측해 **그 세션의** epoch 로 남기고(:class:`~lncontextservice.surface.
session_state.SessionStateFile`), 이 장부는 표면 진입마다 제
문맥의 미소비 epoch 를 확인한다(:class:`EpochSource`) — 만료 판정자가 «표면 진입
확인 단독»으로 선 것과 같은 결이라 데몬도 폴링도 늘지 않는다. 옛 전역 표식
(:class:`~lncontextservice.surface.compaction_mark.CompactionMark`)은 어댑터 하나로
같은 자리에 선다 — 세션을 모르는 시험·in-process 무대의 것이다.

★**세션 추적을 못 믿는 자리는 생략을 보류한다**: 운용 파일을
못 읽거나, 새 경로에 옛 전역 표식만 보이거나(혼합 버전), 결속이 만료됐으면 «이미
줬다»가 어느 세션의 것인지 알 수 없다. 그때 이 장부는 세션 간 열람 생략을 **끄고**
(호출 안의 중복 제거는 응답 장부가 그대로 한다) 그 사실을 고지 하나로 드러낸다 —
조용히 옛 표식을 이 세션의 신호로 바꾸지 않는다.
"""

from __future__ import annotations

import logging
import threading
from typing import Dict, Hashable, Optional, Protocol, Set, Tuple, Union

from lncontext.body.notice import Notice
from lncontext.interface_text import (
    NOTICE_CONTEXT_EPOCH_CLEARED,
    NOTICE_BODIES_SENT_IN_FULL,
    NOTICE_SESSION_UNBOUND,
    text,
)
from lncontextservice.surface.compaction_mark import CompactionMark
from lninstallbase.installer_names import INSTALLER_MODULE, PROJECT_VERB

logger = logging.getLogger(__name__)

# session_unbound 가 싣는 고치는 명령 — 결속 실패는 훅의 배선이 푸는 일이고, 서버는 훅이 쓸
# 인터프리터를 모르므로 절대경로 없이 모듈 이름으로 말한다(이름은 installer_names 한 자리에서 읽는다).
PROJECT_INSTALL_LINE = f"python -m {INSTALLER_MODULE} {PROJECT_VERB}"

# 비우는 사유 — 로그에만 실린다(응답의 고지는 카탈로그의 문장이 짓는다).
CONTEXT_EPOCH_REASON = "a new model context started"

# 생략 보류의 사유 태그 — 고지의 값이다.
SUSPENDED_STATE_UNREADABLE = "session_state_unreadable"
SUSPENDED_LEGACY_MARK_ONLY = "legacy_mark_only"
SUSPENDED_BINDING_LOST = "binding_lost"
SUSPENDED_NO_SESSION = "no_session_id"
SUSPENDED_NOT_BOUND = "not_bound"


class EpochReadingLike(Protocol):
    """epoch 원천이 표면 진입마다 답하는 것 — 미소비 토큰 또는 보류 사유."""

    @property
    def token(self) -> Optional[Hashable]: ...

    @property
    def suspended(self) -> str: ...


class EpochSource(Protocol):
    """문맥 하나의 epoch 원천 — 세션 운용 파일이거나 옛 전역 표식이다."""

    def current(self) -> EpochReadingLike:
        """지금의 미소비 epoch — 없으면 토큰 없음, 못 믿으면 보류 사유."""

    def consume(self, token: Hashable) -> None:
        """이 문맥이 그 epoch 를 소비했다고 적는다."""


class SourceReading:
    __slots__ = ("token", "suspended")

    def __init__(self, token: Optional[Hashable] = None, suspended: str = "") -> None:
        self.token = token
        self.suspended = suspended


class CompactionMarkEpochs:
    """옛 전역 표식을 epoch 원천으로 — 세션을 모르는 무대의 어댑터.

    표식이 **이미 찍혀 있으면 그것을 «본 것»으로 삼고 시작한다** — 기동 이전의
    epoch는 비울 장부가 애초에 없으므로 신호가 아니다.
    """

    def __init__(self, mark: CompactionMark) -> None:
        self._mark = mark
        self._seen_at: Optional[float] = mark.stamped_at()

    def current(self) -> SourceReading:
        stamped = self._mark.stamped_at()
        if stamped is None or (self._seen_at is not None and stamped <= self._seen_at):
            return SourceReading()
        return SourceReading(token=stamped)

    def consume(self, token: Hashable) -> None:
        self._seen_at = float(token)  # type: ignore[arg-type]


class SuspendedEpochs:
    """언제나 보류인 원천 — 세션 ID 없이 선 문맥의 것."""

    def __init__(self, reason: str = SUSPENDED_NO_SESSION) -> None:
        self._reason = reason

    def current(self) -> SourceReading:
        return SourceReading(suspended=self._reason)

    def consume(self, token: Hashable) -> None:
        del token


class DeliveredBodies:
    """(번호 → 마지막으로 건넨 판 서수) 하나. 프로세스와 함께 나고 죽는다."""

    def __init__(
        self, source: Union[CompactionMark, EpochSource, None] = None
    ) -> None:
        """*source* 가 없으면 context epoch를 관측하지 않는다(시험·in-process의 정상 형태).

        :class:`~lncontextservice.surface.compaction_mark.CompactionMark` 를 그대로 주면
        옛 전역 표식의 어댑터로 선다 — 세션을 모르는 호출자의 호환 형태다.
        """
        if isinstance(source, CompactionMark):
            source = CompactionMarkEpochs(source)
        self._source: Optional[EpochSource] = source
        self._lock = threading.Lock()
        self._given: Dict[int, int] = {}
        # 잘린 앞부분만 건넨 번호 — 전문이 나간 것은 아니다.
        self._cut: Set[int] = set()
        # 번호로 여는 문이 전문을 낸 (번호, 판) — 축의 판정에만 쓰고 접기에는 쓰지 않는다.
        self._read: Set[Tuple[int, int]] = set()
        # 조각에 걸쳐 나가는 중인 (번호, 판) → 앞에서부터 이어져 나간 글자 수.
        self._reading: Dict[Tuple[int, int], int] = {}
        self._mapped: Set[str] = set()
        # 이 컨텍스트에서 연 초안 번호 — 새 epoch 가 본문·지도 칸과 함께 비운다.
        self._drafts: Set[int] = set()
        self._seen: Optional[Hashable] = None
        # 소비한 새 context epoch 의 수 — 쓰기 표면이 이 수가 바뀐 것을 보고 쓰기 집합을 비운다.
        self._epochs = 0
        # 생략 보류의 사유 — 비어 있으면 정상. 바뀌는 순간에만 고지한다.
        self._suspended: str = ""
        self._announced_suspension: str = ""
        self._entered = False
        # 진입 수 — 장부를 무는 문(refreshed)과 묻지 않는 문(standing)이 함께 센다. 문 하나를 감싼 자리가 그 문이
        # 이미 진입했는지를 이 수로 알아, 한 호출에 not_bound 판정이 두 번 서지 않는다.
        self._entries = 0

    # ------------------------------------------------------------ 표면 진입

    def refreshed(self) -> Tuple[Notice, ...]:
        """새 context epoch가 있었으면 장부를 비우고 그 사실을 고지로 낸다.

        표면이 성공하든 거절하든 **똑같이** 불려야 한다(:class:`~lncontext.
        surface.expiry_watch.ExpiryWatch` 와 같은 규율) — 거절만 반복하는 동안
        문맥 경계가 지나가면 그 창에서 본문이 조용히 빠진다.

        원천이 세션 추적을 못 믿는다고 답하면 생략을 보류하고 그 사실을 **전이
        시점에 한 번** 고지한다. 첫 진입의 not_bound는 정상 시작이므로 조용히
        보류하고, 다음 진입에도 계속될 때 고지한다.
        """
        if self._source is None:
            return ()
        reading = self._source.current()
        with self._lock:
            first_entry = not self._entered
            self._entered = True
            self._entries += 1
        if reading.suspended == SUSPENDED_NOT_BOUND and not first_entry:
            # 첫 호출 뒤에도 풀리지 않는 결속 실패 — 응답마다 사용자에게 전할 고지로 싣는다.
            return self._still_unbound()
        if reading.suspended:
            return self._suspend(
                reading.suspended,
                quiet=first_entry and reading.suspended == SUSPENDED_NOT_BOUND,
            )
        self._resume()
        token = reading.token
        if token is None:
            return ()
        with self._lock:
            if self._seen == token:
                return ()
            self._seen = token
            self._epochs += 1
        forgotten = self.forget_all(CONTEXT_EPOCH_REASON)
        self._source.consume(token)
        if forgotten == 0:
            return ()
        return (
            Notice(
                kind=NOTICE_CONTEXT_EPOCH_CLEARED,
                values={"bodies_dropped": forgotten},
            ),
        )

    def _suspend(self, reason: str, *, quiet: bool = False) -> Tuple[Notice, ...]:
        with self._lock:
            self._suspended = reason
            if self._announced_suspension == reason:
                return ()
            if not quiet:
                self._announced_suspension = reason
        # 보류 중의 장부는 판정에 쓰이지 않으므로 비운다 — 옛 문맥의 «이미
        # 줬다»가 추적이 돌아온 뒤에도 남아 있으면 그때 조용히 빠진다.
        self.forget_all(f"session tracking suspended ({reason})")
        if quiet:
            logger.debug("initial session binding pending; bodies are provided normally")
            return ()
        logger.warning(
            "cross-session elision is off — %s; every body is sent in full until the "
            "session is known (for not_bound that is the next call after the hook binds it)",
            reason,
        )
        return (
            Notice(
                kind=NOTICE_BODIES_SENT_IN_FULL,
                values={
                    "reason_tag": reason,
                    "message_text": text("notice.bodies_sent_in_full"),
                },
            ),
        )

    def epoch_pending(self) -> bool:
        """이 장부가 아직 소비하지 않은 새 context epoch 가 있는가 — 읽기만 하고 아무것도 바꾸지 않는다.

        쓰기 집합은 선언한 문맥에 묶이므로, 새 문맥이 기다리는 동안은 어느 문이 묻든 «미선언»이다. 보류 중이거나
        원천이 없으면 문맥 경계를 모르므로 아니다.
        """
        if self._source is None:
            return False
        reading = self._source.current()
        if reading.suspended or reading.token is None:
            return False
        with self._lock:
            return self._seen != reading.token

    def epochs_seen(self) -> int:
        """이 장부가 소비한 새 context epoch 의 수 — 늘었으면 새 모델 문맥이 열린 것이다."""
        with self._lock:
            return self._epochs

    def entries(self) -> int:
        """지금까지의 진입 수 — 문을 감싼 자리가 그 문이 진입했는지 보는 값이다."""
        with self._lock:
            return self._entries

    def standing(self) -> Tuple[Notice, ...]:
        """장부를 묻지 않는 문의 진입 — not_bound 판정만 하고 epoch 는 소비하지 않는다.

        get_nodes·get_subtree 같은 문은 본문 접기를 쓰지 않아 :meth:`refreshed` 를 부르지 않는다. 그래도 풀리지 않는
        결속 실패는 응답마다 실려야 하므로, 그 문들의 응답은 이 진입을 지난다. 첫 진입이면 지금처럼
        조용하고, 그 뒤 not_bound 면 :meth:`_still_unbound` 와 같은 고지 하나다. 다른 상태는 아무것도 바꾸지 않는다 —
        epoch 소비와 보류 해제는 장부를 무는 문의 일이다.
        """
        if self._source is None:
            return ()
        reading = self._source.current()
        with self._lock:
            first_entry = not self._entered
            self._entered = True
            self._entries += 1
        if reading.suspended == SUSPENDED_NOT_BOUND and not first_entry:
            return self._still_unbound()
        return ()

    def _still_unbound(self) -> Tuple[Notice, ...]:
        """첫 진입 뒤의 not_bound — 보류를 이어 가며 ``session_unbound`` 를 **진입마다** 하나 돌려준다.

        첫 진입의 not_bound 는 훅이 결속하기 전의 정상 순간이라 조용하다. 그 뒤에도 풀리지 않으면 훅이
        이 자리에 배선되지 않은 것이 가장 흔한 원인이고, 그 사실은 에이전트만 아는 한 번의 정보로 두지 않는다
        — 결속될 때까지 응답마다 싣고, 넘어가는 순간 error 로그를 남긴다. 같은 사실을
        ``bodies_sent_in_full`` 로 겹쳐 싣지 않는다.
        """
        with self._lock:
            self._suspended = SUSPENDED_NOT_BOUND
            transition = self._announced_suspension != SUSPENDED_NOT_BOUND
            self._announced_suspension = SUSPENDED_NOT_BOUND
        if transition:
            self.forget_all(f"session tracking suspended ({SUSPENDED_NOT_BOUND})")
            logger.error(
                "this session is still not bound after its first call — omission of bodies shown earlier is off, "
                "every body is sent in full, and %s stands on every response until a hook binds the session (the "
                "ln-context hooks are probably not wired where this agent runs)",
                NOTICE_SESSION_UNBOUND,
            )
        return (
            Notice(
                kind=NOTICE_SESSION_UNBOUND,
                values={
                    "reason_tag": SUSPENDED_NOT_BOUND,
                    "message_text": text("notice.session_unbound", installer_command=PROJECT_INSTALL_LINE),
                },
            ),
        )

    def _resume(self) -> None:
        with self._lock:
            if not self._suspended:
                return
            reason = self._suspended
            self._suspended = ""
            self._announced_suspension = ""
        logger.info("cross-session elision resumed (was suspended: %s)", reason)

    def suspended_reason(self) -> str:
        """지금 생략이 보류돼 있으면 그 사유 — 관측용."""
        with self._lock:
            return self._suspended

    # ------------------------------------------------------------------ 장부

    def remembers(self, item_no: int, ordinal: int) -> bool:
        """이 판의 본문을 이번 수명에 이미 건넸는가 — 보류 중이면 언제나 아니다."""
        with self._lock:
            if self._suspended:
                return False
            return self._given.get(item_no) == ordinal

    def remembers_whole(self, item_no: int, ordinal: int) -> bool:
        """이 판의 **전문**을 이번 수명에 건넸는가 — 잘린 앞부분만 건넨 것은 아니다.

        번호로 여는 문이 낸 전문도 건넨 것이다.
        """
        with self._lock:
            if self._suspended:
                return False
            if (item_no, ordinal) in self._read:
                return True
            return self._given.get(item_no) == ordinal and item_no not in self._cut

    def record_read(self, item_no: int, ordinal: int) -> None:
        """번호로 여는 문이 이 판의 전문을 냈다 — :meth:`remembers` (접기)는 이것을 보지 않는다."""
        with self._lock:
            if not self._suspended:
                self._read.add((item_no, ordinal))

    def record_read_part(self, item_no: int, ordinal: int, start: int, end: int, *, last: bool) -> None:
        """조각 하나가 나갔다 — 앞에서부터 빈틈없이 나간 자리가 글의 끝에 닿았을 때만 전문이다.

        같은 판의 글은 바뀌지 않으므로 자리는 늘기만 한다: 읽다 만 보고서와 다시 읽은 보고서의 조각이 섞여도 나간
        글의 합으로 센다. 시작이 그 자리보다 뒤인 조각은 사이가 비어 세지 않는다.
        """
        key = (item_no, ordinal)
        with self._lock:
            reached = self._reading.get(key, 0)
            if self._suspended or start > reached:
                return
            if last:
                self._reading.pop(key, None)
                self._read.add(key)
            else:
                self._reading[key] = max(reached, end)

    def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
        """건넸다고 적는다 — 같은 번호의 새 판은 옛 표식을 덮는다. 전문을 건넨 판은 뒤의 앞부분이 되돌리지 않는다."""
        with self._lock:
            if self._suspended:
                return
            if whole:
                self._cut.discard(item_no)
            elif self._given.get(item_no) != ordinal:
                self._cut.add(item_no)
            self._given[item_no] = ordinal

    # ------------------------------------------------------ 이 컨텍스트의 초안

    def record_draft(self, draft_no: int) -> None:
        """이 컨텍스트에서 연 초안 번호를 적는다 — 보류 중이면 적지 않는다.

        그대로 확정하는 문은 본문을 싣지 않으므로, 그 본문이 이 컨텍스트에 있는가는 «이
        컨텍스트에서 그 초안을 열었는가»로만 안다.
        """
        with self._lock:
            if self._suspended:
                return
            self._drafts.add(draft_no)

    def take_draft(self, draft_no: int) -> bool:
        """그 초안을 이 컨텍스트에서 열었는가를 묻고 칸에서 뺀다 — 확정과 취소가 부른다."""
        with self._lock:
            if draft_no not in self._drafts:
                return False
            self._drafts.discard(draft_no)
            return not self._suspended

    # -------------------------------------------------------- 지도 산문 장부

    def remembers_map(self, address: str) -> bool:
        """이 산문을 이번 수명에 이미 실었는가 — 키는 **내용 주소**다.

        번호가 아니라 내용 주소인 이유는 묶음이 계산 뷰이기 때문이다: 구성원이
        하나 바뀌면 그것은 다른 산문이고, 그때는 다시 볼 값이 있다.
        """
        with self._lock:
            if self._suspended:
                return False
            return address in self._mapped

    def record_map(self, address: str) -> None:
        """실었다고 적는다 — 항목 장부에는 **아무것도 적지 않는다**."""
        with self._lock:
            if self._suspended:
                return
            self._mapped.add(address)

    # ------------------------------------------------------------------ 비우기

    def forget_all(self, reason: str) -> int:
        """장부 **둘**을 비우고 본문 건수를 돌려준다 — 비운 사실은 로그로 뜬다.

        돌려주는 수가 본문 몫인 것은 이 값을 읽는 자리가 «본문을 다시 싣는다»는
        고지 하나이기 때문이다(:meth:`refreshed`). 산문 몫은 로그가 말한다 —
        고지 문면에 수를 하나 더 얹으면 그 줄이 매번 길어진다.
        """
        with self._lock:
            # 번호로 여는 문만 낸 글도 이 문맥이 잃는 글이다 — 그 둘을 합해 센다.
            forgotten = len(set(self._given) | {item_no for item_no, _ in self._read})
            mapped = len(self._mapped)
            drafts = len(self._drafts)
            self._given.clear()
            self._cut.clear()
            self._read.clear()
            self._reading.clear()
            self._mapped.clear()
            self._drafts.clear()
        if forgotten or mapped or drafts:
            logger.info(
                "lifetime ledger cleared — %d bodies, %d signpost prose "
                "entries, %d drafts opened in this context (reason: %s)",
                forgotten,
                mapped,
                drafts,
                reason,
            )
        return forgotten

    def size(self) -> int:
        """지금 장부에 든 항목 수 — 관측용(응답에 싣지 않는다)."""
        with self._lock:
            return len(self._given)

    def map_size(self) -> int:
        """지금 장부에 든 산문 편 수 — 관측용(응답에 싣지 않는다)."""
        with self._lock:
            return len(self._mapped)

    def draft_count(self) -> int:
        """지금 칸에 든 이 컨텍스트의 초안 수 — 관측용(응답에 싣지 않는다)."""
        with self._lock:
            return len(self._drafts)
