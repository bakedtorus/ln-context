"""project_text_argument — 읽기 문 열 개가 함께 받는 선택 인자 ``project_text`` 의 선언 한 자리.

읽기 표면의 꼴 선언(:mod:`~lncontextservice.surface.read_surface`)과 그 갈래(:mod:`~lncontextservice.surface.other_project_reads`)가
같은 이름과 상한을 여기서 읽는다 — 두 벌로 적으면 하나가 낡는다.
"""

from __future__ import annotations

from lncontextservice.surface.request_shape import STRING, Field

PROJECT_TEXT = "project_text"
PROJECT_TEXT_MAX_CHARS = 128


def project_text_field() -> Field:
    """``project_text`` 의 선언 — 선택이고, 비지 않은 128자까지의 글이다."""
    return Field(
        PROJECT_TEXT,
        STRING,
        "another project's name or store_id prefix (8+ hex); reads that project read-only",
        max_chars=PROJECT_TEXT_MAX_CHARS,
        non_blank=True,
    )


__all__ = ["PROJECT_TEXT", "PROJECT_TEXT_MAX_CHARS", "project_text_field"]
