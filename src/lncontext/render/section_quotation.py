"""SectionQuotation — 한 자리가 실어 나르는 **본문과 그 탑재 상태**.

인용은 *추출*이다(계약 §2: LLM 무개입·요약 폴백 금지). 그래서 이 객체가 나르는
것은 원문 조각과, **그 조각이 왜 그만큼인가**의 값이다.

★**사유는 문장이 아니라 상태 토큰과 수치다**: 옛 꼴은 「본문 1240자
중 앞 300자」·「이번 수명에 이미 건넴(판 3)」 같은 한 줄을 실었는데, 그 줄은 부를
때마다 같은 틀에 이번 자리의 수치를 끼운 것이었다 — 틀은 도구 설명의 자리이고
응답에 남는 것은 :meth:`state` 와 계수·좌표뿐이다. 히트마다 곱해지던 산문이
사라지고, 받는 쪽은 «전문인가»를 문면 대조가 아니라 값으로 안다.

상태 여섯(:data:`~lncontext.interface_text.BODY_STATE_TOKENS`):

- ``whole``·``prefix`` — 실었다. 얼마나 실었는지는 :meth:`chars_shown` 과
  :meth:`chars_total` 이 답한다.
- ``shown_this_lifetime``·``shown_in_this_response`` — 안 실었다. 같은 글이 이미
  행위자에게 가 있어서다(어디에 있는지는 :meth:`revision_ordinal` 과
  :meth:`carrier_no`).
- ``beyond_budget`` — 안 실었다. 이 응답의 인용 예산이 다해서다.
- ``axis_first`` — 안 실었다. 결정이 있는 chain 의 닫음 node 이고, 그 축이 아직 안 나갔다.

★**상태가 빈 자리도 있다**: 인용 층이 돌지 않았거나(:meth:`unattempted`), 대상이
없어서 실을 것이 애초에 없던 자리다 — 후자의 사유는 인용 줄의 상태 칸
(:class:`~lncontext.body.companion_citation.CompanionCitation`)이 이미 말하므로
여기서 두 번 말하지 않는다.

★**모르는 길이는 0이 아니다**: 본문 전체의 글자 수는 이미 읽은
자리에서만 알고, 모르는 자리는 ``None`` 이다. 0은 **실제로 빈 본문**의 길이라
예산·접힘으로 안 실은 자리에 0을 세우면 둘이 한 값으로 섞인다. 모르는 길이를
채우려고 안 싣기로 한 자리에서 저장소를 새로 읽지도 않는다.
"""

from __future__ import annotations

from typing import Optional

from lncontext.interface_text import (
    BODY_AXIS_FIRST,
    BODY_BEYOND_BUDGET,
    BODY_PREFIX,
    BODY_SHOWN_IN_THIS_RESPONSE,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_STATE_TOKENS,
    BODY_WHOLE,
)


