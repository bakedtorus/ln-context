"""설정 판정의 공개 계약 — 차이는 **갈린 자리까지** 걸어 들어간다.

과녁 하나: 「다르다」의 보고가 받는 쪽의 대조를 대신하는가. 갈린 자리에서 멈추면
그 위의 덩이가 통째로 두 번 찍히고, 실제로 다른 것이 한 칸일 때도 사람이 두
목록을 눈으로 맞춰 보게 된다. 훅 한 벌처럼 열 안에 표가 여럿 든 칸에서 그 대조가
가장 비싸므로, 이 시험은 그 꼴을 과녁으로 삼는다.
"""

from __future__ import annotations

from typing import Any, Dict, List

from lninstallbase.config_verdict import (
    STATE_DIFFERENT,
    STATE_SAME,
    compare_entry,
)


def _handler(module: str, timeout: int, status: str) -> Dict[str, Any]:
    """훅 핸들러 한 칸 — 실제 배선이 쓰는 그 꼴."""
    return {
        "type": "command",
        "command": f"python3 -m {module}",
        "timeout": timeout,
        "statusMessage": status,
    }


def _group(handlers: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"matcher": "*", "hooks": handlers}


def test_같은_한_벌은_동일이다() -> None:
    entry = _group([_handler("a", 10, "doing a")])

    assert compare_entry(entry, dict(entry)).state == STATE_SAME


def test_열_안_표의_한_칸이_다르면_그_자리까지_걸어_들어간다() -> None:
    """훅 하나의 문면만 갈렸을 때 열 전체가 아니라 그 칸이 보여야 한다."""
    expected = _group([_handler("a", 10, "doing a")])
    found = _group([_handler("a", 10, "그 일을 하는 중")])

    verdict = compare_entry(expected, found)

    assert verdict.state == STATE_DIFFERENT
    assert verdict.differences == (
        'hooks[0].statusMessage: expected "doing a", found "그 일을 하는 중"',
    )


def test_둘째_자리의_칸이_다르면_그_자리_번호가_실린다() -> None:
    """한 그룹에 핸들러가 둘 설 수 있다 — 어느 쪽인지가 답해져야 한다."""
    expected = _group([_handler("a", 10, "doing a"), _handler("b", 15, "doing b")])
    found = _group([_handler("a", 10, "doing a"), _handler("b", 99, "doing b")])

    verdict = compare_entry(expected, found)

    assert verdict.differences == (
        'hooks[1].timeout: expected "15", found "99"',
    )


def test_열의_길이가_다르면_없는_자리가_보인다() -> None:
    expected = _group([_handler("a", 10, "doing a"), _handler("b", 15, "doing b")])
    found = _group([_handler("a", 10, "doing a")])

    verdict = compare_entry(expected, found)

    assert len(verdict.differences) == 1
    line = verdict.differences[0]
    assert line.startswith("hooks[1]: expected ")
    assert line.endswith(", found none")


def test_중첩된_표는_이름을_이어_붙인다() -> None:
    """열 갈래가 늘어도 표 갈래의 기존 동작은 그대로다."""
    expected = {"env": {"A": "1", "B": "2"}}
    found = {"env": {"A": "1", "B": "3"}}

    verdict = compare_entry(expected, found)

    assert verdict.differences == ('env.B: expected "2", found "3"',)
