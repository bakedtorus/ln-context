"""SessionRegistry — ``session_id`` 로 **살아 있는 사본**을 되찾는 표 하나.

호스트는 에이전트마다 플러그인 엔진을 :func:`copy.deepcopy` 한다(자식의 모델 변경이
부모의 스칼라를 흔들지 않게). 그런데 훅은 등록 시점에 **싱글턴을 닫아 넣은 채 한
번만** 등록된다 — 그래서 아무 장치가 없으면 훅은 싱글턴을 먹이고 ``compress``/
``on_session_start`` 는 per-agent 사본 위에서 도는, **상태가 둘로 갈린** 배선이
된다.

해법은 하나다: ``on_session_start`` 가 살아 있는 사본을 여기 등록하고, 훅은 이미
받고 있는 ``session_id`` 로 그 사본을 되찾는다.

★**명시 세션은 정확 일치만 인정한다.** 세션 식별자를 받은 조회는
:meth:`SessionRegistry.resolve_exact`(또는 그 조회에 보호를 더한
:meth:`SessionRegistry.hold_exact`)만 쓰고, 못 찾으면 ``None`` 이다 — 부르는 쪽은
그 세션의 기능을 내지 않고 사유를 말한다. 앞 판은 못 찾은 세션을 «마지막 활동
사본»으로 돌려줬는데, 축출 뒤에는 그 사본이 **다른 프로젝트의 살아 있는 세션**이라
주입과 쓰기가 남의 자리로 샜다. 식별 없는 사람의 명령만
:meth:`SessionRegistry.resolve_latest` 를 쓸 수 있고, 그 답으로 세션 귀속 자료를
만들지 않는다.

★**누수 방어는 훅 시점이 아니라 상한이 진다.** 호스트는 ``on_session_end`` 를 *세션
종료*가 아니라 **매 턴** 끝에 쏜다 — 그 훅에서 항목을 지우면 첫 턴이
끝나는 순간 라우팅이 끊긴다. 지우는 시점을 «훅의 뜻»으로 추론하는 대신, 표의
**크기**로 막는다 — 오래 전에 등록된 세션부터 축출한다(dict 는 삽입 순서를 보존한다).

★**사용 중인 사본은 축출하지 않는다.** 훅은 호출 동안 :meth:`SessionRegistry.
hold_exact` 로 그 항목에 보호 계수를 걸고, 축출은 보호된 항목을 건너뛴다. 상한에서
보호되지 않은 항목이 하나도 없으면 새 등록을 **거절한다**(``False`` 와 error 로그) —
사용 중인 사본을 빼앗는 대신 등록하려는 쪽이 제 사정을 크게 말한다. 호출이 이미
쥔 참조는 지역 변수라 표의 갱신·축출과 경합해도 다른 사본으로 바뀌지 않는다.

★**축출된 살아 있는 엔진은 스스로 돌아온다.** 호스트는 엔진 사본의 메서드를 직접
부르므로(매 턴 ``on_session_end``·응답 계수 등) 그 사본은 제 식별로
:meth:`SessionRegistry.reclaim` 을 불러 자리가 비어 있을 때만 다시 선다 — 같은
세션에 더 새로 등록된 사본이 있으면 그것을 덮지 않는다.

★**첫 축출은 크게 한 번 말한다.** 장수명 프로세스에서 축출은 정상이지만, 축출이
시작됐다는 것은 «동시에 살아 있는 세션이 상한을 넘겼다» = 축출된 세션의 훅이 그
엔진이 스스로 재등록할 때까지 기능을 못 내는 구간에 들어섰다는 뜻이다. 매번
떠들면 로그가 잠기고 한 번도 안 말하면 그 구간이 보이지 않으므로, **인스턴스당 한
번** 경고하고 그 뒤는 debug 로 흐른다.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import Dict, Generic, Iterator, Optional, TypeVar

logger = logging.getLogger(__name__)

# 동시에 살아 있는 세션 수의 넉넉한 상한 — **정책이 아니라 방어**다. 넘겼다고
# 잘못되는 것이 아니라, 넘긴 구간에서 축출된 세션의 훅이 그 엔진이 재등록할
# 때까지 주입·도구·상기를 내지 못한다(다른 사본으로는 떨어지지 않는다).
MAX_TRACKED_SESSIONS = 64

Live = TypeVar("Live")


class _Entry(Generic[Live]):
    """표의 칸 하나 — 사본과 그 사본을 지금 쓰고 있는 호출의 수."""

    __slots__ = ("live", "holds")

    def __init__(self, live: Live) -> None:
        self.live = live
        self.holds = 0


class SessionRegistry(Generic[Live]):
    """세션 하나 → 그 세션이 도는 사본 하나. **프로세스 전역·잠금 보호.**"""

    def __init__(self, cap: int = MAX_TRACKED_SESSIONS) -> None:
        self._cap = max(1, cap)
        self._lock = threading.RLock()
        self._by_session: Dict[str, _Entry[Live]] = {}
        self._eviction_announced = False

    # ------------------------------------------------------------------ 쓰기

    def remember(self, session_id: Optional[str], live: Live) -> bool:
        """이 세션의 살아 있는 사본을 적는다 — 적었으면 ``True``.

        같은 세션의 옛 칸은 새 사본으로 갈아 끼우고 표의 끝(가장 최근)으로
        옮긴다. 상한을 넘으면 보호되지 않은 가장 오래된 칸부터 축출하고, 축출할
        칸이 없으면 **거절한다**(모듈 도크). 식별 없는 등록은 적을 자리가 없다.
        """
        if not session_id:
            logger.error(
                "lnhermes: a live instance without a session id cannot be "
                "entered in the session table — hooks for it will provide "
                "no injection, surface tools or reminders"
            )
            return False
        with self._lock:
            self._by_session.pop(session_id, None)
            if not self._make_room():
                self._refuse(session_id)
                return False
            self._by_session[session_id] = _Entry(live)
            return True

    def reclaim(self, session_id: Optional[str], live: Live) -> bool:
        """축출된 사본이 **제 식별로** 돌아온다 — 칸이 비었을 때만 적는다.

        이미 이 사본이 서 있으면 아무것도 안 바꾼다(``True``). 같은 세션에 다른
        사본이 서 있으면 더 새로 등록된 쪽이므로 덮지 않는다(``False``).
        """
        if not session_id:
            return False
        with self._lock:
            standing = self._by_session.get(session_id)
            if standing is not None:
                return standing.live is live
            if not self._make_room():
                self._refuse(session_id)
                return False
            self._by_session[session_id] = _Entry(live)
            logger.info(
                "lnhermes: session %s re-entered the session table with its "
                "own live instance after an eviction",
                session_id,
            )
            return True

    # ------------------------------------------------------------------ 읽기

    def resolve_exact(self, session_id: Optional[str]) -> Optional[Live]:
        """**이 세션의** 사본만 — 없으면 ``None``(다른 사본으로 안 떨어진다).

        세션 식별자를 받은 조회의 유일한 문이다(모듈 도크). 돌려준 참조는 부르는
        쪽의 것이라 표가 뒤에 바뀌어도 그대로다; 호출 동안 축출까지 막으려면
        :meth:`hold_exact` 를 쓴다.
        """
        if not session_id:
            return None
        with self._lock:
            entry = self._by_session.get(session_id)
            return entry.live if entry is not None else None

    @contextmanager
    def hold_exact(self, session_id: Optional[str]) -> Iterator[Optional[Live]]:
        """:meth:`resolve_exact` 의 답을 **호출 동안 보호한 채** 내준다.

        블록 안에서 그 칸은 축출되지 않는다. 블록 안에서 같은 세션이 새 사본으로
        갈아 끼워져도 내준 참조는 바뀌지 않고, 보호 계수는 **잡은 칸**에서 풀린다.
        못 찾으면 ``None`` 을 내주고 아무것도 잡지 않는다.
        """
        entry: Optional[_Entry[Live]] = None
        if session_id:
            with self._lock:
                entry = self._by_session.get(session_id)
                if entry is not None:
                    entry.holds += 1
        try:
            yield entry.live if entry is not None else None
        finally:
            if entry is not None:
                with self._lock:
                    entry.holds -= 1

    def resolve_latest(self) -> Optional[Live]:
        """가장 최근에 등록된 사본 — **식별 없는 사람의 명령 전용**.

        세션 식별자를 받은 자리는 이 문을 쓰지 않는다. 이 답으로 세션 귀속 자료
        (주입·기록·저장소 쓰기)를 만들지 않는다 — 그 세션이 누구인지 이 답은
        보증하지 않는다.
        """
        with self._lock:
            if not self._by_session:
                return None
            return next(reversed(self._by_session.values())).live

    def tracked(self) -> int:
        """지금 표에 있는 세션 수 — 시험과 진단이 읽는다."""
        with self._lock:
            return len(self._by_session)

    def forget_all(self) -> None:
        """표를 비운다 — **시험 격리의 문**(프로세스 전역 표가 시험 사이에 샌다).

        실 배선에는 이 문을 부르는 자리가 없다: 누수 방어는 상한이 지고, 훅 시점
        해석으로 지우는 것이 매 턴 라우팅을 끊던 병이었다.
        """
        with self._lock:
            self._by_session.clear()

    # ------------------------------------------------------------------ 내부

    def _make_room(self) -> bool:
        """칸 하나를 더 넣을 자리를 만든다(부르는 쪽이 잠금 보유).

        보호되지 않은 칸을 오래된 순으로 축출하고, 그런 칸이 없으면 ``False``.
        """
        while len(self._by_session) >= self._cap:
            victim = next(
                (
                    session_id
                    for session_id, entry in self._by_session.items()
                    if entry.holds == 0
                ),
                None,
            )
            if victim is None:
                return False
            del self._by_session[victim]
            self._announce(victim)
        return True

    def _refuse(self, session_id: str) -> None:
        """등록 거절을 크게 말한다 — 무엇이 안 되는지까지."""
        logger.error(
            "lnhermes: session %s could not be entered in the session table — "
            "all %d entries are in use by running hook calls. Until it is "
            "entered, hooks for this session provide no injection, surface "
            "tools or reminders; the instance retries on its next host call.",
            session_id,
            self._cap,
        )

    def _announce(self, session_id: str) -> None:
        """축출을 알린다 — **처음 한 번만 크게**(모듈 도크)."""
        if self._eviction_announced:
            logger.debug(
                "lnhermes: evicting session %s (cap %d)",
                session_id,
                self._cap,
            )
            return
        self._eviction_announced = True
        logger.warning(
            "lnhermes: the session registry cap (%d) is exceeded, so the "
            "oldest session %s not in use is evicted. Until its instance "
            "re-enters the table on its next host call, hooks for that "
            "session provide no injection, surface tools or reminders — "
            "they are never served from another session's instance. Later "
            "evictions are logged at debug level.",
            self._cap,
            session_id,
        )
