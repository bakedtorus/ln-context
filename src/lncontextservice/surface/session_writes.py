"""SessionWrites — 연결 문맥 하나가 **제 세션의 쓴 번호**를 적고 읽는 자리.

쓰기 표면은 확정이 성공하면 :meth:`SessionWrites.note_written` 을 부르고, 읽기
표면의 ``get_unresolved_leaves`` 는 기점 인자가 없으면 :meth:`SessionWrites.
written_nos` 를 TODO 지도에 준다. 목록이 사는 자리는 무대마다 다르다:

- direct(직접 stdio) — 저장소 옆 세션 운용 파일의 세션 항목
  (:class:`FileSessionWrites` → :class:`~lncontextservice.surface.session_state.
  SessionStateFile`). 훅도 같은 파일을 읽는다.
- Hermes(로컬 저장소) — 플러그인 프로세스 메모리의 세션 문 하나
  (:class:`MemorySessionWrites`). 문맥 = 세션이라 결속 전이 없다.

목록의 규칙(맨 뒤에 넣기·옮기기·상한)은 :mod:`~lncontextservice.surface.written_nos`
하나가 진다. 이 모듈은 «어디에 적나»의 seam 뿐이다.

★**귀속된 호출은 호출자 key 의 목록을 쓴다**: 호출 귀속
(:func:`~lncontextservice.surface.call_attribution.active_caller`)이 호출자를 정했으면 연결의
결속이 아니라 그 호출자 key 의 항목에 적고 읽는다 — 서브에이전트는 부모의 목록을
물려받지 않는다. 귀속이 없으면 지금처럼 연결이 결속한 세션이다.

★**적기 실패는 쓰기를 무르지 않는다**: 쓰기는 이미 저장소에 누웠다. 실패는 error
로그로 띄우고, 그 세션의 다음 지도는 목록이 모자란 채 서거나 저장소 전체로
간다.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional, Protocol, Tuple

from lncontextservice.surface.call_attribution import active_caller
from lncontextservice.surface.session_state import SessionStateFile, SessionStateUnreadable
from lncontextservice.surface.written_nos import with_written

logger = logging.getLogger(__name__)


class RoleSlot(Protocol):
    """호출자의 쓰기 집합 칸 — 아래 세션 자리들이 written_nos 옆에 함께 진다.

    두 읽기가 있다: :meth:`role_ids` 는 이 모델 문맥에서 선언한 역할(쓰기 판정이 읽는다)이고,
    :meth:`recorded_role_ids` 는 그 호출자에 적힌 역할(새 문맥이 열려도 남는다 — refuse 의 변경 판정과
    재공급 줄이 읽는다). 적힌 역할을 비우는 것은 빈 집합의 선언과 /clear(새 호출자 key)뿐이다.
    """

    def role_ids(self) -> Tuple[str, ...]: ...

    def recorded_role_ids(self) -> Tuple[str, ...]: ...

    def set_role_ids(self, tags: Tuple[str, ...]) -> None: ...

    def retire_for_new_context(self) -> None:
        """이 연결의 장부가 새 모델 문맥을 소비했다 — 문맥을 스스로 재지 못하는 칸만 그 선언을 거둔다."""


class SessionWrites(Protocol):
    """세션의 쓴 번호 — 적기 하나와 읽기 하나 — 와 그 옆의 쓰기 집합 칸."""

    def note_written(self, item_no: int) -> None:
        """쓰기가 성공한 node 번호를 적는다."""

    def written_nos(self) -> Optional[Tuple[int, ...]]:
        """제 세션의 ``written_nos`` — 세션을 모르거나 못 읽으면 ``None``."""

    def role_ids(self) -> Tuple[str, ...]:
        """지금 호출자의 쓰기 집합 — 미정이면 빈 꼴. 못 읽으면 예외가 올라간다."""

    def set_role_ids(self, tags: Tuple[str, ...]) -> None:
        """지금 호출자의 쓰기 집합을 세운다 — 빈 꼴은 미정이다."""

    def recorded_role_ids(self) -> Tuple[str, ...]:
        """지금 호출자에 적힌 쓰기 집합 — 새 모델 문맥이 열려도 남는다."""

    def retire_for_new_context(self) -> None:
        """새 모델 문맥 — 문맥을 스스로 재지 못하는 칸만 선언을 거둔다."""


class FileSessionWrites:
    """direct — 저장소 옆 세션 운용 파일에 적는다(결속 전은 문맥의 pending)."""

    def __init__(self, state: Optional[SessionStateFile], context_id: str) -> None:
        self._state = state
        self._context = context_id
        # 호출자를 못 정한 연결(귀속도 결속도 없다)의 쓰기 집합 — 이 연결의 메모리다.
        self._unbound = MemorySessionWrites()

    def _caller_key(self) -> str:
        """쓰기 집합의 칸 — 귀속된 호출자, 아니면 연결이 결속한 세션, 아니면 빈 문자열.

        칸이 선 모델 문맥은 운용 파일이 그 세션의 epoch 토큰으로 잰다 — 연결의 장부가 epoch 를
        소비했는지는 들지 않으므로, MCP 재연결·서버 재기동·resume 은 역할을 풀지 않고 컴팩션만 푼다.
        """
        caller = active_caller()
        if caller or self._state is None:
            return caller
        return self._state.bound_session_of(self._context)

    def role_ids(self) -> Tuple[str, ...]:
        key = self._caller_key()
        if not key or self._state is None:
            return self._unbound.role_ids()
        return self._state.role_ids_for(key)

    def recorded_role_ids(self) -> Tuple[str, ...]:
        key = self._caller_key()
        if not key or self._state is None:
            return self._unbound.recorded_role_ids()
        return self._state.recorded_role_ids_for(key)

    def set_role_ids(self, tags: Tuple[str, ...]) -> None:
        key = self._caller_key()
        if not key or self._state is None:
            logger.warning(
                "writing set %s held for context %s in memory — no caller is attributed "
                "and the connection is not bound to a session yet", list(tags), self._context,
            )
            self._unbound.set_role_ids(tags)
            return
        self._state.set_role_ids_for(key, tags)

    def retire_for_new_context(self) -> None:
        # 파일의 칸은 세션 epoch 토큰으로 문맥을 스스로 잰다 — 연결 메모리의 칸만 거둔다.
        self._unbound.retire_for_new_context()

    def note_written(self, item_no: int) -> None:
        if self._state is None:
            logger.debug(
                "written node %d not noted — this store has no session state file "
                "(in-memory store)", item_no,
            )
            return
        caller = active_caller()
        try:
            if caller:
                self._state.note_written_for(caller, item_no)
            else:
                self._state.note_written(self._context, item_no)
        except (TimeoutError, OSError, SessionStateUnreadable) as failed:
            logger.error(
                "written node %d could not be noted for context %s — %s (the session's "
                "map after compaction will not list it)", item_no, self._context, failed,
            )

    def written_nos(self) -> Optional[Tuple[int, ...]]:
        if self._state is None:
            return None
        caller = active_caller()
        if caller:
            try:
                return self._state.written_nos_for(caller)
            except SessionStateUnreadable as broken:
                logger.error(
                    "session written list unreadable for caller %s — %s; the map falls "
                    "back to the store's writes", caller, broken,
                )
                return None
        try:
            found = self._state.written_nos_of_context(self._context)
        except SessionStateUnreadable as broken:
            logger.error(
                "session written list unreadable for context %s — %s; the map falls back "
                "to the store's writes", self._context, broken,
            )
            return None
        if found is None:
            logger.info(
                "context %s is not bound to a session yet — the map uses the store's "
                "writes", self._context,
            )
        return found


class EpochBoundSlot:
    """메모리 칸을 선언한 문맥에 묶는다 — 새 context epoch 가 기다리면 «미선언»으로 읽힌다.

    세션 운용 파일이 없는 무대(조립의 기본 표면)의 칸만 이것으로 감싼다: 그 칸은 세션 epoch 토큰을 모르므로
    이 연결의 장부가 기다리는 epoch 로 문맥을 잰다. 파일의 칸은 세션 epoch 토큰으로 스스로 잰다 —
    장부 기준은 새 연결이 이미 선 epoch 를 새것으로 읽어 재연결만으로도 역할을 풀기 때문이다.
    """

    def __init__(self, inner: RoleSlot, epoch_pending: Callable[[], bool]) -> None:
        self._inner = inner
        self._epoch_pending = epoch_pending

    def role_ids(self) -> Tuple[str, ...]:
        if self._epoch_pending():
            logger.debug("a new model context waits — the writing set reads as undeclared")
            return ()
        return self._inner.role_ids()

    def recorded_role_ids(self) -> Tuple[str, ...]:
        return self._inner.recorded_role_ids()

    def set_role_ids(self, tags: Tuple[str, ...]) -> None:
        self._inner.set_role_ids(tags)

    def retire_for_new_context(self) -> None:
        self._inner.retire_for_new_context()


class MemorySessionWrites:
    """Hermes(로컬) — 세션 문 하나의 메모리. 문맥이 곧 세션이라 결속 전이 없다."""

    def __init__(self) -> None:
        self._nos: Tuple[int, ...] = ()
        self._tags: Tuple[str, ...] = ()
        # 적힌 역할 — 새 모델 문맥이 선언을 거둬도 남는다.
        self._recorded: Tuple[str, ...] = ()
        self._lock = threading.Lock()

    def role_ids(self) -> Tuple[str, ...]:
        with self._lock:
            return self._tags

    def recorded_role_ids(self) -> Tuple[str, ...]:
        with self._lock:
            return self._recorded

    def set_role_ids(self, tags: Tuple[str, ...]) -> None:
        with self._lock:
            self._tags = tags
            self._recorded = tags

    def retire_for_new_context(self) -> None:
        # 메모리 칸은 문맥을 스스로 재지 못한다 — 장부가 새 문맥을 소비하면 선언을 거두고 적힌 역할은 남긴다.
        with self._lock:
            if self._tags:
                logger.info("a new model context began — the writing set %s is undeclared", list(self._tags))
            self._tags = ()

    def note_written(self, item_no: int) -> None:
        with self._lock:
            self._nos = with_written(self._nos, item_no)

    def written_nos(self) -> Optional[Tuple[int, ...]]:
        with self._lock:
            return self._nos


class SessionDoorWrites:
    """Hermes 로컬의 세션 문 하나 — 쓴 번호는 문의 메모리, 쓰기 집합은 저장소 옆 세션 운용 파일.

    쓴 번호는 지금처럼 플러그인 프로세스 메모리에 살고, 쓰기 집합만 운용 파일의 그 세션 칸에 산다 —
    플러그인이 다시 떠도 역할이 남고, 압축이 준 새 session id 에는 계보가 앞 역할을 옮긴다.
    """

    def __init__(self, state: Optional[SessionStateFile], context_id: str) -> None:
        self._written = MemorySessionWrites()
        self._role = FileSessionWrites(state, context_id)

    def note_written(self, item_no: int) -> None:
        self._written.note_written(item_no)

    def written_nos(self) -> Optional[Tuple[int, ...]]:
        return self._written.written_nos()

    def role_ids(self) -> Tuple[str, ...]:
        return self._role.role_ids()

    def recorded_role_ids(self) -> Tuple[str, ...]:
        return self._role.recorded_role_ids()

    def set_role_ids(self, tags: Tuple[str, ...]) -> None:
        self._role.set_role_ids(tags)

    def retire_for_new_context(self) -> None:
        self._role.retire_for_new_context()


__all__ = [
    "EpochBoundSlot", "FileSessionWrites", "MemorySessionWrites", "SessionDoorWrites", "SessionWrites", "RoleSlot",
]
