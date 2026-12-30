"""호출자 종료 세대 — 독립 훅 프로세스의 종료를 direct MCP 프로세스의 열람 장부로 잇는다.

direct 모드의 열람 장부(:class:`~lncontextservice.surface.caller_ledgers.CallerScopedBodies`)는
MCP 서버 프로세스 메모리에 있고, 서브에이전트의 종료(SubagentStop)는 다른 프로세스인
훅이 받는다. 훅은 세션 운용 파일에서 그 호출자의 쓰기 집합·written_nos·귀속 기록을
지울 수는 있어도 서버 메모리의 장부는 지울 수 없다. 그래서 접합이 둘이다.

1. **기록(훅 쪽)** — 훅이 그 호출자를 지우는 같은 잠금·같은 원자 교체 안에서 그
   호출자의 **종료 세대**를 적는다(:func:`record_termination`). 세대는 파일 하나에
   하나뿐인 단조 계수기에서 나온다 — 호출자마다 1부터 세면 상한 축출 뒤 다시 선
   항목이 옛 번호와 같아져 종료가 묻힌다.
2. **대조(서버 쪽)** — 서버는 호출자 장부의 epoch 원천이 표면 진입마다(요청 해석
   전에) 그 호출자의 종료 세대를 읽는다(:func:`termination_of`). 이미 본 세대보다
   새 세대이면 그 호출자의 장부만 비운다(:class:`TerminationWatch`). 같은 세대의
   반복은 아무것도 하지 않고(멱등), 이미 본 것보다 옛 세대나 축출로 사라진 항목은
   새 장부를 지우지 않는다(세대 대조).

이 모듈은 상태 사전의 꼴과 대조 규칙만 진다 — 파일·잠금·장부를 모른다. 파일은
:class:`~lncontextservice.surface.session_state.SessionStateFile` 이, 장부 비우기는
:class:`~lncontextservice.surface.caller_ledgers.CallerEpochs` 가 이 모듈을 불러 진다.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# 운용 파일의 구획 — 호출자 key → {종료 세대, 기록 시각}.
CALLER_TERMINATIONS = "caller_terminations"
# 운용 파일 하나의 단조 계수기 — 종료 세대는 여기서만 나온다.
TERMINATION_COUNTER = "termination_counter"
# 구획의 상한 — 넘으면 가장 옛 세대부터 버린다(버린 항목은 서버가 «변화 없음»으로 읽는다).
MAX_TERMINATIONS = 1024
# 한 항목의 칸.
TERMINATION_GENERATION = "generation"
TERMINATION_AT = "recorded_at"

# 서버가 읽는 종료 세대 — (파일 세대, 종료 세대). 파일이 새로 태어나면 앞 칸이 바뀐다.
TerminationToken = Tuple[str, int]


def record_termination(state: Dict[str, Any], caller: str, now: float) -> int:
    """잠금 안의 상태 사전에 그 호출자의 새 종료 세대를 적는다 — 적은 세대를 답한다.

    부르는 쪽(:meth:`~lncontextservice.surface.session_state.SessionStateFile.forget_caller`)이
    같은 잠금 아래 같은 쓰기로 내린다 — 세션 항목의 삭제와 종료 세대가 따로 보이는
    중간 상태는 없다.
    """
    if not caller:
        raise ValueError("a termination needs a caller key")
    generation = int(state.get(TERMINATION_COUNTER, 0)) + 1
    state[TERMINATION_COUNTER] = generation
    records = dict(state.get(CALLER_TERMINATIONS) or {})
    records[caller] = {TERMINATION_GENERATION: generation, TERMINATION_AT: now}
    if len(records) > MAX_TERMINATIONS:
        oldest = sorted(records, key=lambda key: _generation_of(records[key]))
        for key in oldest[: len(records) - MAX_TERMINATIONS]:
            records.pop(key, None)
        logger.info(
            "caller terminations at the cap %d — the oldest entries were dropped "
            "(a dropped caller reads as unchanged, never as terminated again)",
            MAX_TERMINATIONS,
        )
    state[CALLER_TERMINATIONS] = records
    return generation


def termination_of(state: Optional[Dict[str, Any]], caller: str) -> Optional[TerminationToken]:
    """읽은 상태 사전에서 그 호출자의 종료 세대 — 파일이 없거나 항목이 없으면 ``None``.

    항목이 있는데 꼴이 틀리면 :class:`ValueError` — 부르는 쪽이 «종료 없음»으로 접지
    않고 그 호출자의 생략을 보류한다(정리 오류를 초기화 성공으로 답하지 않는다).
    """
    if state is None:
        return None
    records = state.get(CALLER_TERMINATIONS)
    if records is None:
        return None
    if not isinstance(records, dict):
        raise ValueError(f"{CALLER_TERMINATIONS} is not an object")
    one = records.get(caller)
    if one is None:
        return None
    generation = _generation_of(one)
    if generation <= 0:
        raise ValueError(f"termination of caller {caller} has no generation: {one!r}")
    return (str(state.get("generation", "")), generation)


def _generation_of(record: Any) -> int:
    if not isinstance(record, dict):
        return 0
    value = record.get(TERMINATION_GENERATION)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


class TerminationWatch:
    """서버 쪽 대조 — 호출자 하나의 «이미 본 가장 새 종료 세대»를 쥔다.

    :meth:`latest` 는 읽은 세대를 받아 장부가 토큰에 실을 세대를 답한다. 새 세대면
    그것으로 바뀌어 장부가 비워지고, 같거나 옛 세대·사라진 항목이면 쥔 세대 그대로라
    장부가 그대로다. 파일이 새로 태어났으면(파일 세대가 다르면) 읽은 세대를 받는다 —
    그때는 세션 epoch 토큰도 바뀌어 장부가 어차피 비워진다.
    """

    def __init__(self, caller: str) -> None:
        self._caller = caller
        self._held: Optional[TerminationToken] = None

    def latest(self, reading: Optional[TerminationToken]) -> Optional[TerminationToken]:
        held = self._held
        if reading is None:
            return held
        if held is not None and reading[0] == held[0] and reading[1] <= held[1]:
            if reading[1] < held[1]:
                logger.warning(
                    "caller %s: termination generation %d is older than the %d already "
                    "seen — ignored, the caller's current ledger is kept",
                    self._caller, reading[1], held[1],
                )
            return held
        self._held = reading
        logger.info(
            "caller %s: termination generation %s observed (held %s) — the caller's "
            "shown ledger is cleared at this surface entry (an empty ledger only "
            "takes it as its baseline)",
            self._caller, reading, held,
        )
        return reading


__all__ = [
    "CALLER_TERMINATIONS",
    "MAX_TERMINATIONS",
    "TERMINATION_COUNTER",
    "TerminationToken",
    "TerminationWatch",
    "record_termination",
    "termination_of",
]
