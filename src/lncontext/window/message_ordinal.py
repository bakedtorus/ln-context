"""창 안의 **순서 번호** — 0.3에서 «먼저인가 나중인가»를 답하는 유일한 좌표.

v0.2는 «이 메시지가 저것보다 앞인가»를 intake 원장(vault)의 전역 출생 번호로
답했다. 0.3 본체에는 intake가 없다 — 그리고 필요도 없다: **창이 곧 전체
히스토리**이므로 창 안의 인덱스가 그대로 시간순이다.

★**인덱스를 메시지에 찍는다.** 필터는 메시지를 «칸 하나 걷어낸 사본»으로
교체하므로(reasoning 제거·tool_calls 제거) 파이썬 객체 동일성(``id``)이 중간에
바뀐다. 위치를 밖의 표에 id로 적어 두면 그 표는 첫 교체에서 조용히 낡는다.
사본은 dict 복사라 **찍힌 칸을 물려받으므로**, 순서를 메시지 안에 두는 것이
유일하게 안 낡는 자리다.

★**보호 표식도 매 판 다시 찍는다**: ``_protected`` 가 지난 압축의 잔재로 남아
있으면 그 메시지는 영영 보호구역이 되어 아무도 못 접는다. 찍기 전에 지운다.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

ORDINAL_KEY = "_ln_window_ordinal"
PROTECTED_KEY = "_protected"

# 순서를 모르는 메시지(찍히기 전이거나 다른 경로로 들어온 것)의 값. 음수라 어떤
# 실제 순서보다도 앞이고, 「앞인가」 물음에 «그렇다»로 답한다 — 모르는 것을
# 최신으로 취급하면 낡은 것이 최신 자리를 차지한다.
UNKNOWN_ORDINAL = -1


def stamp_ordinals(messages: Sequence[Dict[str, Any]]) -> int:
    """창 전체에 순서를 찍고 그 개수를 낸다. 보호 표식은 여기서 초기화된다.

    분할 직전 **한 번만** 부른다(:class:`~lncontext.window.
    filter_structure_splitter.StructureSplitter`). 필터마다 다시 찍으면 편집으로
    줄어든 열 위에서 번호가 다시 매겨져, 창 유래 표(파일 최신성·접근점 구간)가
    가리키는 좌표와 어긋난다.
    """
    stamped = 0
    for index, msg in enumerate(messages):
        if not isinstance(msg, dict):
            continue
        msg[ORDINAL_KEY] = index
        msg.pop(PROTECTED_KEY, None)
        stamped += 1
    return stamped


def ordinal_of(msg: Dict[str, Any]) -> int:
    """찍힌 순서 — 없거나 정수가 아니면 :data:`UNKNOWN_ORDINAL`."""
    value = msg.get(ORDINAL_KEY)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return UNKNOWN_ORDINAL


def mark_protected(messages: Sequence[Dict[str, Any]]) -> None:
    """보호구역 표식을 찍는다 — 마스크가 **실시간으로** 읽는 그 칸이다."""
    for msg in messages:
        if isinstance(msg, dict):
            msg[PROTECTED_KEY] = True


def is_protected(msg: Dict[str, Any]) -> bool:
    """보호구역인가 — 사본은 이 칸을 물려받으므로 교체 후에도 유효하다."""
    return bool(msg.get(PROTECTED_KEY, False))


def internal_keys() -> List[str]:
    """이 엔진이 메시지에 찍는 내부 칸들 — 시험이 이 목록으로 확인한다."""
    return [ORDINAL_KEY, PROTECTED_KEY]
