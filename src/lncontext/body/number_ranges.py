"""number_ranges — 번호 집합을 **범위로 접은 한 줄**로.

★**이 자리가 토큰으로 가장 비싸다**: 숫자와 쉼표의 목록은 글자 하나에 토큰이
거의 하나씩 붙어(실측 — 34개 번호가 101자에 69토큰), 본문이 접힌 반복 대면에서
이 목록 하나가 절반 가까이를 차지한다. 한국어 산문이 글자 둘에 토큰 하나쯤인
것과 반대다 — 그래서 **크기는 토큰으로 잰다**.

★**정렬해도 잃는 것이 없다**: 접힌 번호는 «이번 수명에 이미 준 것들»의 집합이고
집합에는 순서가 없다. 유사 순위는 표기된 히트가 지는 정보이지 이 목록이 지는
정보가 아니다.

★**매뉴얼 없이 읽힌다**: 하이픈이 이은 두 수는 그 사이 전부를 뜻하고 그것이
이 표기의 전부다. 그래도 도구 설명이 한 줄로 말해 둔다 — 처음 보는 자리에서
짐작하게 하지 않는다.
"""

from __future__ import annotations

from typing import Iterable, List, Tuple


def folded(numbers: Iterable[int]) -> str:
    """번호들 → «7,9,16-23,25-26,29-33» — 빈 집합이면 빈 문자열.

    두 개 이상 이어지는 구간만 하이픈으로 잇는다. 둘짜리 구간(25,26)도 접는
    이유는 «25-26»이 «25,26»과 같은 길이인데 규칙이 하나로 줄기 때문이다 —
    경계 조건이 하나 적으면 읽는 쪽도 짓는 쪽도 덜 틀린다.
    """
    ordered = sorted(set(numbers))
    if not ordered:
        return ""
    return ",".join(
        str(low) if low == high else f"{low}-{high}"
        for low, high in _runs(ordered)
    )


def unfolded(text: str) -> Tuple[int, ...]:
    """«7,9,16-23» → (7, 9, 16, …, 23) — 짓는 쪽과 읽는 쪽을 한 자리에 둔다.

    이 표면이 스스로 읽을 일은 없지만(내보내기만 한다) 시험이 왕복을 걸 수
    있어야 접는 규칙과 푸는 규칙이 갈리지 않는다.
    """
    if not text:
        return ()
    found: List[int] = []
    for piece in text.split(","):
        if "-" in piece:
            low, high = piece.split("-", 1)
            found.extend(range(int(low), int(high) + 1))
        else:
            found.append(int(piece))
    return tuple(found)


def _runs(ordered: List[int]) -> List[Tuple[int, int]]:
    """정렬된 번호들 → 연속 구간의 (처음, 끝) 목록."""
    runs: List[Tuple[int, int]] = []
    low = high = ordered[0]
    for number in ordered[1:]:
        if number == high + 1:
            high = number
            continue
        runs.append((low, high))
        low = high = number
    runs.append((low, high))
    return runs
