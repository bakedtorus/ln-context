"""번호 수확과 이름 정규화 — **접두 목록을 안 적는다**.

과녁 여섯: **접두가 무엇이든 마지막 토큰으로 정규화한다**(클라이언트가 하나 늘
때마다 낡는 목록을 두지 않는다) · **홑 밑줄로는 안 쪼갠다**(도구 이름 자체가
그것을 쓴다) · **인자에서도 줍는다**(결과가 없어도 좌표가 선다) · **번호는
payload 어디에 있어도 줍는다** · **판 수는 번호와 같은 자리에 있을 때만 짝이다** ·
**없으면 없는 대로 둔다**.
"""

from __future__ import annotations

import json

import pytest

from lncontext.window.item_harvest import (
    bare_tool_name,
    harvest_argument_numbers,
    harvest_item_numbers,
    harvest_item_revisions,
)


@pytest.mark.parametrize(
    ("name", "bare"),
    [
        ("register_reserved_item", "register_reserved_item"),
        ("mcp__ln-context__register_edited_item", "register_edited_item"),
        ("ln-context.pinpoint", "pinpoint"),
        ("ln-context:recall", "recall"),
        ("  ln-context/export_backup  ", "export_backup"),
    ],
)
def test_접두가_무엇이든_마지막_토큰만_남는다(name: str, bare: str) -> None:
    assert bare_tool_name(name) == bare


def test_홑_밑줄로는_안_쪼갠다() -> None:
    """``supersede_with_existing`` 의 마지막 토큰이 ``existing`` 이 되면 안 된다."""
    assert bare_tool_name("mcp__x__supersede_with_existing") == (
        "supersede_with_existing"
    )


# ------------------------------------------------------------------ 인자에서


def test_인자에서도_번호를_줍는다() -> None:
    """결과가 없어도(혹은 앞선 층이 접었어도) 좌표가 선다."""
    assert harvest_argument_numbers({"node_nos": [421, 500]}) == [421, 500]
    assert harvest_argument_numbers({"node_no": 7}) == [7]
    assert harvest_argument_numbers({"leaf_no": "9"}) == [9]


def test_옛_번호_칸도_계속_줍는다() -> None:
    """창에 남아 있는 옛 전사가 이 칸으로 번호를 나른다.

    지우면 그 대화의 접근점이 좌표를 못 만들고, 그 손실은 «왜 이 구간이
    접혔지»로만 드러난다.
    """
    assert harvest_argument_numbers({"numbers": [421, 500]}) == [421, 500]
    assert harvest_argument_numbers({"item_no": 7}) == [7]
    assert harvest_argument_numbers({"target_no": "9"}) == [9]


def test_인자의_다른_칸은_번호가_아니다() -> None:
    assert harvest_argument_numbers({"summary_text": "결정", "row_max": 5}) == []
    assert harvest_argument_numbers({}) == []


def test_인자의_불리언은_번호가_아니다() -> None:
    assert harvest_argument_numbers({"node_no": True}) == []


# ------------------------------------------------------------------ 결과에서


def test_번호는_payload_어디에_있어도_줍는다() -> None:
    assert harvest_item_numbers(json.dumps({"item_no": 421})) == [421]
    assert harvest_item_numbers(
        json.dumps({"result": {"item_no": "500", "gist": "가"}})
    ) == [500]
    assert harvest_item_numbers(
        json.dumps([{"item_no": 3}, {"item_no": 1}])
    ) == [1, 3]


def test_JSON이_아니면_문면에서_줍는다() -> None:
    assert harvest_item_numbers('등록 완료 item_no=421 입니다') == [421]
    assert harvest_item_numbers('{"item_no": 7 ...잘린 JSON') == [7]


def test_번호가_없으면_없는_대로_둔다() -> None:
    """번호를 안 나르는 응답이 그 자리 — 지어내면 마커가 거짓을 말한다."""
    assert harvest_item_numbers(json.dumps({"rows": 2639})) == []
    assert harvest_item_numbers("") == []
    assert harvest_item_numbers("   ") == []


def test_불리언은_번호가_아니다() -> None:
    assert harvest_item_numbers(json.dumps({"item_no": True})) == []


# ------------------------------------------------------------------ 판 수


def test_판_수는_번호와_같은_자리에_있을_때만_짝이다() -> None:
    payload = json.dumps(
        {"items": [
            {"item_no": 421, "revision_count": 3},
            {"item_no": 500, "revision_count": 1},
        ]}
    )

    assert harvest_item_revisions(payload) == {421: 3, 500: 1}


def test_다른_층에_흩어진_판_수는_안_잇는다() -> None:
    """엉뚱한 항목의 판 수를 그 항목의 것으로 읽으면 멀쩡한 결과가 지워진다."""
    payload = json.dumps({"item_no": 421, "meta": {"revision_count": 9}})

    assert harvest_item_revisions(payload) == {}


def test_판_수가_없는_결과는_판_수_모름이다() -> None:
    """«0판»이 아니다 — 모르는 것을 지우지 않는 규율의 입구다."""
    assert harvest_item_revisions(json.dumps({"item_no": 421})) == {}
    assert harvest_item_revisions("JSON 아님") == {}
    assert harvest_item_revisions("") == {}
