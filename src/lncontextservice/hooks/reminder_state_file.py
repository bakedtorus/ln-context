"""세션별 계수만 드는 상기 운용 파일.

본문·도구 인자·출력·요청·호출 식별을 받지 않는다. 파일은 세션 키마다 칸 하나
(:class:`~lncontextservice.hooks.documentation_reminder.SessionCounts` 와 갱신 시각)만 든다::

    {"version": 6, "sessions": {"claude:<id>": {"tool_calls": 0, "quiet_stops": 0,
      "looked_up": false, "recorded": false, "tooled_since_stop": false,
      "delegated_unrecorded": false, "launched_agents": [], "updated_at": 1.0}}}

하위 에이전트의 칸은 부모 세션 키 아래 ``claude:<id>/agent:<agent_id>`` 로 서고, 준비
정책이 켜져 있을 때만 생긴다(:mod:`~lncontextservice.hooks.reminder_attribution`). ``end`` 는
한 잠금 안에서 부모 칸에 맡긴 결과의 미기록 표식을 세우고 그 에이전트 칸을 지운다 —
정책이 꺼져 있어도 표식은 선다. 에이전트 식별 없는 ``end`` 는 거절한다(옛 판의 hermes
요청 종료와 섞이지 않게).

부모 칸의 ``launched_agents`` 는 부모 세션에 시작(``launch`` — SubagentStart)이 왔고 아직
종료가 오지 않은 하위 에이전트의 agent_id 다. ``launch`` 는 그 id 를 올릴 뿐
부모의 계수·표식은 건드리지 않고, 이미 있으면 무동작이다. 부르는 쪽이 ``launch_grounded``
로 물으면 ``end`` 는 그 목록에 있는 id 의 것일 때만 부모 표식을 세우고 그 id 를 지운다 —
목록에 없는 id 의 ``end`` 는 에이전트 칸만 지우고 ``ended_unregistered`` 로 답한다. 세션
시작(``start``)은 계수와 표식을 되돌리되 이 목록은 남긴다: 압축·재개로 문맥이 다시 열려도
띄운 배경 에이전트는 계속 돌고, 목록을 지우면 그 결과의 도착을 놓친다.

★**휘발성 상태다**: 재촉 기록은 복구 정본이 아니다. 파일이 없거나, 읽을 수 없거나,
크기 상한을 넘거나, 옛 형식(판 1·2·3·4·5)이거나 칸이 틀렸으면 빈 상태에서 다시 시작하고,
그 사실을 원문 없이 한 번 크게(error) 남긴다 — 버린 파일은 곧바로 빈 판으로 갈아
끼우므로 같은 파일을 두 번 말하지 않는다. 옛 형식을 보존 변환하지 않는다.

★**칸 수에 상한이 있다**: :data:`MAX_SESSIONS` 를 넘으면 하위 에이전트 칸을 먼저,
그 안에서 가장 오래 갱신되지 않은 칸부터 버린다. 버려서 잃는 것은 그 세션의 재촉 한
번(하위 에이전트 칸이면 그 에이전트의 준비 표식)뿐이다.

동시 훅 프로세스는 잠금 파일 하나와 임시 파일의 원자 교체로 직렬화한다.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from lnportableio.file_lock import exclusive_file_lock
from lncontextservice.hooks.documentation_reminder import (
    DECISION_ALLOWED,
    DECISION_ENDED,
    DECISION_ENDED_UNREGISTERED,
    DECISION_LAUNCHED,
    DECISION_RESET,
    DECISION_UNIDENTIFIED,
    EVENT_END,
    EVENT_LAUNCH,
    EVENT_POST,
    EVENT_PRE,
    EVENT_START,
    EVENTS,
    MAX_LAUNCHED_AGENTS,
    TOOL_KINDS,
    TOOL_LN_CONTEXT,
    TOOL_OTHER,
    TOOL_RECORD,
    SessionCounts,
    after_child_end,
    after_launch,
    after_stop,
    after_tool,
    preparation,
)
from lncontextservice.hooks.reminder_attribution import (
    DECISION_SUBAGENT,
    MAX_AGENT_ID_CHARS,
    agent_row_key,
    agent_rows_kept,
    is_agent_row_key,
)
from lncontextservice.hooks.reminder_policy import ReminderPolicy
from lnportableio.replacing_file import DURABILITY_FILE, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

# 판 6 — 부모 칸에 띄운 하위 에이전트 목록이 더해졌다. 칸의 꼴이 엄격해
# 판 5 의 칸은 이 판에서 틀린 칸이다 — 판을 올려 사유를 «옛 판»으로 크게 남기고 빈 판에서
# 다시 시작한다(휘발성 상태의 기존 규칙).
FORMAT_VERSION = 6
# 세션 칸의 개수 상한 — 넘치면 가장 오래 갱신되지 않은 칸부터 버린다.
MAX_SESSIONS = 256
# 읽기 전 크기 상한 — 칸 하나가 수백 바이트라 상한 칸 수에 넉넉하다.
MAX_FILE_BYTES = 1 << 20
# 세션 키 한 줄의 길이 상한.
MAX_KEY_CHARS = 1024
# 상기 상태 잠금의 고정 상한 — 짧은 훅이라 길게 기다리지 않는다.
LOCK_TIMEOUT_SECONDS = 0.25

Rows = Dict[str, Dict[str, Any]]


@dataclass(frozen=True)
class ReminderAnswer:
    """사건 한 번의 판정 — 파일을 버리고 다시 시작했으면 원문 없는 사유를 함께 싣는다."""

    decision: str
    note: str = ""


class ReminderStateFile:
    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def beside(cls, database: str) -> ReminderStateFile:
        if not database or database.startswith(":"):
            raise ValueError("reminder requires a file store")
        return cls(Path(database).resolve().parent / "reminder_state.json")

    def apply(
        self,
        session: str,
        event: str,
        *,
        tool: str = TOOL_OTHER,
        writing: bool = False,
        active: bool | None = None,
        interrupted: bool = False,
        policy: ReminderPolicy | None = None,
        now: float | None = None,
        timeout_seconds: float | None = None,
        agent: str | None = None,
        launch_grounded: bool = False,
    ) -> ReminderAnswer:
        """세션 키 *session* 의 칸에 사건 하나를 적용한다.

        ``pre`` 는 준비 정책만 본다: 정책이 꺼져 있으면 파일을 열지 않고, ln-context
        기능 접근이면 ``post`` 와 같이 계수를 되돌린다. 잠금·쓰기 실패는 올린다 —
        부르는 쪽이 정책이 켜진 쓰기를 판정 불능으로 막는다.

        *agent* 가 있으면 부모 칸이 아니라 그 하위 에이전트의 칸이다:
        ``pre``·``post``·``end``·``launch`` 만 받고, ``pre``·``post`` 는 준비 정책이 꺼져
        있으면 칸을 만들지 않고 ``subagent`` 로 답한다. ``end`` 는 정책과 무관하게 부모 칸
        *session* 에 맡긴 결과 표식을 세우고 에이전트 칸을 지운다. ``launch`` 는 정책과
        무관하게 부모 칸 *session* 의 띄운 목록에 *agent* 를 올린다 — 그 id 는
        :data:`~lncontextservice.hooks.reminder_attribution.MAX_AGENT_ID_CHARS` 를 넘을 수 없다.
        ``end``·``launch`` 는 *agent* 없이 거절한다. *launch_grounded* 이면 ``end`` 는 목록에
        있는 id 의 것일 때만 부모 표식을 세운다.
        """
        if not isinstance(session, str) or not session:
            return ReminderAnswer(DECISION_UNIDENTIFIED)
        if event not in EVENTS or tool not in TOOL_KINDS:
            raise ValueError(f"unknown reminder event {event!r} or tool kind {tool!r}")
        if agent is not None:
            if not isinstance(agent, str) or not agent:
                raise ValueError("a subagent reminder needs a non-empty agent id")
            if event not in {EVENT_PRE, EVENT_POST, EVENT_END, EVENT_LAUNCH}:
                raise ValueError(
                    f"a subagent row takes pre, post, end or launch, not {event!r}"
                )
            if event == EVENT_LAUNCH and len(agent) > MAX_AGENT_ID_CHARS:
                raise ValueError(
                    f"a launched agent id is at most {MAX_AGENT_ID_CHARS} chars, "
                    f"not {len(agent)}"
                )
        elif event in {EVENT_END, EVENT_LAUNCH}:
            raise ValueError(f"the {event} event needs an agent id")
        parent = session
        if agent is not None and event != EVENT_LAUNCH:
            session = agent_row_key(session, agent)
        if len(session) > MAX_KEY_CHARS:
            return ReminderAnswer(DECISION_UNIDENTIFIED)
        policy = policy or ReminderPolicy()
        if (
            agent is not None and event not in {EVENT_END, EVENT_LAUNCH}
            and not agent_rows_kept(policy)
        ):
            return ReminderAnswer(DECISION_SUBAGENT)
        consulting = tool in {TOOL_LN_CONTEXT, TOOL_RECORD}
        if event == EVENT_PRE and not consulting and (
            not writing or policy.preparation == "off"
        ):
            return ReminderAnswer(DECISION_ALLOWED)
        clock = time.time() if now is None else now
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with exclusive_file_lock(
            self.path.with_suffix(".lock"), timeout=self._lock_timeout(timeout_seconds)
        ):
            rows, note = self._read()
            counts = _counts_of(rows.get(session))
            changed = bool(note)
            if event == EVENT_END:
                # 맡긴 결과 도착(부모 칸)과 에이전트 칸 지움을 한 잠금·한 쓰기로. 에이전트
                # 칸은 도착 여부와 무관하게 지운다.
                assert agent is not None
                removed = rows.pop(session, None) is not None
                arrived, following = after_child_end(
                    _counts_of(rows.get(parent)), agent, grounded=launch_grounded
                )
                if arrived:
                    rows[parent] = dict(_row_of(following), updated_at=clock)
                if arrived or removed or changed:
                    self._write(_bounded(rows))
                return ReminderAnswer(
                    DECISION_ENDED if arrived else DECISION_ENDED_UNREGISTERED, note
                )
            if event == EVENT_LAUNCH:
                # 시작은 부모 칸의 띄운 목록에만 — 계수·표식은 그대로다.
                assert agent is not None
                following, dropped = after_launch(counts, agent)
                if dropped:
                    overflow = (
                        f"launched subagent list over {MAX_LAUNCHED_AGENTS} — dropped "
                        f"the oldest {len(dropped)}: {', '.join(dropped)}"
                    )
                    logger.error("%s (%s · %s)", overflow, session, self.path)
                    note = f"{note}; {overflow}" if note else overflow
                decision = DECISION_LAUNCHED
            elif event == EVENT_START:
                # 띄운 배경 에이전트의 목록은 남긴다 — 문맥이 다시 열려도 자식은 돈다(모듈 도크).
                decision, following = DECISION_RESET, SessionCounts(
                    launched_agents=counts.launched_agents
                )
            elif event == EVENT_PRE and not consulting:
                decision, following = preparation(counts, policy, writing), counts
            elif event in {EVENT_PRE, EVENT_POST}:
                # 기록 확정은 실행 뒤에만 안다 — 실행 전의 ln-context 접근은 조회다.
                kind = TOOL_LN_CONTEXT if event == EVENT_PRE else tool
                decision, following = after_tool(counts, kind)
            else:
                decision, following = after_stop(
                    counts, policy, active=active, interrupted=interrupted
                )
            if following != counts:
                rows[session] = dict(_row_of(following), updated_at=clock)
                changed = True
            if changed:
                self._write(_bounded(rows))
            return ReminderAnswer(decision, note)

    # ------------------------------------------------------------------ 파일

    @staticmethod
    def _lock_timeout(timeout_seconds: Optional[float]) -> float:
        # 로컬 잠금의 시한은 고정 상한과 부르는 쪽의 남은 시간 중 작은 쪽이다 —
        # 남은 시간을 버리면 잠금 경합이 전체 시한을 넘긴다.
        return (
            LOCK_TIMEOUT_SECONDS
            if timeout_seconds is None
            else max(0.0, min(LOCK_TIMEOUT_SECONDS, timeout_seconds))
        )

    def _read(self) -> Tuple[Rows, str]:
        """칸 전부와, 파일을 버렸으면 그 사유 — 버린 파일은 빈 상태로 읽힌다."""
        try:
            if not self.path.exists():
                return {}, ""
            size = self.path.stat().st_size
            if size > MAX_FILE_BYTES:
                return self._discarded(f"{size} bytes over the {MAX_FILE_BYTES} byte limit")
            document = json.loads(read_text(self.path))
        except (OSError, UnicodeDecodeError, ValueError) as unreadable:
            return self._discarded(f"unreadable ({type(unreadable).__name__})")
        reason = _shape_fault(document)
        if reason:
            return self._discarded(reason)
        return dict(document["sessions"]), ""

    def _discarded(self, reason: str) -> Tuple[Rows, str]:
        note = f"reminder state discarded — {reason}; starting from an empty state"
        logger.error("%s (%s)", note, self.path)
        return {}, note

    def _write(self, rows: Rows) -> None:
        raw = json.dumps(
            {"version": FORMAT_VERSION, "sessions": rows},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        replace_text(self.path, raw, durability=DURABILITY_FILE, mode=0o600)


def _counts_of(row: Optional[Dict[str, Any]]) -> SessionCounts:
    if row is None:
        return SessionCounts()
    return SessionCounts(
        tool_calls=row["tool_calls"],
        quiet_stops=row["quiet_stops"],
        looked_up=row["looked_up"],
        recorded=row["recorded"],
        tooled_since_stop=row["tooled_since_stop"],
        delegated_unrecorded=row["delegated_unrecorded"],
        launched_agents=tuple(row["launched_agents"]),
    )


def _row_of(counts: SessionCounts) -> Dict[str, Any]:
    """칸 하나의 JSON 꼴 — 띄운 목록은 열로 적는다."""
    row = asdict(counts)
    row["launched_agents"] = list(counts.launched_agents)
    return row


def _bounded(rows: Rows) -> Rows:
    """상한을 넘으면 하위 에이전트 칸부터, 그 안에서 오래된 칸부터 버린다."""
    if len(rows) <= MAX_SESSIONS:
        return rows
    kept = sorted(
        rows,
        key=lambda key: (not is_agent_row_key(key), rows[key]["updated_at"]),
        reverse=True,
    )
    return {key: rows[key] for key in kept[:MAX_SESSIONS]}


def _shape_fault(document: Any) -> str:
    """이 판의 꼴이 아니면 그 사유(원문 없이) — 맞으면 빈 문자열."""
    if not isinstance(document, dict):
        return "not a JSON object"
    version = document.get("version")
    if version != FORMAT_VERSION or set(document) != {"version", "sessions"}:
        return f"format version {version!r} is not {FORMAT_VERSION}"
    sessions = document["sessions"]
    if not isinstance(sessions, dict):
        return "sessions is not an object"
    for key, row in sessions.items():
        if not 0 < len(key) <= MAX_KEY_CHARS or not _row_valid(row):
            return "a session row is malformed"
    return ""


def _row_valid(row: Any) -> bool:
    if not isinstance(row, dict) or set(row) != {
        "tool_calls", "quiet_stops", "looked_up", "recorded",
        "tooled_since_stop", "delegated_unrecorded", "launched_agents", "updated_at",
    }:
        return False
    counts = (row["tool_calls"], row["quiet_stops"])
    launched = row["launched_agents"]
    return (
        isinstance(launched, list)
        and len(launched) <= MAX_LAUNCHED_AGENTS
        and all(
            isinstance(one, str) and 0 < len(one) <= MAX_AGENT_ID_CHARS for one in launched
        )
        and all(type(one) is int and one >= 0 for one in counts)
        and type(row["looked_up"]) is bool
        and type(row["recorded"]) is bool
        and type(row["tooled_since_stop"]) is bool
        and type(row["delegated_unrecorded"]) is bool
        and type(row["updated_at"]) in {int, float}
    )


__all__ = [
    "FORMAT_VERSION",
    "LOCK_TIMEOUT_SECONDS",
    "MAX_SESSIONS",
    "ReminderAnswer",
    "ReminderStateFile",
]
