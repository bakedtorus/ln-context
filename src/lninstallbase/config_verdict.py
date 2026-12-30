"""config_verdict — 설정 한 항목의 판정 넷: 부재 · 동일 · 낡음 · 상이.

★**갈라 두는 것이 설치기의 안전 장치 전부다**. 쓰는 갈래는 «부재»와 «낡음»
둘이고, «동일»은 무동작, «상이»는 **차이를 실어 보고하고 그대로 둔다**. 판정을
둘로 뭉개면(있다/없다) 사람이 손으로 조정해 둔 배선이 말없이 되돌려지고, 그 손이
어디로 갔는지 아무도 못 답한다.

★**«낡음»은 우리 것의 옛 꼴이다**: 실물과 기대값의 차이가 «기대값에만
있는 칸»(설치기가 이번 판에 새로 더한 키)이거나 «설치기가 소유한 칸»(부르는 쪽이
이름한 기계 유래 자리 — 훅 핸들러의 명령 줄 같은 것)뿐일 때다. 그때 설치기는
사람에게 «지우고 다시 돌려라»를 시키지 않고 그 칸만 채우거나 갈아 쓴다 — 사람이
적은 값이 하나라도 갈렸으면 «낡음»이 아니라 «상이»다.

★**판정은 순수 함수다**: 설정의 «내용»만 받아 값 하나를 돌려준다. 파일·프로세스를
만지는 일은 얇은 껍질의 몫이라, 이 결정 전체를 시험이 실 환경을 오염시키지 않고
볼 수 있다(:func:`~lncontext.store.store_discovery.discover_store` 와 같은 결).

★**차이는 갈린 자리까지 걸어 들어간다**: 중첩된 표는 이름을 이어 붙이고
(``env.PYTHONPATH``), 열은 자리를 이어 붙인다(``hooks[1].timeout``).
갈린 자리에서 멈추면 그 위의 덩이가 통째로 두 번 찍혀, 실제로 다른 것이 한 칸일
때도 받는 쪽이 눈으로 대조하게 된다 — 이 함수가 하는 일이 정확히 그 대조를
대신하는 것이다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Sequence, Tuple


# 판정 셋의 어휘 — 보고 문면이 이 토큰을 그대로 쓴다.
STATE_ABSENT = "absent"
STATE_SAME = "same"
STATE_DIFFERENT = "different"
STATE_STALE = "stale"

# 칸이 아예 없을 때의 표기 — «빈 값»과 «없음»을 눈으로 가른다.
ABSENT_VALUE = "none"

# 「어느 쪽에도 없음」을 뜻하는 자리표. ``None`` 을 쓰면 «값이 None인 칸»과
# 구분되지 않는다.
_MISSING: Any = object()


@dataclass(frozen=True)
class ConfigVerdict:
    """설정 한 항목의 판정 — 상태 하나 · 상이면 **칸마다** 다른 것."""

    state: str
    differences: Tuple[str, ...] = ()

    @classmethod
    def absent(cls) -> "ConfigVerdict":
        return cls(state=STATE_ABSENT)

    @classmethod
    def same(cls) -> "ConfigVerdict":
        return cls(state=STATE_SAME)

    @classmethod
    def different(cls, differences: Tuple[str, ...]) -> "ConfigVerdict":
        return cls(state=STATE_DIFFERENT, differences=differences)

    @classmethod
    def stale(cls, differences: Tuple[str, ...]) -> "ConfigVerdict":
        """우리 것의 옛 꼴 — 차이 목록은 «무엇을 채우는가»의 보고가 된다."""
        return cls(state=STATE_STALE, differences=differences)

    def writable(self) -> bool:
        """쓸 수 있는가 — 부재와 낡음뿐이다(사람의 값은 덮지 않는다)."""
        return self.state in (STATE_ABSENT, STATE_STALE)


def compare_entry(
    expected: Mapping[str, Any],
    found: Any,
    owned: Sequence[str] = (),
) -> ConfigVerdict:
    """기대 한 벌 ⊥ 실물 하나 → 판정. 다르면 **어느 칸이 어떻게** 다른지 싣는다.

    «다르다»만 말하면 사람이 두 파일을 눈으로 대조하게 되고, 그 대조는 자리표
    열이 걸린 표에서 자주 진다. 차이를 세어 주는 것이 이 함수가 하는 일이다.

    ``owned`` 는 설치기가 소유한 칸의 이름(차이 줄과 같은 표기 — ``env.X``,
    ``hooks[*].command`` 처럼 열 자리는 ``[*]`` 로 전부를 뜻한다). 차이가 그
    칸들과 «기대값에만 있는 칸»뿐이면 «낡음»이다.
    """
    if not isinstance(found, Mapping):
        return ConfigVerdict.different(
            (
                "the entry is not an object — found "
                f"{type(found).__name__}",
            )
        )
    if dict(found) == dict(expected):
        return ConfigVerdict.same()
    differences = _differences(expected, found)
    if all(_ours(line, owned) for line in differences):
        return ConfigVerdict.stale(differences)
    return ConfigVerdict.different(differences)


def upgraded(
    expected: Mapping[str, Any],
    found: Mapping[str, Any],
    owned: Sequence[str] = (),
) -> Dict[str, Any]:
    """«낡음»을 올린 실물 — 기대값에만 있는 칸을 채우고 소유 칸을 갈아 쓴다.

    그 밖의 칸은 실물의 값 그대로다(같으니 어느 쪽이든 같다). 열은 통째로
    기대값을 따른다 — 열 안의 자리를 골라 합치는 규칙은 세우지 않는다.
    """
    return _merged(expected, found, owned, prefix="")


def _merged(
    expected: Mapping[str, Any],
    found: Mapping[str, Any],
    owned: Sequence[str],
    prefix: str,
) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key in list(found) + [key for key in expected if key not in found]:
        name = f"{prefix}{key}"
        mine = expected.get(key, _MISSING)
        theirs = found.get(key, _MISSING)
        if theirs is _MISSING:
            result[key] = mine
        elif mine is _MISSING:
            result[key] = theirs
        elif isinstance(mine, Mapping) and isinstance(theirs, Mapping):
            result[key] = _merged(mine, theirs, owned, prefix=f"{name}.")
        elif isinstance(mine, list) and isinstance(theirs, list):
            # 열은 통째로 기대값 — «낡음»이면 열 안의 차이는 소유 칸뿐이다.
            result[key] = mine
        elif _owned(name, owned):
            result[key] = mine
        else:
            result[key] = theirs
    return result


def _ours(line: str, owned: Sequence[str]) -> bool:
    """차이 한 줄이 «우리가 채울 수 있는 것»인가 — 기대값에만 있거나 소유 칸."""
    name, _, rest = line.partition(": expected ")
    if not rest:
        return False
    if rest.endswith(f", found {ABSENT_VALUE}"):
        return True
    return _owned(name, owned)


def _owned(name: str, owned: Sequence[str]) -> bool:
    return any(_matches(name, pattern) for pattern in owned)


def _matches(name: str, pattern: str) -> bool:
    """``[*]`` 는 열의 어느 자리든 — 그 밖은 글자 그대로."""
    parts = pattern.split("[*]")
    if len(parts) == 1:
        return name == pattern
    position = 0
    for index, part in enumerate(parts):
        at = name.find(part, position)
        if at < 0 or (index == 0 and at != 0):
            return False
        position = at + len(part)
        if index < len(parts) - 1:
            if position >= len(name) or name[position] != "[":
                return False
            close = name.find("]", position)
            if close < 0:
                return False
            position = close + 1
    return position == len(name)


def _differences(
    expected: Mapping[str, Any], found: Mapping[str, Any]
) -> Tuple[str, ...]:
    """칸을 이름으로 맞춰 걷는다 — 중첩(``env``)은 이름을 이어 붙여 한 줄로."""
    lines: List[str] = []
    for key in sorted(set(expected) | set(found)):
        mine = expected.get(key, _MISSING)
        theirs = found.get(key, _MISSING)
        if isinstance(mine, Mapping) and isinstance(theirs, Mapping):
            lines.extend(
                f"{key}.{line}" for line in _differences(mine, theirs)
            )
            continue
        if isinstance(mine, list) and isinstance(theirs, list):
            lines.extend(
                f"{key}{line}" for line in _positions(mine, theirs)
            )
            continue
        if mine == theirs:
            continue
        lines.append(
            f"{key}: expected {_text(mine)}, found {_text(theirs)}"
        )
    return tuple(lines)


def _positions(
    expected: List[Any], found: List[Any]
) -> Tuple[str, ...]:
    """열은 **자리로** 맞춰 걷는다 — 자리마다 ``[n]`` 을 이름에 붙인다.

    열을 한 값으로 재면 훅 한 벌처럼 여럿이 든 칸은 «어느 자리의 무엇이»가
    아니라 열 전체가 두 번 찍혀 나온다. 실제로 갈린 것이 문면 한 칸이어도
    받는 쪽은 그 열을 눈으로 대조해야 하고, 그 대조는 자리가 늘수록 진다.
    """
    lines: List[str] = []
    for index in range(max(len(expected), len(found))):
        mine = expected[index] if index < len(expected) else _MISSING
        theirs = found[index] if index < len(found) else _MISSING
        if isinstance(mine, Mapping) and isinstance(theirs, Mapping):
            lines.extend(
                f"[{index}].{line}" for line in _differences(mine, theirs)
            )
            continue
        if isinstance(mine, list) and isinstance(theirs, list):
            lines.extend(
                f"[{index}]{line}" for line in _positions(mine, theirs)
            )
            continue
        if mine == theirs:
            continue
        lines.append(
            f"[{index}]: expected {_text(mine)}, found {_text(theirs)}"
        )
    return tuple(lines)


def _text(value: Any) -> str:
    if value is _MISSING:
        return ABSENT_VALUE
    if isinstance(value, str):
        return f'"{value}"'
    return f'"{json.dumps(value, ensure_ascii=False)}"'
