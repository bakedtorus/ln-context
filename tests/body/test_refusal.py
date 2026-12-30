"""Refusal 값객체의 계약 — 코드 일곱과 **코드별로 닫힌 값 칸**.

과녁 넷:

1. **코드는 일곱뿐**이다 — 밖의 낱말은 조용히 실리지 않고 loud raise.
2. **값 키는 코드가 정한다** — 그 코드의 어휘 밖 키는 loud raise. 받는 쪽이 코드
   하나로 파서를 세우려면 칸 집합이 닫혀 있어야 한다.
3. **필수 키의 결손도 loud** — 없는 값을 기본값으로 덮으면 «답은 왔는데 고칠 수
   없는» 창이 열린다.
4. **응답 꼴은 평평하다** — ``code`` 한 칸 + 값들. 값을 한 겹 더 넣으면 그 겹이
   거절마다 곱해지는 정보 0의 자리가 된다.
"""

from __future__ import annotations

import pytest

from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REFUSAL_CODE_TOKENS,
    REFUSAL_REQUIRED_KEYS,
    REFUSAL_START_OVER,
    REFUSAL_VALUE_KEYS,
)


def test_the_code_vocabulary_is_the_seven_response_patterns() -> None:
    """코드는 «쓰는 쪽이 무엇을 하는가»의 갈림이라 일곱이다."""
    assert len(REFUSAL_CODE_TOKENS) == 7
    assert set(REFUSAL_VALUE_KEYS) == set(REFUSAL_CODE_TOKENS)
    assert set(REFUSAL_REQUIRED_KEYS) == set(REFUSAL_CODE_TOKENS)
    for code, required in REFUSAL_REQUIRED_KEYS.items():
        assert set(required) <= set(REFUSAL_VALUE_KEYS[code]), code


def test_a_case_outside_the_table_is_loud() -> None:
    """거절은 경우 이름으로만 생성되고 코드는 경우 표가 준다."""
    with pytest.raises(ValueError) as raised:
        Refusal(case="R1", values={})
    assert "outside the case table" in str(raised.value)
    assert Refusal(case="tree_changed", values={"reason_tag": "tree_changed"}).code == REFUSAL_START_OVER


def test_a_value_key_outside_the_codes_vocabulary_is_loud() -> None:
    """다른 코드의 칸을 빌려 쓰면 받는 쪽의 파서가 그 자리에서 갈린다."""
    with pytest.raises(ValueError) as raised:
        Refusal(
            case="node_absent",
            values={"argument_name": "node_no", "verdict_node_nos": [1]},
        )
    assert "outside its vocabulary" in str(raised.value)


def test_a_missing_required_key_is_loud() -> None:
    """필수 값이 빠진 거절은 «안 된다»만 말하는 거절이다."""
    with pytest.raises(ValueError) as raised:
        Refusal(case="arg_missing", values={"expected": "required"})
    assert "missing required value keys" in str(raised.value)


def test_start_over_needs_one_of_its_key_sets_in_full() -> None:
    """START_OVER는 두 갈래다 — 초안의 두 키 ⊥ 사유 태그 하나."""
    with pytest.raises(ValueError) as raised:
        Refusal(case="draft_not_open", values={"draft_no": 3})
    assert "none of its required key sets" in str(raised.value)

    Refusal(
        case="draft_not_open",
        values={"draft_no": 3, "draft_state": "expired"},
    )
    Refusal(case="tree_changed", values={"reason_tag": "tree_changed"})


def test_the_response_shape_is_flat() -> None:
    """코드 한 칸 + 값들 — 값을 한 겹 더 감싸지 않는다."""
    refusal = Refusal(
        case="draft_not_open",
        values={"draft_no": 3, "draft_state": "expired"},
    )

    # 경우 이름은 응답에 실리지 않는다.
    assert refusal.as_dict() == {
        "code": REFUSAL_START_OVER,
        "draft_no": 3,
        "draft_state": "expired",
    }


def test_an_absent_optional_key_answers_none() -> None:
    """안 실린 칸은 «해당 없음»이다 — 물으면 조용한 KeyError가 아니라 None."""
    refusal = Refusal(
        case="node_absent", values={"argument_name": "node_no", "node_state": "absent"}
    )

    assert refusal.value("argument_name") == "node_no"
    assert refusal.value("expected") is None


def test_the_values_are_copied_not_shared() -> None:
    """부르는 쪽의 dict를 나중에 고쳐도 거절은 안 바뀐다(값객체다)."""
    payload = {"argument_name": "node_no", "expected": "a current node"}
    refusal = Refusal(case="node_not_current", values=payload)

    payload["argument_name"] = "leaf_no"

    assert refusal.values["argument_name"] == "node_no"
