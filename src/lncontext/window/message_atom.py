"""원자 경계 — **툴콜 그룹을 쪼개지 않고 자르기 위한 순수 산술 하나**.

최후의 두 방벽(하드컷 밸브와 메시지 개수 위생 상한)은 의미를 안 따진다. 그러나
자르는 **단위**는 따져야 한다: 메시지 하나씩 버리면 절단선이 그룹 한가운데
떨어져 «주인 없는 도구 결과»가 남고, 그 반쪽 상태는 대개의 호스트에서 오류다.
그래서 두 자리 모두 이 함수로 원자 경계를 얻어 **경계에서만** 자른다.

★**여기에는 스키마 지식도 도메인 지식도 없다.** 받는 것은 ``(역할, 툴콜을
나르나)`` 의 열뿐이고, 그것을 짓는 일은 포맷터를 쥔 소비처의 몫이다. 두 소비처가
각자 원자를 계산하면 그 둘은 반드시 갈리고, 갈린 쪽이 낸 결과는 「가끔 고아
결과가 남는다」로만 드러난다.

★**원자의 정의**: 툴콜을 나르는 assistant와 그 뒤에 **인접한** ``tool`` 결과들이
한 원자, 그 밖의 메시지는 각자 한 원자다. 어느 그룹에도 안 붙는 ``tool``
결과(앞선 판이 호출만 지운 잔해)는 자기 혼자 한 원자가 된다 — 그것을 앞의
메시지에 붙이면 멀쩡한 산문이 잔해와 함께 진다.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

ROLE_ASSISTANT = "assistant"
ROLE_TOOL = "tool"


def atom_spans(
    members: Sequence[Tuple[str, bool]]
) -> List[Tuple[int, int]]:
    """``(역할, 툴콜을 나르나)`` 열 → 원자마다 ``(시작, 끝 다음)``."""
    spans: List[Tuple[int, int]] = []
    index = 0
    total = len(members)
    while index < total:
        role, has_calls = members[index]
        cursor = index + 1
        if role == ROLE_ASSISTANT and has_calls:
            while cursor < total and members[cursor][0] == ROLE_TOOL:
                cursor += 1
        spans.append((index, cursor))
        index = cursor
    return spans
