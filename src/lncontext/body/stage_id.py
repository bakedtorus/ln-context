"""StageId — 안쪽이 stage 를 나르는 값 객체.

안쪽(판, 초안, 판정, 대면)은 stage 를 이 값으로 나르고, 바깥(응답, 거절, 고지, 도구 설명, 훅의 글)은 출구에서 지금
이름으로 적는다. 글자의 일종이라 저장소의 칸과 사전의 열쇠로 그대로 쓰이지만, 출구는 **타입**으로 이것을 알아본다 —
본문 글 속에 우연히 같은 글자가 있어도 바꾸지 않는다.
"""

from __future__ import annotations

from typing import Optional


class StageId(str):
    """stage 하나의 식별자."""

    __slots__ = ()


def optional_stage_id(value: object) -> Optional[StageId]:
    """칸에서 읽은 값 하나 — 빈 칸이면 ``None``."""
    return None if value is None else StageId(str(value))


__all__ = ["StageId", "optional_stage_id"]
