"""refusal_manual — 거절 경우의 대처법 문단을 꺼내는 잎.

거절을 받은 쪽은 그 응답만 읽고 다음 호출을 고칠 수 있어야 한다. 고칠 값(expected)은 거절 값객체가 나르고,
대처법은 그 거절이 난 **경우 하나**의 문단이다. 문단의 정본은 카탈로그의 경우 표다 — 경우 이름 ``X`` 의 문단은
``refusal_case.X`` 템플릿이고(:data:`~lncontext.interface_text.REFUSAL_CASE_CODES` 가 그 이름의 목록), 이 잎은
그것을 꺼내 줄 뿐 글을 짓지 않는다. 같은 코드의 다른 경우의 글은 싣지 않는다.

모듈 경계: 카탈로그만 읽는다. 저장소도 표면도 모르고, 응답 출구
(:func:`~lncontextservice.surface.response_wire.refusal_dict`)가 경우 이름을 명시 인자로 준다. 그 호출 한 줄을 빼면
거절은 값만 싣고, 이 모듈은 통째로 빠진다.
"""

from __future__ import annotations

from lncontext.interface_text import REFUSAL_CASE_CODES, refusal_case_key, text

MANUAL_KEY = "manual_text"


def case_paragraph(case: str) -> str:
    """경우 하나의 대처법 문단 — 표 밖의 이름은 KeyError로 죽는다(거절 값객체가 이미 막는 자리다)."""
    if case not in REFUSAL_CASE_CODES:
        raise KeyError(f"refusal case outside the case table: {case!r}")
    return text(refusal_case_key(case))
