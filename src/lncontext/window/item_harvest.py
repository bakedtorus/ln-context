"""항목 번호를 줍는 자리 — 도구 이름 정규화와 인자·결과에서의 수확.

번호는 셋에서 줍는다: **호출 인자**·**결과 문면**·**옛 마커의 기계 칸**(마지막은
:mod:`~lncontext.window.fold_marker` 의 몫). 인자에서 줍는 이유는 번호가 호출
쪽에 **이미 있어** 결과가 없어도(혹은 앞선 층이 결과를 접었어도) 좌표가 서기
때문이다.

★**접두는 무엇이든 올 수 있다.** 같은 도구가 클라이언트마다 다른 이름으로 온다
(``mcp__ln-context__modify_and_commit_draft``·``ln-context.get_nodes``·…). 접두 목록을
적어 두면 새 클라이언트가 하나 늘 때마다 이 파일이 낡고, 낡은 순간 접근점은
**조용히 안 잡힌다**. 그래서 접두를 열거하지 않고 **구분자로 쪼갠 마지막 토큰**만
본다. 그 토큰이 어느 부류인지는 여기가 아니라 포트가 답한다
(:mod:`~lncontext.window.item_coordinate_port`) — 이름 목록을 두 자리에 두면
반드시 갈린다.

★**홑 밑줄로는 안 쪼갠다**: ``supersede_node_by_newer_leaf`` 의 마지막 토큰이
``leaf`` 가 되어 버린다. 구분자는 겹밑줄·점·빗금·쌍점·붙임표뿐이다.

★**문면 파싱은 복구 수단이 아니다.** JSON이 아닌 결과에서 한 줄 정규식으로
줍는 길이 남아 있는 것은 호스트가 payload를 문자열로 접어 넘기는 경우 때문이지,
번호를 «어떻게든» 찾아내기 위해서가 아니다. 없으면 **없는 대로** 둔다 — 없는
번호를 지어내면 마커가 거짓을 말하고, 그 거짓은 다음 행위자가 그 번호를 찾으러
갈 때에야 드러난다.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

# 접두를 떼는 구분자들. 홑 밑줄(``_``)은 **없다** — 도구 이름 자체가 그것을 쓴다.
NAME_SEPARATORS: Tuple[str, ...] = ("__", "::", ":", ".", "/", "-", " ")

# 응답이 항목 번호를 싣는 칸. 지금 것은 ``node_no`` 이고, ``item_no`` 는 **옛
# 전사의 것**이다 — 창에는 옛 응답이 그대로 남아 있어서, 옛 이름을 지우면 그
# 자리의 좌표가 조용히 사라진다(응답 자체는 호환 대상이 아니지만 **읽기는** 그
# 렇다).
ITEM_NUMBER_FIELD = "node_no"
LEGACY_ITEM_NUMBER_FIELD = "item_no"
ITEM_NUMBER_FIELDS: Tuple[str, ...] = (
    ITEM_NUMBER_FIELD,
    LEGACY_ITEM_NUMBER_FIELD,
)
REVISION_COUNT_FIELD = "revision_count"

# 호출 인자에서 번호가 실리는 칸들. ``node_nos`` 는 번호 조회의 묶음 인자,
# ``node_no`` 는 정정·이동·삭제·대체가 겨누는 자리, ``leaf_no`` 는 대체의 후계다.
# ★**옛 칸도 함께 선다**: 창에 남아 있는 옛 전사가 ``numbers``·``item_no``·
# ``target_no`` 로 번호를 나르고, 그 칸을 지우면 옛 접근점의 좌표가 조용히
# 사라진다.
ARGUMENT_NUMBER_KEYS: Tuple[str, ...] = (
    "node_nos",
    "node_no",
    "leaf_no",
    "numbers",
    "item_no",
    "target_no",
)

# JSON이 아닌 결과 문면에서 번호를 줍는 마지막 수단. ``"item_no": 421`` 도
# ``item_no=421`` 도 같은 한 줄이 받는다.
_ITEM_NUMBER_PATTERN = re.compile(
    r"[\"']?(?:"
    + "|".join(ITEM_NUMBER_FIELDS)
    + r")[\"']?\s*[:=]\s*[\"']?(\d+)"
)


def bare_tool_name(name: str) -> str:
    """클라이언트 접두를 뗀 도구 이름."""
    token = name.strip()
    for separator in NAME_SEPARATORS:
        if separator in token:
            token = token.rsplit(separator, 1)[-1]
    return token


# ---------------------------------------------------------------- 인자에서


def harvest_argument_numbers(arguments: Mapping[str, Any]) -> List[int]:
    """호출 인자에서 항목 번호를 줍는다 — 없으면 빈 목록."""
    found: List[int] = []
    for key in ARGUMENT_NUMBER_KEYS:
        if key not in arguments:
            continue
        found.extend(_numbers_in(arguments[key]))
    return _unique(found)


def _numbers_in(value: Any) -> List[int]:
    """스칼라든 목록이든 같은 한 자리가 읽는다(호스트가 둘 다 낸다)."""
    if isinstance(value, list):
        found: List[int] = []
        for item in value:
            number = _as_number(item)
            if number is not None:
                found.append(number)
        return found
    number = _as_number(value)
    return [number] if number is not None else []


# ---------------------------------------------------------------- 결과에서


def harvest_item_numbers(result_text: str) -> List[int]:
    """결과 문면에서 항목 번호를 줍는다 — payload 어디에 실려 있든.

    **없으면 없는 대로** 둔다(모듈 도크의 그 항).
    """
    text = result_text.strip()
    if not text:
        return []
    found = _from_json(text)
    if found:
        return found
    return _unique([int(match) for match in _ITEM_NUMBER_PATTERN.findall(text)])


def harvest_item_revisions(result_text: str) -> Dict[int, int]:
    """결과 문면에서 **번호와 나란히 실린 판 수**를 줍는다 — 짝만 줍는다.

    번호 조회 결과가 항목마다 ``item_no`` 와 ``revision_count`` 를 같은 dict에
    싣는다. 둘이 **같은 자리에** 있을 때만 짝으로 보는 이유: 다른 층에 흩어진
    두 값을 이어 붙이면 엉뚱한 항목의 판 수를 그 항목의 것으로 읽고, 그 오독은
    «멀쩡한 결과가 옛 판으로 지워짐»으로만 드러난다. 판 수가 없는 결과는 **판 수
    모름**이지 «0판»이 아니다.
    """
    text = result_text.strip()
    if not text:
        return {}
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError, TypeError):
        return {}
    paired: Dict[int, int] = {}
    _walk_pairs(payload, paired)
    return paired


def _walk_pairs(node: Any, paired: Dict[int, int]) -> None:
    if isinstance(node, dict):
        number = _first_number(node, ITEM_NUMBER_FIELDS)
        revision = _as_number(node.get(REVISION_COUNT_FIELD))
        if number is not None and revision is not None:
            paired[number] = revision
        for value in node.values():
            _walk_pairs(value, paired)
    elif isinstance(node, list):
        for item in node:
            _walk_pairs(item, paired)


def _from_json(text: str) -> List[int]:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, ValueError, TypeError):
        return []
    found: List[int] = []
    _walk(payload, found)
    return _unique(found)


def _walk(node: Any, found: List[int]) -> None:
    """payload 어디에 실려 있든 ``item_no`` 를 찾는다(응답 모양이 층으로 온다)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ITEM_NUMBER_FIELDS:
                number = _as_number(value)
                if number is not None:
                    found.append(number)
            else:
                _walk(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk(item, found)


def _first_number(
    node: Mapping[str, Any], keys: Sequence[str]
) -> "int | None":
    """이름 여럿 중 **먼저 실린 것**을 읽는다 — 새 이름이 앞이다.

    한 dict에 새 이름과 옛 이름이 같이 실릴 일은 없지만, 순서를 정해 두지
    않으면 «어느 쪽이 이겼나»가 dict 순서에 매인다.
    """
    for key in keys:
        number = _as_number(node.get(key))
        if number is not None:
            return number
    return None


def _as_number(value: Any) -> "int | None":
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _unique(numbers: Sequence[int]) -> List[int]:
    """중복을 걷고 오름차순으로 — 마커 문면이 호출 순서에 안 흔들리게."""
    return sorted(set(numbers))
