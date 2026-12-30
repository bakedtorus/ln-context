"""WindowConfig — 살아 있는 노브 일곱 개와 그 산술. **재조립이 없다.**

★**배선 없는 기능에는 노브가 없다.** v0.2의 설정 표에는 소비처가 0인 키가
수십 개 있었다(memory_injection·anchor_*·llm_prune_*·summary_*·graph_*·
merge_*·short_assistant_* …). 그 유령 노브들은 «켜면 되는 기능이 있다»고
말하지만 켤 곳이 없어서, 값을 넣은 사람만 조용히 속는다. 0.3은 **실제로
읽히는 값만** 싣고, 모르는 키는 **거절한다**(조용히 무시하면 오타 하나가
설정을 통째로 무효로 만들고 아무 데도 안 적힌다).

★**설정 객체 하나가 끝까지 흐른다.** v0.2는 정책 객체가 압축마다 dict로
설정을 **재조립**했는데, 그 재조립이 키 하나를 빠뜨려 사용자가 넣은 값이
compress 시점에 조용히 버려졌다(``legacy2/context/compression_policy.py``
116-131의 ``emergency_tool_result_keep_chars`` 누락). 0.3은 재조립 자체를
없앴다 — 만든 객체 그대로가 엔진·필터·재조립까지 흐르므로, 값이 새는 자리가
구조적으로 없다.

★**호스트 스칼라는 노브가 아니라 인자다**: ``context_length``·실제 토큰 수는
매 호출 달라지는 호스트 사실이라 설정에 눕지 않고 :meth:`removal_budget` 의
인자로 온다. 설정에 넣으면 «어느 순간의 창 크기인가»가 낡은 채로 굳는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Tuple

from lncontext.window import token_count

# 노브 일곱 — 기본값의 자리는 여기 하나다.
DEFAULT_THRESHOLD = 0.8
DEFAULT_TARGET_RATIO = 0.6
DEFAULT_RELATIVE_REDUCTION_RATIO = 0.75
DEFAULT_PROTECT_FIRST_N = 0
DEFAULT_PROTECT_LAST_N = 15
DEFAULT_HYGIENE_HARD_MESSAGE_LIMIT = 400
DEFAULT_EMERGENCY_TOOL_RESULT_KEEP_CHARS = 1024


def target_token_count(context_length: int, target_ratio: float) -> int:
    """목표 보유량 = ``창 크기 × target_ratio``. 이 공식의 자리는 하나다.

    제거 예산(:meth:`WindowConfig.removal_budget`)은 여기서 뺀 값이고 최후
    하드컷은 여기까지 담는다 — 두 자리가 각자 곱하면 «벌 목표»와 «남길 목표»가
    갈려서, 필터가 열심히 지웠는데 밸브가 다시 지우는 일이 생긴다.
    """
    return int(context_length * target_ratio)


@dataclass(frozen=True)
class WindowConfig:
    """창 압축의 살아 있는 설정 한 벌 — 불변."""

    threshold: float = DEFAULT_THRESHOLD
    target_ratio: float = DEFAULT_TARGET_RATIO
    relative_reduction_ratio: float = DEFAULT_RELATIVE_REDUCTION_RATIO
    protect_first_n: int = DEFAULT_PROTECT_FIRST_N
    protect_last_n: int = DEFAULT_PROTECT_LAST_N
    hygiene_hard_message_limit: int = DEFAULT_HYGIENE_HARD_MESSAGE_LIMIT
    emergency_tool_result_keep_chars: int = (
        DEFAULT_EMERGENCY_TOOL_RESULT_KEEP_CHARS
    )

    def __post_init__(self) -> None:
        self._positive_ratio("threshold", self.threshold)
        self._positive_ratio("target_ratio", self.target_ratio)
        self._positive_ratio(
            "relative_reduction_ratio", self.relative_reduction_ratio
        )
        if self.threshold < self.target_ratio:
            # 역전은 오설정이다(대개 두 값이 뒤바뀐 것) — 조용히 clamp하면
            # «조기 발동 + 거의 미압축»이 정상 동작처럼 보인다.
            raise ValueError(
                f"threshold({self.threshold}) is below target_ratio"
                f"({self.target_ratio}) — with the trigger below the target,"
                " compression only fires and reduces nothing; the two"
                " values are probably swapped"
            )
        self._non_negative("protect_first_n", self.protect_first_n)
        self._non_negative("protect_last_n", self.protect_last_n)
        self._positive("hygiene_hard_message_limit",
                       self.hygiene_hard_message_limit)
        self._positive("emergency_tool_result_keep_chars",
                       self.emergency_tool_result_keep_chars)

    # ------------------------------------------------------------------ 생성

    @classmethod
    def field_names(cls) -> Tuple[str, ...]:
        """설정이 아는 키 전부 — 거절 문면이 이 목록을 싣는다."""
        return (
            "threshold",
            "target_ratio",
            "relative_reduction_ratio",
            "protect_first_n",
            "protect_last_n",
            "hygiene_hard_message_limit",
            "emergency_tool_result_keep_chars",
        )

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "WindowConfig":
        """설정 dict → 객체. **모르는 키는 거절한다.**

        조용히 무시하면 ``target_rasio`` 같은 오타 하나가 기본값으로 되돌아가고,
        그것을 알아채는 길은 «압축이 왜 이러지»뿐이다. 배선 없는 기능의 이름을
        적은 경우도 같은 거절을 받는다 — 그 이름은 여기 없는 기능이다.
        """
        known = set(cls.field_names())
        unknown = sorted(key for key in raw if key not in known)
        if unknown:
            raise ValueError(
                f"unknown window compression settings key: {unknown} —"
                f" the known keys are {list(cls.field_names())}; a feature"
                " that is not wired has no knob"
            )
        return cls(
            threshold=float(raw.get("threshold", DEFAULT_THRESHOLD)),
            target_ratio=float(raw.get("target_ratio", DEFAULT_TARGET_RATIO)),
            relative_reduction_ratio=float(
                raw.get(
                    "relative_reduction_ratio",
                    DEFAULT_RELATIVE_REDUCTION_RATIO,
                )
            ),
            protect_first_n=int(
                raw.get("protect_first_n", DEFAULT_PROTECT_FIRST_N)
            ),
            protect_last_n=int(
                raw.get("protect_last_n", DEFAULT_PROTECT_LAST_N)
            ),
            hygiene_hard_message_limit=int(
                raw.get(
                    "hygiene_hard_message_limit",
                    DEFAULT_HYGIENE_HARD_MESSAGE_LIMIT,
                )
            ),
            emergency_tool_result_keep_chars=int(
                raw.get(
                    "emergency_tool_result_keep_chars",
                    DEFAULT_EMERGENCY_TOOL_RESULT_KEEP_CHARS,
                )
            ),
        )

    # ------------------------------------------------------------------ 산술

    def needs_compression(
        self, prompt_tokens: int, context_length: int
    ) -> bool:
        """지금 압축해야 하는가 — 창 크기를 모르면(0) 잴 것이 없으니 아니다."""
        if context_length <= 0:
            return False
        return prompt_tokens >= int(context_length * self.threshold)

    def target_tokens(self, context_length: int) -> int:
        """이번 호출의 목표 보유량."""
        return target_token_count(context_length, self.target_ratio)

    def removal_budget(
        self,
        actual_tokens: int,
        context_length: int,
        total_content_chars: int,
    ) -> int:
        """벌어야 할 토큰 — 신호 우선순위에 따른 4단 폴백.

        1) 창 크기와 실제 토큰을 다 알면 «실제 − 목표»가 정답이다.
        2) 창 크기만 알면 문턱과 목표의 차이만큼이 이번에 줄일 몫이다.
        3) 실제 토큰만 알면 상대 축소비로 깎는다.
        4) 둘 다 모르면 글자 수로 추정한 뒤 같은 상대 축소비를 쓴다 — 글자
           환산 상수는 :mod:`~lncontext.window.token_count` 가 소유한다.


        아래로 갈수록 추정이지만 **0을 내지 않는다** — 0을 내면 압축이 발동한
        채로 아무것도 안 하고 끝나고, 그 무동작은 로그에도 «정상»으로 보인다.
        """
        if context_length > 0:
            if actual_tokens > 0:
                return max(
                    0, actual_tokens - self.target_tokens(context_length)
                )
            return int(context_length * (self.threshold - self.target_ratio))
        if actual_tokens > 0:
            return int(actual_tokens * (1.0 - self.relative_reduction_ratio))
        estimated = max(
            total_content_chars // token_count.CHARS_PER_TOKEN, 1
        )
        return int(estimated * (1.0 - self.relative_reduction_ratio))

    # ------------------------------------------------------------------ 검증

    @staticmethod
    def _positive_ratio(name: str, value: float) -> None:
        if not 0.0 < value <= 1.0:
            raise ValueError(
                f"«{name}» must be between 0 and 1 (got {value})"
            )

    @staticmethod
    def _non_negative(name: str, value: int) -> None:
        if value < 0:
            raise ValueError(f"«{name}» must be 0 or greater (got {value})")

    @staticmethod
    def _positive(name: str, value: int) -> None:
        if value <= 0:
            raise ValueError(f"«{name}» must be 1 or greater (got {value})")
