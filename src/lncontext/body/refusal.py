"""Refusal — 실행 시점 거절 하나의 값객체 (반성).

**API 응답은 일기장이 아니다.** 옛 거절은 «무엇이·왜·다음 문» 세 문장과 재료를
함께 실었는데, 그 셋은 부를 때마다 같은 말이라 도구 설명의 자리였고 — 실제로 같은
답이 한 응답에 두 벌·세 벌 실리고 있었다 — 실행 시점에 갈리는 것은 문장이 아니라
**«그래서 무엇을 하는가»** 하나였다.

그래서 이 값객체는 경우 이름 하나로 생성되고 응답에는 둘만 싣는다:

- ``case`` — 이 거절이 난 **경우**의 이름. 카탈로그의 경우 표
  (:data:`~lncontext.interface_text.REFUSAL_CASE_CODES`)에 있는 이름만 받고, 밖의
  이름은 생성 자리에서 죽는다. 응답에는 실리지 않는다 — 응답 출구가 이 이름으로 그
  경우의 대처법 문단을 ``manual_text`` 로 더한다(:mod:`~lncontextservice.surface.response_wire`).
- ``code`` — 경우 표가 주는 값이다(부르는 쪽이 정하지 않는다).
  **쓰는 쪽의 응대 패턴** — **쓰는 쪽의 응대 패턴**. 일곱이고, 그 일곱이 서로 다른 행동이라
  갈린다(인자를 고친다 · 먼저 눕히고 온다 · 노드들을 먼저 처리한다 · 다른 문으로
  간다 · 그대로 다시 부른다 · 처음부터 다시 연다 · 이 요청으로는 못 고친다).
- ``values`` — 그 응대에 쓰는 **값**. 코드마다 허용 키 집합이 닫혀 있어(카탈로그의
  :data:`~lncontext.interface_text.REFUSAL_VALUE_KEYS`) 받는 쪽이 코드 하나로
  파서를 세운다. 밖의 키도 필수 키의 결손도 조용히 넘어가지 않고 loud raise 한다
  (무효를 기본값으로 덮으면 «답은 왔는데 고칠 수 없는» 창이 열린다).

★**문장 칸이 없다.** 조건의 산문은 도구 설명이 한 번 나르고, 여기 실리는 것은
그 조건이 이 호출에서 어떤 값으로 나타났는가뿐이다. 예외는 한 칸이다: 도구 설명이
조건을 풀어 쓰지 않고 이름에 맡기는 문(supersede)은 **자기 조건**이
깨진 거절에 ``explanation_text`` 를 싣는다. 그 칸은 코드의 닫힌 키 목록이 아니라
낸 문을 열쇠로 한 추가 목록(:data:`~lncontext.interface_text.
REFUSAL_TOOL_EXTRA_VALUE_KEYS`)이 허용하므로, ``issuing_tool`` 을 밝힌 거절만 받는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

from lncontext.interface_text import (
    REFUSAL_CASE_CODES,
    REFUSAL_REQUIRED_KEY_CHOICES,
    REFUSAL_REQUIRED_KEYS,
    REFUSAL_TOOL_EXTRA_VALUE_KEYS,
    REFUSAL_VALUE_KEYS,
)


@dataclass(frozen=True)
class Refusal:
    """거절 하나 — 경우 이름, 경우 표가 주는 응대 패턴 코드, 그 응대가 쓰는 값들."""

    case: str
    values: Mapping[str, Any]
    # 이 거절을 낸 문 — 문 자신의 조건에서 선 거절만 밝힌다. 응답에는 실리지 않고
    # (문 이름은 응답이 이미 싣는다) 허용 키의 추가 목록을 고르는 데만 쓴다.
    issuing_tool: Optional[str] = None
    code: str = field(init=False)

    def __post_init__(self) -> None:
        code = REFUSAL_CASE_CODES.get(self.case)
        if code is None:
            raise ValueError(
                f"refusal case outside the case table: {self.case!r} — every "
                "refusal names a row of REFUSAL_CASE_CODES in the catalogue "
                "(src/lncontext/interface_text.py)"
            )
        object.__setattr__(self, "code", code)
        if (
            self.issuing_tool is not None
            and self.issuing_tool not in REFUSAL_TOOL_EXTRA_VALUE_KEYS
        ):
            raise ValueError(
                f"refusal names an issuing tool with no extra value keys: "
                f"{self.issuing_tool!r} — tools with extra keys "
                f"{tuple(REFUSAL_TOOL_EXTRA_VALUE_KEYS)}"
            )
        extra = (
            ()
            if self.issuing_tool is None
            else REFUSAL_TOOL_EXTRA_VALUE_KEYS[self.issuing_tool].get(
                self.code, ()
            )
        )
        allowed = (*REFUSAL_VALUE_KEYS[self.code], *extra)
        outside = tuple(
            name for name in self.values if name not in allowed
        )
        if outside:
            raise ValueError(
                f"refusal {self.code} carries value keys outside its "
                f"vocabulary: {outside} — allowed keys {allowed}"
            )
        missing = tuple(
            name
            for name in REFUSAL_REQUIRED_KEYS[self.code]
            if name not in self.values
        )
        if missing:
            raise ValueError(
                f"refusal {self.code} is missing required value keys: "
                f"{missing} — without them the caller cannot act on it"
            )
        choices = REFUSAL_REQUIRED_KEY_CHOICES.get(self.code, ())
        if choices and not any(
            all(name in self.values for name in choice) for choice in choices
        ):
            raise ValueError(
                f"refusal {self.code} carries none of its required key sets "
                f"in full: {choices} — got {tuple(self.values)}"
            )
        object.__setattr__(self, "values", dict(self.values))

    def value(self, name: str) -> Any:
        """실린 값 하나 — 안 실린 이름은 ``None``(«해당 없음»)."""
        return self.values.get(name)

    def as_dict(self) -> Dict[str, Any]:
        """응답에 실리는 꼴 — 코드 한 칸 + 값들이 **평평하게** 선다.

        값을 ``values`` 아래로 한 겹 더 넣지 않는 이유: 코드가 이미 칸 집합을
        정하므로 그 겹은 정보 0인 자리이고, 거절마다 그만큼이 곱해진다.
        """
        return {"code": self.code, **self.values}
