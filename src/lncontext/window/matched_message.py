"""MatchedMessage — 창 메시지 하나를 **도메인 성질로** 읽는 얇은 겉면.

필터가 다루는 단위다. 쥐는 것은 원 dict **참조**와 포맷터 하나뿐 — 값을 복사해
들지 않으므로, 다른 자리에서 그 메시지가 바뀌면 여기서도 바뀐 것이 보인다.

★**얇다**: v0.2의 같은 이름 객체는 LLM 분해 산물(요약·해시태그)의 좌석과
그 좌석이 비었을 때의 전이기 폴백을 함께 날랐다. 0.3에는 분해가 없고 전이기도
없다 — 포맷터는 **항상** 있고, 없는 데이터의 자리도 없다. 남은 것은 원 dict
참조·등급·내용 해시·판정 위임·형식보존 사본 몇 개다.

★**동일성은 두 축이다**: 파이썬 객체 동일성(:meth:`is_outer` — splice가 편집
대상을 리스트에서 찾는 좌표)과 창 안 순서(:meth:`ordinal` — 「먼저인가」를 답하는
좌표). 앞의 것은 사본 교체에서 바뀌고 뒤의 것은 안 바뀐다.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from lncontext.window import message_ordinal
from lncontext.window.compression_tier import classify_tier
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.token_count import count_message_tokens

# 비상 절단이 남기는 표식 — 「이 결과는 앞머리만 남았다」를 뒤에서 알아보는 칸.
EMERGENCY_TRUNCATED_KEY = "_emergency_truncated"

# 툴콜을 걷어낸 assistant에 남기는 표식 — 산문은 남고 호출만 사라졌다는 사실.
PRUNED_TOOL_CALLS_KEY = "_pruned_tool_calls"


class MatchedMessage:
    """원 메시지 dict + 포맷터 — 상태는 전부 사적이다."""

    def __init__(self, outer: Msg, formatter: MessageFormatter) -> None:
        self._outer = outer
        self._formatter = formatter

    # ------------------------------------------------------------ 좌표·동일성

    def ordinal(self) -> int:
        """창 안 순서 — 사본으로 교체돼도 유지된다."""
        return message_ordinal.ordinal_of(self._outer)

    def identity(self) -> int:
        """빌려 쓴 dict의 객체 동일성 — 집합 소속 판정의 키."""
        return id(self._outer)

    def is_outer(self, msg: Msg) -> bool:
        """*msg* 가 바로 이 겉면이 감싼 그 dict인가(splice의 좌표)."""
        return msg is self._outer

    def content_key(self) -> str:
        """내용 해시 — 같은 역할·같은 본문이면 같은 값(도구는 안 본다)."""
        return self._formatter.content_key(self._outer)

    # ---------------------------------------------------------------- 성질

    def role(self) -> str:
        return self._formatter.role(self._outer)

    def is_user(self) -> bool:
        return self.role() == "user"

    def is_tool_result(self) -> bool:
        """tool 역할인가 — 비상 절단이 겨누는 **유일한** 과녁이다.

        유저의 말과 assistant의 사고는 지혜라 자동으로 잘리지 않는다. 잘려도
        되면서 지금 자리를 차지하고 있는 것은 도구 결과뿐이다.
        """
        return self.role() == "tool"

    def content_text(self) -> str:
        return self._formatter.content_text(self._outer)

    def tier(self) -> str:
        """압축 등급 T0–T3 — 포맷터의 구조 사실을 등급으로 옮긴 값."""
        return classify_tier(
            self._formatter.tool_kinds(self._outer),
            self._formatter.all_paths_are_docs(self._outer),
        )

    def is_tier(self, tier: str) -> bool:
        return self.tier() == tier

    def has_tool_calls(self) -> bool:
        return self._formatter.has_tool_calls(self._outer)

    def has_reasoning(self) -> bool:
        return self._formatter.has_reasoning(self._outer)

    def tool_names(self) -> List[str]:
        return self._formatter.tool_names(self._outer)

    def file_paths(self) -> List[str]:
        return self._formatter.file_paths(self._outer)

    def file_operations(self) -> List[Tuple[str, str]]:
        return self._formatter.file_operations(self._outer)

    def is_synthetic(self) -> bool:
        return self._formatter.is_synthetic(self._outer)

    def is_empty_assistant(self) -> bool:
        return self._formatter.is_empty_assistant(self._outer)

    def is_protected(self) -> bool:
        """보호구역인가 — 마스크가 **실시간으로** 읽는 그 값이다."""
        return message_ordinal.is_protected(self._outer)

    def token_count(self) -> int:
        """이 메시지가 지금 차지하는 토큰 추정."""
        return count_message_tokens(self._outer)

    # ------------------------------------------------------------ 형식보존 사본

    def without_tool_calls(self) -> Msg:
        """툴콜만 걷어낸 사본 — 산문은 남는다. 원본은 안 건드린다."""
        stripped = self._formatter.without_tool_calls(self._outer)
        stripped[PRUNED_TOOL_CALLS_KEY] = True
        return stripped

    def without_reasoning(self) -> Msg:
        """reasoning 칸만 걷어낸 사본. 원본은 안 건드린다."""
        return self._formatter.without_reasoning(self._outer)

    def truncated_to(self, keep_chars: int, marker: str) -> Msg:
        """앞머리 *keep_chars* 만 남기고 나머지를 표식으로 대체한 사본.

        *marker* 는 잘린 글자 수를 받는 ``{n}`` 자리표를 가진 문면이다 — 얼마나
        사라졌는지 안 적으면 읽는 쪽이 «원래 이만큼이었다»를 알 길이 없다.
        """
        content = self.content_text()
        dropped = max(0, len(content) - keep_chars)
        replaced = self._formatter.with_content(
            self._outer, content[:keep_chars] + marker.format(n=dropped)
        )
        replaced[EMERGENCY_TRUNCATED_KEY] = True
        return replaced

    def snapshot(self) -> Dict[str, Any]:
        """원 dict의 얕은 사본 — 시험과 진단이 안을 볼 때만 쓴다."""
        return dict(self._outer)
