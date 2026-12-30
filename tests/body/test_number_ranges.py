"""number_ranges 공개 계약 — 접힌 번호의 꼴.

과녁 셋:

- **연속은 접히고 홑값은 남는다** — 표기가 매뉴얼 없이 읽혀야 한다.
- **정렬이 규범이다** — 집합에는 순서가 없으므로 들어온 순서를 보존하지 않는다.
- **왕복이 성립한다** — 접는 규칙과 푸는 규칙이 갈리지 않는다.
"""

from __future__ import annotations

from lncontext.body.number_ranges import folded, unfolded


def test_연속은_범위로_홑값은_그대로() -> None:
    assert folded([7, 9, 16, 17, 18, 19, 20]) == "7,9,16-20"


def test_둘짜리_구간도_접는다() -> None:
    """«25-26»은 «25,26»과 같은 길이지만 규칙이 하나로 줄어든다."""
    assert folded([25, 26]) == "25-26"


def test_들어온_순서를_보존하지_않는다() -> None:
    """이 목록은 집합이다 — 유사 순위는 표기된 히트가 지는 정보다."""
    assert folded([55, 41, 9, 42]) == "9,41-42,55"


def test_중복은_한_번만_선다() -> None:
    assert folded([3, 3, 4, 4, 5]) == "3-5"


def test_빈_집합은_빈_문자열이다() -> None:
    """빈 값은 키째 빠지므로(§ _dense) 여기서는 빈 문자열이면 족하다."""
    assert folded([]) == ""


def test_왕복이_성립한다() -> None:
    numbers = (7, 9, 16, 17, 18, 19, 20, 21, 22, 23, 25, 26, 41, 55)
    assert unfolded(folded(numbers)) == numbers


def test_빈_문자열은_빈_묶음으로_돌아온다() -> None:
    assert unfolded("") == ()


def test_실측_한_벌이_토큰을_줄인다() -> None:
    """2026-08-14 실측 그대로 — 34개 번호가 101자에서 33자로 접힌다."""
    observed = [
        48, 49, 53, 54, 43, 44, 33, 50, 42, 47, 45, 20, 46, 18, 32, 21,
        36, 55, 23, 52, 51, 26, 29, 17, 30, 31, 41, 19, 9, 25, 7, 16,
        22, 38,
    ]
    text = folded(observed)
    assert text == "7,9,16-23,25-26,29-33,36,38,41-55"
    assert len(text) < len(str(observed)) // 2
    assert set(unfolded(text)) == set(observed)
