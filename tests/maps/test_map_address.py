"""내용 주소의 공개 계약 — 신선도는 **계산된다**.

과녁 넷:

- **차례에 안 흔들린다** — 같은 재료면 부르는 차례가 어떻든 같은 주소다.
- **판이 오르면 주소가 달라진다** — 그 한 칸이 «낡음»의 유일한 판정이다.
- **구성원이 바뀌면 주소가 달라진다** — 묶음의 정체성은 구성원 집합이다.
- **빈 재료·번호 중복은 올린다** — 조용히 접으면 «주소는 같은데 내용이 다른» 항이
  캐시에 눕는다.
"""

from __future__ import annotations

import pytest

from lncontext.maps.map_address import content_address


def test_the_order_of_the_materials_does_not_change_the_address() -> None:
    first = content_address([(7, 1), (9, 3), (12, 2)])
    again = content_address([(12, 2), (7, 1), (9, 3)])

    assert first == again


def test_a_new_revision_changes_the_address() -> None:
    """판 서수 한 칸이 곧 «다시 낳아야 한다»의 신호다."""
    assert content_address([(7, 1), (9, 1)]) != content_address(
        [(7, 1), (9, 2)]
    )


def test_a_different_membership_changes_the_address() -> None:
    assert content_address([(7, 1), (9, 1)]) != content_address(
        [(7, 1), (9, 1), (11, 1)]
    )


def test_empty_materials_are_refused_loudly() -> None:
    with pytest.raises(ValueError) as raised:
        content_address([])

    assert "no materials" in str(raised.value)


def test_a_repeated_number_is_refused_loudly() -> None:
    with pytest.raises(ValueError) as raised:
        content_address([(7, 1), (7, 2)])

    assert "repeat a number" in str(raised.value)
