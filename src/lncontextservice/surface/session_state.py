"""SessionStateFile — 프로젝트 하나의 **세션별 운용 상태**.

저장소 옆 ``session_state.json`` 하나가 «어느 호스트 세션이 어느 연결 문맥을 쥐고
있는가»와 «그 세션에 새 모델 문맥이 몇 번 열렸는가»를 든다. 노드·초안·번호는 저장소
정본의 것이고 여기에는 없다 — 이 파일이 지는 것은 문맥별 노출 장부
(:class:`~lncontextservice.surface.delivered_bodies.DeliveredBodies`)를 언제 비울지 하나다.

★**세션 키는 셋의 조합이다**: 저장소 귀속(이 파일의 자리), 호스트
출처의 이름공간(``claude``·``codex``·``hermes``), 호스트가 준 ``session_id``. 문맥
ID 는 연결·어댑터가 발급하는 별개의 식별자다. PID·소켓·cwd 로는 결속하지 않는다.

★**epoch 토큰은 벽시각이 아니라 (파일 세대, 결속 세대, 세션별 번호)다**:
벽시각은 기계 사이·시계 역행에서 비교가 깨진다. 파일 세대는 이 파일이
새로 태어난 횟수의 식별자, 결속 세대는 결속이 설 때마다 오르는 번호, 세션별 번호는
그 세션 안에서만 오른다. 결속 세대가 토큰에 있어야 인계 뒤 첫 대면이 이전 세션의
열람을 근거로 생략되지 않고(새 세션의 번호가 0 이거나 같아도 토큰이 다르다), 인계
전 토큰의 늦은 소비가 거절된다. 사건 ID 가 있으면 같은 사건의 중복
전달을 접는다.

★**결속은 멱등이고 다른 세션의 주장은 충돌이다**: 이미 결속된 문맥에
다른 세션이 오면 덮어쓰지 않고 ``conflict`` 로 답한다. 어댑터가 이전 키를 명시한
전환만 ``handoff`` 로 받는다. 늦은 훅의 역행은 결속 세대 번호가 막는다.

★**읽기 실패는 «없음»이 아니다**: 깨진 파일은 초기화하지 않고
:class:`SessionStateUnreadable` 로 올린다 — 읽는 쪽(장부)은 세션 간 열람 생략을 끄고
그 사실을 드러낸다. 잠금·원자 교체는 상기 상태 파일과 같은 부품이다.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from lnportableio.file_lock import exclusive_file_lock
from lncontextservice.surface.call_attribution import (
    RECORD_AT,
    RECORD_CALLER,
    bounded_records,
    main_session_of,
)
from lncontextservice.surface.caller_terminations import (
    TerminationToken,
    record_termination,
    termination_of,
)
from lncontextservice.surface.written_nos import joined, with_written
from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

SESSION_STATE_NAME = "session_state.json"
FORMAT_VERSION = 1

# 잠금 대기의 고정 상한 — 훅과 표면 호출 양쪽이 짧게 기다린다.
LOCK_TIMEOUT_SECONDS = 0.5
# 만료·축출의 단일 정책 — 상한은 상기 상태 파일과 같은 자릿수다.
MAX_SESSIONS = 1024
MAX_CONTEXTS = 1024
STALE_TTL_SECONDS = 7 * 86400
# 세션마다 기억하는 사건 ID 수 — 중복 전달은 이 창 안에서만 접힌다.
EVENT_WINDOW = 32
# 세션 항목의 칸 — 그 세션이 쓴 node 번호.
WRITTEN_NOS = "written_nos"
# 결속 전 연결 문맥의 쓰기 — 문맥 ID → 쓴 번호. 결속 때 세션의 목록 뒤에 붙는다.
PENDING_WRITTEN_NOS = "pending_written_nos"
# 호출 귀속 기록의 구획 — tool_use_id → {호출자 key, 기록 시각}. 상한·만료는
# :func:`~lncontextservice.surface.call_attribution.bounded_records` 가 진다.
ATTRIBUTIONS = "attributions"
# 세션(호출자) 항목의 칸 — 그 호출자가 선언한 역할의 식별자. 비었으면 미선언이다.
ROLE_IDS = "role_ids"
# 쓰기 집합이 «역할 필수» 아래에서 선언됐다는 표시 — 없는 옛 칸은 미선언으로 읽힌다.
# 판 3 은 칸이 선언 때의 세션 epoch 토큰을 함께 쥔다는 뜻이다 — 그 앞 판의 칸도 미선언이다.
ROLES_RULE = "roles_rule"
ROLES_RULE_VERSION = 3
# 칸을 선언한 모델 문맥 — (파일 세대, 메인 세션의 epoch 번호). 세션 epoch 가 오르면 칸은 미선언으로 읽힌다.
ROLES_EPOCH = "roles_epoch"
# 이 칸의 쓰기 집합을 앞 역할로 옮긴 경계 사건 — 한 사건(리셋 대상의 한 기동)에서는 한 번만 옮긴다.
ROLES_CARRIED_BY = "roles_carried_by"
# 호출자가 지금 모델 문맥에서 전문을 받은 번호와 회상 훅이 넣은 번호 — 저마다 적은 때의 문맥 토큰을 함께
# 쥐어, 새 epoch 뒤에는 빈 목록으로 읽힌다. 읽는 쪽은 회상 훅뿐이다: 열람 장부는 이 칸을 읽지 않아 본문 접기와 무관하다.
SHOWN_NOS = "shown_nos"
SHOWN_EPOCH = "shown_epoch"
RECALLED_NOS = "recalled_nos"
RECALLED_EPOCH = "recalled_epoch"
CONTEXT_NOS_MAX = 256
_CONTEXT_NOS_KEYS = (SHOWN_NOS, SHOWN_EPOCH, RECALLED_NOS, RECALLED_EPOCH)
# 새 epoch 의 출처 가운데 /clear — 그 세션과 딸린 서브에이전트에 적힌 역할과 written_nos 를 비운다. 호스트가 새
# session id 를 주는지에 기대지 않는다: SessionStart 훅이 알리는 출처가 정본이다. 훅의 두 어휘가 이 값을 읽는다.
EPOCH_SOURCE_CLEAR = "clear"

BIND_BOUND = "bound"
BIND_IDEMPOTENT = "idempotent"
BIND_CONFLICT = "conflict"
BIND_HANDOFF = "handoff"
BIND_UNIDENTIFIED = "unidentified"


def _context_token(state: Dict[str, Any], caller: str) -> List[Any]:
    """호출자가 지금 있는 모델 문맥 — (파일 세대, 메인 세션의 epoch 번호). 서브에이전트는 그 메인 세션의 번호다."""
    session = state["sessions"].get(main_session_of(caller)) or {}
    return [str(state["generation"]), int(session.get("epoch", 0))]


def _forget_on_clear(state: Dict[str, Any], session: str) -> None:
    """/clear — 그 세션과 딸린 서브에이전트의 역할과 written_nos 를 함께 비운다."""
    for caller, record in state["sessions"].items():
        if main_session_of(caller) != session:
            continue
        logger.info(
            "/clear forgets the writing set %s and %d written node(s) of %s",
            record.get(ROLE_IDS) or "(unset)", len(record.get(WRITTEN_NOS) or ()), caller,
        )
        for key in (ROLE_IDS, ROLES_RULE, ROLES_EPOCH, ROLES_CARRIED_BY, WRITTEN_NOS):
            record.pop(key, None)


def _forget_context_nos(state: Dict[str, Any], session: str) -> None:
    """새 모델 문맥 — 그 세션과 딸린 서브에이전트의 문맥 번호 목록을 비운다."""
    for caller, record in state["sessions"].items():
        if main_session_of(caller) == session:
            for key in _CONTEXT_NOS_KEYS:
                record.pop(key, None)


class SessionStateUnreadable(RuntimeError):
    """운용 파일이 있는데 읽을 수 없다 — 초기화하지 않고 드러낸다."""


@dataclass(frozen=True)
class SessionKey:
    """호스트 세션 하나의 키 — 이름공간과 호스트 session_id 의 조합."""

    namespace: str
    session_id: str

    @classmethod
    def unknown(cls) -> "SessionKey":
        return cls("", "")

    def is_known(self) -> bool:
        """둘 다 있어야 키다 — 빈 ID 를 공용 세션에 모으지 않는다."""
        return bool(self.namespace) and bool(self.session_id)

    def text(self) -> str:
        """장부·wire 에 실리는 한 줄 — 이름공간이 없으면 ID 그대로(옛 호출자 호환)."""
        if not self.namespace:
            return self.session_id
        return f"{self.namespace}:{self.session_id}"


@dataclass(frozen=True)
class BindOutcome:
    """결속 한 번의 답 — 종류와 그때의 epoch."""

    kind: str
    context_id: str
    session: str
    binding_seq: int = 0
    bound_session: str = ""
    pending_epoch: int = 0


@dataclass(frozen=True)
class EpochOutcome:
    """epoch 알림 한 번의 답 — 세션의 번호와 결속된 문맥 수."""

    seq: int
    duplicate: bool
    bound_contexts: int


# 문맥 하나의 epoch 토큰 — (파일 세대, 결속 세대, 세션별 번호).
EpochToken = Tuple[str, int, int]


@dataclass(frozen=True)
class EpochReading:
    """문맥 하나가 표면 진입에서 읽는 것 — 미소비 epoch 또는 보류 사유."""

    token: Optional[EpochToken] = None
    source: str = ""
    suspended: str = ""
    bound: bool = False


class SessionStateFile:
    """저장소 옆 운용 파일 하나 — 결속·epoch·소비를 잠금 아래 원자로 바꾼다."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._clock = clock

    @classmethod
    def beside(cls, database_path: str) -> Optional["SessionStateFile"]:
        """저장소 파일 옆 — 메모리 저장소면 자리가 없다(시험·in-process 의 정상 형태)."""
        if not database_path or database_path.startswith(":"):
            return None
        return cls(Path(database_path).resolve().parent / SESSION_STATE_NAME)

    # ------------------------------------------------------------ 결속

    def bind(
        self,
        key: SessionKey,
        context_id: str,
        previous: Optional[SessionKey] = None,
        timeout_seconds: Optional[float] = None,
    ) -> BindOutcome:
        """세션 ↔ 문맥 결속 — 멱등·충돌·인계 셋 중 하나로 답한다.

        결속 전에 그 세션에 온 epoch 는 결속 순간 «미소비»로 남아 문맥의 다음 표면
        진입이 소비한다 — ``pending_epoch`` 가 그 번호다.
        """
        if not key.is_known() or not context_id:
            return BindOutcome(BIND_UNIDENTIFIED, context_id, key.text())
        session = key.text()
        with self._locked(timeout_seconds) as state:
            contexts = state["contexts"]
            sessions = state["sessions"]
            now = self._clock()
            standing = contexts.get(context_id)
            if standing is not None and standing.get("session") == session:
                standing["seen_at"] = now
                self._merge_pending(state, context_id, session, now)
                self._write(state)
                return BindOutcome(
                    BIND_IDEMPOTENT, context_id, session,
                    int(standing.get("binding_seq", 0)), session,
                    self._unconsumed_of(state, context_id),
                )
            kind = BIND_BOUND
            if standing is not None:
                bound_to = str(standing.get("session", ""))
                if previous is None or previous.text() != bound_to:
                    logger.warning(
                        "session binding conflict — context %s is bound to session %s; "
                        "session %s is refused (no automatic overwrite)",
                        context_id, bound_to, session,
                    )
                    return BindOutcome(
                        BIND_CONFLICT, context_id, session,
                        int(standing.get("binding_seq", 0)), bound_to,
                    )
                kind = BIND_HANDOFF
            state["binding_seq"] = int(state.get("binding_seq", 0)) + 1
            record = sessions.setdefault(session, {"epoch": 0, "source": "", "events": []})
            record["updated_at"] = now
            # 새 결속(첫 결속이든 인계든)은 그 자체가 경계다: 소비 위치의 결속 세대를
            # 0 으로 두어 다음 표면 진입이 이 결속의 토큰을 미소비로 읽고 장부를
            # 비운다 — 결속 전이나 이전 세션의 «이미 줬다»는 이 세션의 근거가
            # 아니다.
            contexts[context_id] = {
                "session": session,
                "binding_seq": state["binding_seq"],
                "consumed_binding": 0,
                "consumed": 0,
                "bound_at": now,
                "seen_at": now,
            }
            self._merge_pending(state, context_id, session, now)
            self._evict(state, now)
            self._write(state)
            logger.info(
                "session %s bound to context %s (%s · binding %d)",
                session, context_id, kind, state["binding_seq"],
            )
            return BindOutcome(
                kind, context_id, session, state["binding_seq"], session,
                self._unconsumed_of(state, context_id),
            )

    def release(self, context_id: str, timeout_seconds: Optional[float] = None) -> bool:
        """연결 종료 — 그 문맥만 지운다. 같은 세션의 다른 문맥은 그대로다."""
        if not context_id:
            return False
        with self._locked(timeout_seconds) as state:
            pending = state.get(PENDING_WRITTEN_NOS) or {}
            dropped_pending = pending.pop(context_id, None)
            if dropped_pending is not None:
                logger.warning(
                    "context %s released before any session bound it — its unbound "
                    "writes %s are dropped", context_id, dropped_pending.get("nos"),
                )
            if state["contexts"].pop(context_id, None) is None:
                if dropped_pending is not None:
                    self._write(state)
                return False
            self._write(state)
            return True

    # ------------------------------------------------------------ 쓴 번호

    def note_written(
        self, context_id: str, item_no: int, timeout_seconds: Optional[float] = None,
    ) -> bool:
        """연결 문맥 하나의 쓰기가 성공했다 — 결속된 세션의 ``written_nos`` 에 넣는다.

        문맥이 아직 어느 세션에도 결속되지 않았으면 그 문맥의 ``pending_written_nos``
        에 같은 규칙으로 모은다 — 결속 순간 :meth:`bind` 가 세션의 목록 뒤에 붙인다.
        세션에 넣었으면 참, 결속 전이라 모았으면 거짓이다.
        """
        if not context_id:
            raise ValueError("a written node needs the context id of the connection that wrote it")
        with self._locked(timeout_seconds) as state:
            now = self._clock()
            standing = state["contexts"].get(context_id)
            if standing is not None:
                session = str(standing.get("session", ""))
                record = state["sessions"].setdefault(
                    session, {"epoch": 0, "source": "", "events": []}
                )
                record[WRITTEN_NOS] = list(
                    with_written(record.get(WRITTEN_NOS) or [], item_no)
                )
                record["updated_at"] = now
                standing["seen_at"] = now
                self._write(state)
                logger.debug(
                    "written node %d noted for session %s (context %s · %d remembered)",
                    item_no, session, context_id, len(record[WRITTEN_NOS]),
                )
                return True
            pending = state.setdefault(PENDING_WRITTEN_NOS, {})
            entry = pending.pop(context_id, None) or {"nos": []}
            entry["nos"] = list(with_written(entry.get("nos") or [], item_no))
            entry["seen_at"] = now
            pending[context_id] = entry
            self._evict(state, now)
            self._write(state)
            logger.debug(
                "written node %d held for unbound context %s (%d pending)",
                item_no, context_id, len(entry["nos"]),
            )
            return False

    def written_nos(self, key: SessionKey) -> Tuple[int, ...]:
        """세션의 ``written_nos`` — 쓴 차례대로. 파일·항목이 없으면 빈 목록이다.

        잠금 없이 읽는다(원자 교체라 온전한 파일만 보인다). 있는데 못 읽으면
        :class:`SessionStateUnreadable` — 부르는 쪽이 그 사유를 남기고 저장소 전체로 간다.
        """
        state = self._read()
        if state is None:
            return ()
        record = state["sessions"].get(key.text()) or {}
        return tuple(int(one) for one in record.get(WRITTEN_NOS) or ())

    def written_nos_of_context(self, context_id: str) -> Optional[Tuple[int, ...]]:
        """연결 문맥이 결속된 세션의 ``written_nos`` — 결속 전이면 ``None``."""
        state = self._read()
        if state is None:
            return None
        standing = state["contexts"].get(context_id)
        if standing is None:
            return None
        record = state["sessions"].get(str(standing.get("session", ""))) or {}
        return tuple(int(one) for one in record.get(WRITTEN_NOS) or ())

    def pending_written_nos(self, context_id: str) -> Tuple[int, ...]:
        """결속 전 문맥이 모은 쓴 번호 — 관측·시험용."""
        state = self._read()
        if state is None:
            return ()
        entry = (state.get(PENDING_WRITTEN_NOS) or {}).get(context_id) or {}
        return tuple(int(one) for one in entry.get("nos") or ())

    # ------------------------------------------------------------ 호출자 단위

    def note_written_for(
        self, caller: str, item_no: int, timeout_seconds: Optional[float] = None,
    ) -> None:
        """귀속된 호출자의 쓰기 — 그 호출자 key 의 항목에 넣는다.

        호출자 key 는 메인 세션 key 이거나 그 아래 서브에이전트 칸이다 — 세션 항목과
        같은 자리에 같은 규칙으로 선다(결속과 무관하다: 귀속이 이미 호출자를 정했다).
        """
        if not caller:
            raise ValueError("a caller-scoped write needs the caller key")
        with self._locked(timeout_seconds) as state:
            now = self._clock()
            record = state["sessions"].setdefault(
                caller, {"epoch": 0, "source": "", "events": []}
            )
            record[WRITTEN_NOS] = list(with_written(record.get(WRITTEN_NOS) or [], item_no))
            record["updated_at"] = now
            self._evict(state, now)
            self._write(state)
        logger.debug(
            "written node %d noted for caller %s (%d remembered)",
            item_no, caller, len(record[WRITTEN_NOS]),
        )

    def written_nos_for(self, caller: str) -> Tuple[int, ...]:
        """호출자 key 의 ``written_nos`` — 없으면 빈 목록, 못 읽으면 :class:`SessionStateUnreadable`."""
        state = self._read()
        if state is None:
            return ()
        record = state["sessions"].get(caller) or {}
        return tuple(int(one) for one in record.get(WRITTEN_NOS) or ())

    def note_shown_for(self, caller: str, nos: Sequence[int], timeout_seconds: Optional[float] = None) -> None:
        """호출자가 전문을 받은 번호를 지금 문맥의 목록에 넣는다."""
        self._note_context_nos(caller, nos, SHOWN_NOS, SHOWN_EPOCH, timeout_seconds)

    def shown_nos_for(self, caller: str) -> Tuple[int, ...]:
        """호출자가 지금 문맥에서 전문을 받은 번호 — 못 읽으면 :class:`SessionStateUnreadable`."""
        return self._context_nos(caller, SHOWN_NOS, SHOWN_EPOCH)

    def note_recalled_for(self, caller: str, nos: Sequence[int], timeout_seconds: Optional[float] = None) -> None:
        """회상 훅이 넣은 번호를 지금 문맥의 목록에 넣는다."""
        self._note_context_nos(caller, nos, RECALLED_NOS, RECALLED_EPOCH, timeout_seconds)

    def recalled_nos_for(self, caller: str) -> Tuple[int, ...]:
        """회상 훅이 지금 문맥에 넣은 번호 — 못 읽으면 :class:`SessionStateUnreadable`."""
        return self._context_nos(caller, RECALLED_NOS, RECALLED_EPOCH)

    def _context_nos(self, caller: str, nos_key: str, epoch_key: str) -> Tuple[int, ...]:
        state = self._read()
        if state is None:
            return ()
        record = state["sessions"].get(caller) or {}
        if record.get(epoch_key) != _context_token(state, caller):
            return ()
        return tuple(int(one) for one in record.get(nos_key) or ())

    def _note_context_nos(
        self, caller: str, nos: Sequence[int], nos_key: str, epoch_key: str, timeout_seconds: Optional[float],
    ) -> None:
        if not caller:
            raise ValueError("the node numbers of a model context need the caller key")
        if set(nos) <= set(self._context_nos(caller, nos_key, epoch_key)):
            return
        with self._locked(timeout_seconds) as state:
            now = self._clock()
            record = state["sessions"].setdefault(caller, {"epoch": 0, "source": "", "events": []})
            token = _context_token(state, caller)
            kept: Tuple[int, ...] = tuple(record.get(nos_key) or ()) if record.get(epoch_key) == token else ()
            for one in nos:
                kept = with_written(kept, one, CONTEXT_NOS_MAX)
            record[nos_key], record[epoch_key] = list(kept), token
            record["updated_at"] = now
            self._evict(state, now)
            self._write(state)
        logger.debug("%s of caller %s now holds %d node(s)", nos_key, caller, len(kept))

    def role_ids_for(self, caller: str) -> Tuple[str, ...]:
        """호출자 key 의 쓰기 집합 — 미정이면 빈 꼴, 못 읽으면 :class:`SessionStateUnreadable`."""
        state = self._read()
        if state is None:
            return ()
        record = state["sessions"].get(caller) or {}
        tags = tuple(str(one) for one in record.get(ROLE_IDS) or ())
        if tags and record.get(ROLES_RULE) != ROLES_RULE_VERSION:
            # 역할 필수 앞에 선언한 칸이거나 문맥 토큰이 없는 칸 — 그 문맥이 지금 역할의 지침을 받았는지 모른다.
            logger.info("writing set %s of caller %s carries no context token — read as undeclared", list(tags), caller)
            return ()
        if tags and record.get(ROLES_EPOCH) != _context_token(state, caller):
            # 선언한 뒤 새 모델 문맥이 열렸다(컴팩션) — 그 문맥은 역할을 다시 선언한다.
            logger.info(
                "writing set %s of caller %s was declared in context %s, the session is now in %s — read as undeclared",
                list(tags), caller, record.get(ROLES_EPOCH), _context_token(state, caller),
            )
            return ()
        return tags

    def recorded_role_ids_for(self, caller: str) -> Tuple[str, ...]:
        """호출자 key 에 적힌 쓰기 집합 — 표시 여부와 상관없이.

        판정은 :meth:`role_ids_for` 를 읽는다. 이것은 컴팩션 재공급이 «앞 역할은 …였다»를 알리는 자리만
        읽는다: 역할 필수 앞에 선언한 칸도 그 세션이 하던 역할이다.
        """
        state = self._read()
        if state is None:
            return ()
        record = state["sessions"].get(caller) or {}
        return tuple(str(one) for one in record.get(ROLE_IDS) or ())

    def set_role_ids_for(
        self, caller: str, tags: Tuple[str, ...], timeout_seconds: Optional[float] = None,
    ) -> None:
        """호출자 key 의 쓰기 집합을 세운다 — 빈 꼴은 미정으로 되돌린다."""
        if not caller:
            raise ValueError("a writing set needs the caller key")
        with self._locked(timeout_seconds) as state:
            now = self._clock()
            record = state["sessions"].setdefault(
                caller, {"epoch": 0, "source": "", "events": []}
            )
            if tags:
                record[ROLE_IDS] = list(tags)
                record[ROLES_RULE] = ROLES_RULE_VERSION
                record[ROLES_EPOCH] = _context_token(state, caller)
                record.pop(ROLES_CARRIED_BY, None)
            else:
                record.pop(ROLE_IDS, None)
                record.pop(ROLES_RULE, None)
                record.pop(ROLES_EPOCH, None)
                record.pop(ROLES_CARRIED_BY, None)
            record["updated_at"] = now
            self._evict(state, now)
            self._write(state)
        logger.info("writing set of caller %s is now %s", caller, list(tags) or "unset")

    def carry_roles(
        self, from_caller: str, to_caller: str, boundary_event_id: str, timeout_seconds: Optional[float] = None,
    ) -> Tuple[str, ...]:
        """*from_caller* 에 적힌 쓰기 집합을 *to_caller* 의 앞 역할로 옮겨 적는다 — 옮긴 집합을 답한다.

        새 session id 로 이어지는 모델 문맥(Hermes 의 압축)이 앞 역할을 잃지 않게 하는 자리다. 문맥 토큰 없이
        적으므로 새 칸은 미선언으로 읽히고(다시 선언해야 쓴다), refuse 의 변경 판정과 재공급 줄만 그것을 읽는다.
        *to_caller* 에 이미 선 칸은 덮지 않는다. 옮긴 칸은 옮긴 경계 사건을 적어 그 사건에서는 한 번만 옮긴다
        — 리셋된 host 는 앞 세션의 이름을 계속 쥐므로, 그 안의 /clear 나 다른 세션이 앞 역할을 다시
        받지 않게 한다. 다른 사건(뜨지 못한 대상 다음의 기동)에서는 다시 옮긴다.
        """
        if not from_caller or not to_caller or not boundary_event_id:
            raise ValueError("carrying a writing set needs both caller keys and the boundary event")
        with self._locked(timeout_seconds) as state:
            source = state["sessions"].get(from_caller) or {}
            tags = tuple(str(one) for one in source.get(ROLE_IDS) or ())
            if not tags:
                return ()
            if source.get(ROLES_CARRIED_BY) == boundary_event_id:
                logger.info(
                    "writing set %s of %s was already carried in %s — not carried to %s",
                    list(tags), from_caller, boundary_event_id, to_caller,
                )
                return ()
            now = self._clock()
            record = state["sessions"].setdefault(to_caller, {"epoch": 0, "source": "", "events": []})
            if record.get(ROLE_IDS):
                return ()
            source[ROLES_CARRIED_BY] = boundary_event_id
            record[ROLE_IDS] = list(tags)
            record.pop(ROLES_RULE, None)
            record.pop(ROLES_EPOCH, None)
            record["updated_at"] = now
            self._evict(state, now)
            self._write(state)
        logger.info("writing set %s of %s carried to %s as its previous role", list(tags), from_caller, to_caller)
        return tags

    def record_attribution(
        self, tool_use_id: str, caller: str, timeout_seconds: Optional[float] = None,
    ) -> None:
        """훅이 호출 하나의 호출자를 적는다 — 도구 입력은 싣지 않는다."""
        if not tool_use_id or not caller:
            raise ValueError("an attribution needs a tool use id and a caller key")
        with self._locked(timeout_seconds) as state:
            now = self._clock()
            records = dict(state.get(ATTRIBUTIONS) or {})
            records[tool_use_id] = {RECORD_CALLER: caller, RECORD_AT: now}
            state[ATTRIBUTIONS] = bounded_records(records, now)
            self._write(state)
        logger.debug("call attribution recorded — tool use %s is caller %s", tool_use_id, caller)

    def attributed_caller(self, tool_use_id: str) -> Optional[str]:
        """tool_use_id 의 호출자 key — 기록이 없거나 만료됐으면 ``None``.

        잠금 없이 읽는다(원자 교체라 온전한 파일만 보인다). 못 읽으면
        :class:`SessionStateUnreadable` — 부르는 쪽이 «기록 없음»과 갈라 드러낸다.
        """
        state = self._read()
        if state is None:
            return None
        records = state.get(ATTRIBUTIONS) or {}
        one = records.get(tool_use_id) if isinstance(records, dict) else None
        if not isinstance(one, dict) or not isinstance(one.get(RECORD_CALLER), str):
            return None
        kept = bounded_records({tool_use_id: one}, self._clock())
        return str(one[RECORD_CALLER]) if kept else None

    def forget_caller(
        self, caller: str, timeout_seconds: Optional[float] = None,
    ) -> bool:
        """서브에이전트가 끝났다 — 그 칸의 항목(쓰기 집합·written_nos)과 귀속 기록을 지운다.

        같은 쓰기로 그 호출자의 종료 세대를 적는다(:mod:`~lncontextservice.surface.
        caller_terminations`) — 다른 프로세스인 direct MCP 서버가 다음 표면 진입에서 그
        세대를 읽고 그 호출자의 열람 장부만 비운다. 지운 것이 있었으면 참이다(종료
        세대는 지운 것이 없어도 적힌다 — 장부는 서버 메모리에만 있을 수 있다).
        """
        with self._locked(timeout_seconds) as state:
            dropped = state["sessions"].pop(caller, None) is not None
            records = dict(state.get(ATTRIBUTIONS) or {})
            gone = [key for key, one in records.items()
                    if isinstance(one, dict) and one.get(RECORD_CALLER) == caller]
            for key in gone:
                records.pop(key, None)
            state[ATTRIBUTIONS] = records
            generation = record_termination(state, caller, self._clock())
            self._write(state)
        logger.info(
            "caller %s forgotten — session entry %s, %d attribution record(s) dropped, "
            "termination generation %d recorded",
            caller, "dropped" if dropped else "absent", len(gone), generation,
        )
        return dropped or bool(gone)

    def termination_of(self, caller: str) -> Optional[TerminationToken]:
        """그 호출자의 종료 세대 — 없으면 ``None``.

        잠금 없이 읽는다(원자 교체라 온전한 파일만 보인다). 파일이나 그 구획을 못
        읽으면 :class:`SessionStateUnreadable` — 서버가 그 호출자의 생략을 보류한다.
        """
        state = self._read()
        try:
            return termination_of(state, caller)
        except ValueError as broken:
            raise SessionStateUnreadable(
                f"caller termination could not be read — {self.path} ({broken})"
            ) from broken

    def session_epoch_token(self, session: str) -> Optional[Tuple[str, int]]:
        """세션 key 의 epoch — (파일 세대, 세션별 번호). 항목이 없으면 ``None``.

        호출자 단위 열람 장부가 표면 진입마다 읽는다 — 서브에이전트 칸은 그 메인
        세션의 번호를 함께 쓴다(세션 epoch 초기화가 딸린 에이전트 칸도 비운다).
        """
        state = self._read()
        if state is None:
            return None
        record = state["sessions"].get(session)
        if record is None:
            return None
        return (str(state["generation"]), int(record.get("epoch", 0)))

    # ------------------------------------------------------------ epoch

    def announce_epoch(
        self,
        key: SessionKey,
        source: str,
        event_id: str = "",
        timeout_seconds: Optional[float] = None,
    ) -> EpochOutcome:
        """세션에 새 모델 문맥이 열렸다 — 번호를 올린다. 사건 ID 가 같으면 접는다."""
        if not key.is_known():
            raise ValueError("an epoch needs a known session key (namespace and session id)")
        session = key.text()
        with self._locked(timeout_seconds) as state:
            record = state["sessions"].setdefault(
                session, {"epoch": 0, "source": "", "events": []}
            )
            events = list(record.get("events") or [])
            bound = sum(
                1 for one in state["contexts"].values() if one.get("session") == session
            )
            if event_id and event_id in events:
                return EpochOutcome(int(record.get("epoch", 0)), True, bound)
            record["epoch"] = int(record.get("epoch", 0)) + 1
            record["source"] = source
            record["updated_at"] = self._clock()
            _forget_context_nos(state, session)
            if source == EPOCH_SOURCE_CLEAR:
                _forget_on_clear(state, session)
            if event_id:
                events.append(event_id)
                record["events"] = events[-EVENT_WINDOW:]
            self._evict(state, self._clock())
            self._write(state)
            logger.info(
                "context epoch %d announced for session %s (source=%s · %d bound contexts)",
                record["epoch"], session, source, bound,
            )
            return EpochOutcome(int(record["epoch"]), False, bound)

    def reading_for(self, context_id: str) -> EpochReading:
        """문맥의 미소비 epoch — 잠금 없이 읽는다(원자 교체라 온전한 파일만 보인다).

        파일이 없으면 «결속 없음»이고, 있는데 못 읽으면 :class:`SessionStateUnreadable`.
        """
        state = self._read()
        if state is None:
            return EpochReading()
        standing = state["contexts"].get(context_id)
        if standing is None:
            return EpochReading()
        session = str(standing.get("session", ""))
        record = state["sessions"].get(session) or {}
        binding = int(standing.get("binding_seq", 0))
        epoch = int(record.get("epoch", 0))
        if (binding, epoch) == (
            int(standing.get("consumed_binding", 0)), int(standing.get("consumed", 0))
        ):
            return EpochReading(bound=True)
        return EpochReading(
            token=(str(state["generation"]), binding, epoch),
            source=str(record.get("source", "")),
            bound=True,
        )

    def consume(
        self, context_id: str, token: EpochToken,
        timeout_seconds: Optional[float] = None,
    ) -> bool:
        """문맥이 epoch 를 소비했다 — 다른 문맥의 소비 위치는 건드리지 않는다.

        토큰의 결속 세대가 지금의 결속과 다르면(인계 전의 늦은 소비) 거절한다.
        """
        generation, binding, seq = token
        with self._locked(timeout_seconds) as state:
            standing = state["contexts"].get(context_id)
            if standing is None or str(state["generation"]) != generation:
                return False
            if int(standing.get("binding_seq", 0)) != binding:
                return False
            if int(standing.get("consumed_binding", 0)) == binding and (
                int(standing.get("consumed", 0)) >= seq
            ):
                return True
            standing["consumed_binding"] = binding
            standing["consumed"] = seq
            standing["seen_at"] = self._clock()
            self._write(state)
            return True

    # ------------------------------------------------------------ 관측

    def bound_session_of(self, context_id: str) -> str:
        state = self._read()
        if state is None:
            return ""
        standing = state["contexts"].get(context_id)
        return "" if standing is None else str(standing.get("session", ""))

    def generation(self) -> str:
        state = self._read()
        return "" if state is None else str(state["generation"])

    # ------------------------------------------------------------ 내부

    @staticmethod
    def _merge_pending(
        state: Dict[str, Any], context_id: str, session: str, now: float
    ) -> None:
        """잠금 안에서 — 문맥이 결속 전에 모은 쓴 번호를 그 세션의 목록 뒤에 붙인다."""
        pending = state.get(PENDING_WRITTEN_NOS) or {}
        entry = pending.pop(context_id, None)
        if entry is None:
            return
        nos = [int(one) for one in entry.get("nos") or ()]
        record = state["sessions"].setdefault(session, {"epoch": 0, "source": "", "events": []})
        record[WRITTEN_NOS] = list(joined(record.get(WRITTEN_NOS) or [], nos))
        record["updated_at"] = now
        logger.info(
            "context %s bound to session %s — %d unbound write(s) joined its written list",
            context_id, session, len(nos),
        )

    def _unconsumed_of(self, state: Dict[str, Any], context_id: str) -> int:
        """결속의 답에 싣는 세션 epoch 번호 — 이 결속 아래 아직 소비하지 않았으면 그 번호, 아니면 0."""
        standing = state["contexts"].get(context_id) or {}
        record = state["sessions"].get(str(standing.get("session", ""))) or {}
        epoch = int(record.get("epoch", 0))
        consumed = (int(standing.get("consumed_binding", 0)), int(standing.get("consumed", 0)))
        return 0 if consumed == (int(standing.get("binding_seq", 0)), epoch) else epoch

    def _locked(self, timeout_seconds: Optional[float]) -> "_Locked":
        timeout = (
            LOCK_TIMEOUT_SECONDS if timeout_seconds is None
            else max(0.0, min(LOCK_TIMEOUT_SECONDS, timeout_seconds))
        )
        return _Locked(self, timeout)

    def _read(self) -> Optional[Dict[str, Any]]:
        try:
            if not self.path.exists():
                return None
            raw = read_text(self.path)
        except OSError as unreadable:
            raise SessionStateUnreadable(
                f"session state could not be read — {self.path} ({unreadable})"
            ) from unreadable
        try:
            parsed = json.loads(raw)
        except ValueError as broken:
            raise SessionStateUnreadable(
                f"session state is not JSON — {self.path} ({broken})"
            ) from broken
        if not (
            isinstance(parsed, dict)
            and isinstance(parsed.get("generation"), str)
            and isinstance(parsed.get("sessions"), dict)
            and isinstance(parsed.get("contexts"), dict)
        ):
            raise SessionStateUnreadable(
                f"session state has an unknown shape — {self.path}"
            )
        return parsed

    def _fresh(self) -> Dict[str, Any]:
        return {
            "format": FORMAT_VERSION,
            "generation": uuid.uuid4().hex,
            "binding_seq": 0,
            "sessions": {},
            "contexts": {},
        }

    def _write(self, state: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        replace_text(self.path, json.dumps(state, ensure_ascii=False, separators=(",", ":")),
                     durability=DURABILITY_NONE, mode=0o600)

    def _evict(self, state: Dict[str, Any], now: float) -> None:
        """단일 만료·축출 정책 — 오래 안 본 것부터, 상한을 넘는 만큼."""
        contexts = state["contexts"]
        stale = [
            key for key, one in contexts.items()
            if now - float(one.get("seen_at", 0.0)) > STALE_TTL_SECONDS
        ]
        for key in stale:
            contexts.pop(key, None)
        if len(contexts) > MAX_CONTEXTS:
            for key in sorted(contexts, key=lambda k: float(contexts[k].get("seen_at", 0.0)))[
                : len(contexts) - MAX_CONTEXTS
            ]:
                contexts.pop(key, None)
        pending = state.get(PENDING_WRITTEN_NOS) or {}
        for key in [
            key for key, one in pending.items()
            if now - float(one.get("seen_at", 0.0)) > STALE_TTL_SECONDS
        ]:
            pending.pop(key, None)
        if len(pending) > MAX_CONTEXTS:
            for key in sorted(pending, key=lambda k: float(pending[k].get("seen_at", 0.0)))[
                : len(pending) - MAX_CONTEXTS
            ]:
                pending.pop(key, None)
        sessions = state["sessions"]
        held = {str(one.get("session", "")) for one in contexts.values()}
        for key in [
            key for key, one in sessions.items()
            if key not in held and now - float(one.get("updated_at", 0.0)) > STALE_TTL_SECONDS
        ]:
            sessions.pop(key, None)
        if len(sessions) > MAX_SESSIONS:
            unheld = sorted(
                (key for key in sessions if key not in held),
                key=lambda k: float(sessions[k].get("updated_at", 0.0)),
            )
            for key in unheld[: len(sessions) - MAX_SESSIONS]:
                sessions.pop(key, None)


class _Locked:
    """잠금 아래 상태 한 벌 — 없으면 새 세대로 시작하고, 깨졌으면 올린다."""

    def __init__(self, owner: SessionStateFile, timeout: float) -> None:
        self._owner = owner
        self._timeout = timeout
        self._lock: Any = None

    def __enter__(self) -> Dict[str, Any]:
        self._lock = exclusive_file_lock(
            self._owner.path.with_suffix(".lock"), timeout=self._timeout
        )
        self._lock.__enter__()
        try:
            state = self._owner._read()
        except BaseException:
            self._lock.__exit__(None, None, None)
            raise
        if state is None:
            state = self._owner._fresh()
        return state

    def __exit__(self, *exc: Any) -> None:
        self._lock.__exit__(*exc)


__all__ = [
    "ATTRIBUTIONS",
    "BIND_BOUND",
    "BIND_CONFLICT",
    "BIND_HANDOFF",
    "BIND_IDEMPOTENT",
    "BIND_UNIDENTIFIED",
    "BindOutcome",
    "EPOCH_SOURCE_CLEAR",
    "EVENT_WINDOW",
    "EpochOutcome",
    "EpochReading",
    "EpochToken",
    "PENDING_WRITTEN_NOS",
    "SESSION_STATE_NAME",
    "SessionKey",
    "SessionStateFile",
    "SessionStateUnreadable",
    "ROLES_EPOCH",
    "ROLES_RULE",
    "ROLES_RULE_VERSION",
    "ROLE_IDS",
    "WRITTEN_NOS",
]
