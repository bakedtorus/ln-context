"""MessageFormatter — 호스트 메시지의 **스키마를 아는 유일한 자리**.

필터도 :class:`~lncontext.window.matched_message.MatchedMessage` 도 원 dict의
칸 이름을 모른다. 「이 메시지의 역할은 무엇인가」·「도구 호출이 어느 파일을
겨누는가」·「호출 인자가 무엇인가」를 전부 이 포트에 묻고, 호스트 형식이
바뀌면 **구현체 하나만** 갈아 끼운다.

★**무상태**다: 포맷터 하나를 주입하고 메시지는 인자로 넘긴다. 포맷터가 쥐는 것은
호스트 지식이지 메시지별 상태가 아니므로, 창 하나에 인스턴스 하나면 족하다.

★**읽기와 «형식보존 쓰기»가 한 포트에 있다**: ``without_tool_calls`` 처럼 칸
하나를 걷어낸 사본을 만드는 일도 스키마 지식이다. 읽기만 포트에 두고 쓰기를
소비처에 두면, 소비처가 다시 칸 이름을 알게 되어 포트가 새는 것을 못 막는다.

``Msg`` = 호스트 경계의 seam 타입. 원 dict가 이름을 갖는 곳은 여기 한 줄뿐이다.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, Tuple

Msg = Dict[str, Any]


class MessageFormatter(Protocol):
    """원 메시지 dict → 도메인 성질(읽기) + 형식보존 사본(쓰기)."""

    # ------------------------------------------------------------ 역할·내용

    def role(self, msg: Msg) -> str:
        """역할 — ``user``/``assistant``/``tool``/``system``."""
        ...

    def content_text(self, msg: Msg) -> str:
        """본문 텍스트. content가 str이든 파트 리스트든 같은 문자열로 편다."""
        ...

    def has_reasoning(self, msg: Msg) -> bool:
        """reasoning 계열 칸에 내용이 있는가(:meth:`without_reasoning` 의 읽기
        짝 — 칸 이름을 아는 것이 스키마 지식이라 여기 산다)."""
        ...

    def has_tool_calls(self, msg: Msg) -> bool:
        """비어 있지 않은 ``tool_calls`` 를 나르는가."""
        ...

    def is_synthetic(self, msg: Msg) -> bool:
        """호스트가 턴 중간에 끼워 넣은 **합성 비계**인가.

        호스트가 실제로 찍는 표식만 본다 — 우리가 상상한 키를 더하면 그 가지는
        영원히 안 도는 죽은 분기가 된다.
        """
        ...

    def is_empty_assistant(self, msg: Msg) -> bool:
        """내용이 없는(혹은 ``"(empty)"`` 인) assistant 메시지인가.

        **툴콜을 나르는 assistant는 아니다** — 호출이 곧 내용이라, 그것을 빈
        것으로 걷으면 뒤따르는 도구 결과가 고아가 된다(툴 그룹 원자성).
        """
        ...

    def tool_kinds(self, msg: Msg) -> List[str]:
        """도구별 **구조적 종류** — ``general``/``file``.

        무엇을 압축 tier로 볼지는 :func:`~lncontext.window.compression_tier.
        classify_tier` 의 몫이다. 포맷터는 형식 사실까지만 낸다.
        """
        ...

    def all_paths_are_docs(self, msg: Msg) -> bool:
        """파일 경로가 **있고** 그 전부가 ``.md`` 문서인가(T3 ⊥ T2 의 눈금)."""
        ...

    def tool_names(self, msg: Msg) -> List[str]:
        """이 메시지의 tool_calls가 부르는 도구 이름 전부(없으면 빈 목록).

        접근점 구간 표(:class:`~lncontext.window.access_segment_table.
        AccessSegmentTable`)와 skill 그룹 탐지가 이름을 읽는 한 자리.
        """
        ...

    def call_arguments(self, msg: Msg) -> List[Tuple[str, Dict[str, Any]]]:
        """이 메시지의 tool_calls가 나르는 ``(도구이름, 인자 dict)`` 전부.

        ★**인자의 모양을 아는 것도 호스트 스키마 지식이다**: hermes 는 인자를
        JSON 문자열로 실어 보내고 다른 호스트는 dict 로 싣는다. 소비처(구간 표의
        번호 수확)가 그 갈림을 각자 풀면 호스트를 하나 더 무는 날 자리마다 다르게
        틀린다. 못 읽은 인자는 **빈 dict** 이지 오류가 아니다 — 인자를 못 읽는
        것은 그 호출에서 번호를 못 줍는 사실일 뿐이고, 번호는 결과에서도 온다.
        """
        ...

    def content_key(self, msg: Msg) -> str:
        """내용 해시 — ``hash(role + 전체 content)``. 도구는 안 본다.

        반복 유저 턴을 묶는 동일성 축이라 **모든 메시지가 균일하게 나르는 칸**만
        접는다. ``tool_calls`` 는 간헐적이라 균일 키의 재료가 못 된다.
        """
        ...

    def file_operations(self, msg: Msg) -> List[Tuple[str, str]]:
        """이 메시지의 tool_calls가 겨누는 ``(경로, 도구이름)`` **전부**.

        소비처가 자기 정책으로 op를 거른다(툴콜 그룹은 patch 제외·문서 stale은
        포함) — 자리마다 다시 파싱하면 그 셋이 조용히 갈린다.
        """
        ...

    def file_paths(self, msg: Msg) -> List[str]:
        """:meth:`file_operations` 의 경로만 본 것."""
        ...

    def extract_tool_result(self, msg: Msg) -> Optional[Tuple[str, str]]:
        """tool 역할 메시지에서 ``(call_id, 결과 텍스트)``, 아니면 ``None``."""
        ...

    # -------------------------------------------------------- 형식보존 쓰기

    def without_tool_calls(self, msg: Msg) -> Msg:
        """``tool_calls`` 만 걷어낸 사본. 원본은 절대 안 건드린다."""
        ...

    def without_reasoning(self, msg: Msg) -> Msg:
        """reasoning 계열 칸만 걷어낸 사본. 원본은 절대 안 건드린다."""
        ...

    def with_content(self, msg: Msg, content: str) -> Msg:
        """content만 바꾼 사본 — 역할·나머지 칸은 그대로."""
        ...
