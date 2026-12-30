"""Notice — 응답이 나르는 고지 하나의 값객체.

거절(:class:`~lncontext.body.refusal.Refusal`)과 **같은 규율**이고 자리만 다르다:
저쪽은 «요청이 왜 안 섰나»이고 이쪽은 «답은 섰는데 이 호출에서 무엇이 덜 일어났나»
다. 둘 다 실행 시점에 갈리는 것은 산문이 아니라 종류 하나와 그 종류가 쓰는 값이다.

옛 고지는 문장이었다 — 「인용 N건 중 M건만 실었다. 전량은 get_nodes로」 같은 틀에
이번 호출의 수치를 끼운 것. 틀은 부를 때마다 같은 말이라 **도구 설명**의 자리이고,
응답에 남을 것은 원칙적으로 수치와 종류다. 세션 본문 생략 보류는 예외로,
행위자가 호출 실패로 오독하지 않도록 현재 동작을 설명하는 message_text도 싣는다.
구조화된 종류와 값은 유지하므로 문장을 파싱할 필요는 없다. 문장만 두면 받는 쪽이 수치를 되읽으려고
파싱을 하게 되고, 그 파싱은 문면이 한 글자 바뀌는 날 조용히 깨진다.

- ``kind`` — 고지의 종류(:data:`~lncontext.interface_text.NOTICE_KIND_TOKENS`).
- ``values`` — 그 종류가 나르는 값. 키 집합이 종류마다 닫혀 있어(카탈로그의
  :data:`~lncontext.interface_text.NOTICE_VALUE_KEYS`) 밖의 키도 필수 키의
  결손도 조용히 넘어가지 않고 loud raise 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping

from lncontext.interface_text import (
    NOTICE_KIND_TOKENS,
    NOTICE_REQUIRED_KEYS,
    NOTICE_VALUE_KEYS,
)


@dataclass(frozen=True)
class Notice:
    """고지 하나 — 종류와 그 종류가 나르는 값들."""

    kind: str
    values: Mapping[str, Any]

    def __post_init__(self) -> None:
        if self.kind not in NOTICE_KIND_TOKENS:
            raise ValueError(
                f"notice kind outside the vocabulary: {self.kind!r} — "
                f"allowed kinds {NOTICE_KIND_TOKENS}"
            )
        allowed = NOTICE_VALUE_KEYS[self.kind]
        outside = tuple(name for name in self.values if name not in allowed)
        if outside:
            raise ValueError(
                f"notice {self.kind} carries value keys outside its "
                f"vocabulary: {outside} — allowed keys {allowed}"
            )
        missing = tuple(
            name
            for name in NOTICE_REQUIRED_KEYS[self.kind]
            if name not in self.values
        )
        if missing:
            raise ValueError(
                f"notice {self.kind} is missing required value keys: "
                f"{missing} — without them the notice says nothing"
            )
        object.__setattr__(self, "values", dict(self.values))

    def value(self, name: str) -> Any:
        """실린 값 하나 — 안 실린 이름은 ``None``(«해당 없음»)."""
        return self.values.get(name)

    def as_dict(self) -> Dict[str, Any]:
        """응답에 실리는 꼴 — 종류 한 칸 + 값들이 **평평하게** 선다.

        값을 한 겹 더 감싸지 않는 이유는 거절과 같다: 종류가 이미 칸 집합을
        정하므로 그 겹은 정보 0인 자리이고, 고지마다 그만큼이 곱해진다.
        """
        return {"kind_tag": self.kind, **self.values}