class SectionQuotation:
    """한 자리의 본문 — 원문 조각과 그 조각이 그만큼인 **사유의 값들**."""

    def __init__(
        self,
        text: str = "",
        section_length: Optional[int] = None,
        state: str = "",
        ordinal: Optional[int] = None,
        carrier_no: Optional[int] = None,
    ) -> None:
        if state and state not in BODY_STATE_TOKENS:
            raise ValueError(
                f"body state outside the vocabulary: {state!r} — allowed "
                f"states {BODY_STATE_TOKENS}"
            )
        if section_length is not None and (
            isinstance(section_length, bool)
            or not isinstance(section_length, int)
            or section_length < 0
        ):
            raise ValueError(
                f"body length must be a known non-negative integer or None "
                f"(unknown): {section_length!r}"
            )
        self._text = text
        self._section_length = section_length
        self._state = state
        self._ordinal = ordinal
        self._carrier_no = carrier_no

    # ---------------------------------------------------------------- 실린 것

    @staticmethod
    def quoted(text: str, section_length: int) -> "SectionQuotation":
        """*section_length* 자짜리 본문에서 *text* 를 그대로 떠 왔다."""
        return SectionQuotation(
            text=text,
            section_length=section_length,
            state=(
                BODY_WHOLE if len(text) >= section_length else BODY_PREFIX
            ),
        )

    # ------------------------------------------------------------ 안 실린 것

    @staticmethod
    def unattempted() -> "SectionQuotation":
        """인용 층이 돌지 않은 자리 — 표면에 아무 값도 말하지 않는다.

        ★*«인용을 못 했다»가 아니다*: 인용을 **안 건** 자리(warm-start push·
        recency 앵커처럼 인용 층이 배선되지 않은 경로)라, 상태를 지어내면 없는
        실패를 보고하는 것이 된다.
        """
        return SectionQuotation()

    @staticmethod
    def silent() -> "SectionQuotation":
        """실을 것이 없던 자리 — 사유는 **부르는 줄의 상태 칸**이 이미 말한다.

        인용 대상이 없거나 삭제됐거나 좌표가 결손인 자리가 여기다. 그 셋은
        :class:`~lncontext.body.companion_citation.CompanionCitation` 의 상태가
        갈라 말하므로, 같은 사실을 본문 칸에서 한 번 더 말하지 않는다.
        """
        return SectionQuotation()

    @staticmethod
    def beyond_budget(
        whole_chars: Optional[int] = None, ordinal: Optional[int] = None
    ) -> "SectionQuotation":
        """이 응답의 인용 예산이 다해 줄만 나간다.

        *whole_chars*·*ordinal* 은 **이미 읽은 자리만** 준다 — 조립이
        현행 판을 이미 쥔 히트는 길이와 판 서수를 버리지 않고, 저장소를 읽기 전에
        예산이 다한 인용은 둘 다 모른 채 ``None`` 으로 선다.
        """
        return SectionQuotation(
            section_length=whole_chars,
            state=BODY_BEYOND_BUDGET,
            ordinal=ordinal,
        )

    @staticmethod
    def axis_first(whole_chars: int, ordinal: int) -> "SectionQuotation":
        """축(그 node 가 선 결정과 설계)이 아직 안 나가 본문을 미룬다 — 길이와 판은 이미 읽었다."""
        return SectionQuotation(section_length=whole_chars, state=BODY_AXIS_FIRST, ordinal=ordinal)

    @staticmethod
    def shown_this_lifetime(
        ordinal: int, whole_chars: Optional[int] = None
    ) -> "SectionQuotation":
        """이번 수명에 이미 건넸다 — 크기는 **이미 읽은 자리에서만** 안다.

        수명 장부는 글자 수를 안 쥐고, 알아내려고 안 싣기로 한 자리에서 저장소를
        읽으면 아끼려던 것의 절반이 되돌아온다. 그래서 조립이 이미 현행 판을 읽은
        자리만 *whole_chars* 를 주고, 나머지는 ``None``(미상)이다.
        """
        return SectionQuotation(
            section_length=whole_chars,
            state=BODY_SHOWN_THIS_LIFETIME,
            ordinal=ordinal,
        )

    @staticmethod
    def shown_in_this_response(
        whole_chars: int, ordinal: int, carrier_no: Optional[int] = None
    ) -> "SectionQuotation":
        """이 **응답**의 다른 자리에 같은 판의 글이 이미 있다.

        *carrier_no* 는 그 글을 실어 준 항목의 번호다 — 제 순위로 선 자리면
        번호가 같으므로 싣지 않는다(같은 값의 두 번째 사본이다).
        """
        return SectionQuotation(
            section_length=whole_chars,
            state=BODY_SHOWN_IN_THIS_RESPONSE,
            ordinal=ordinal,
            carrier_no=carrier_no,
        )

    # ------------------------------------------------------------------ 읽기

    def text(self) -> str:
        """실린 원문 그대로(없으면 빈 문자열·재서술 금지)."""
        return self._text

    def state(self) -> str:
        """탑재 상태 토큰 — 말할 것이 없는 자리는 빈 문자열."""
        return self._state

    def chars_shown(self) -> int:
        """이 자리에 실제로 실린 글자 수."""
        return len(self._text)

    def chars_total(self) -> Optional[int]:
        """본문 전체의 글자 수 — 모르는 자리는 ``None``(0은 실제로 빈 본문이다)."""
        return self._section_length

    def revision_ordinal(self) -> Optional[int]:
        """이미 건넸거나 확보한 판의 서수 — 해당 없는 자리는 ``None``."""
        return self._ordinal

    def carrier_no(self) -> Optional[int]:
        """이 응답에서 그 글을 실어 준 항목의 번호 — 없으면 ``None``."""
        return self._carrier_no

    def is_partial(self) -> bool:
        """본문의 **일부**만 실었나(통짜로 위장 금지)."""
        return self._state == BODY_PREFIX

    def length(self) -> int:
        """예산에서 실제로 쓴 글자 수(안 실었으면 0)."""
        return len(self._text)
