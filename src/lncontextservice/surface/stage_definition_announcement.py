"""StageDefinitionAnnouncement — 정의의 판이 바뀐 뒤 한 대화의 첫 응답이 싣는 고지.

대화 문맥 하나가 이 객체 하나를 쥔다: 선 때의 판을 본 것으로 치고, 그 뒤 판이 바뀌면 다음 응답 하나가 무엇이
바뀌었는지(옛 이름과 지금 이름의 짝, 더해진 이름, 물러난 이름, 그 밖에 바뀐 갈래)를 싣는다. 도구의 설명이 말하지 않는
것(안내 문구, 상담)만 바뀐 판은 싣지 않는다. 쓰기 표면과 읽기 표면이 한 객체를 나눠 쥐므로 한 변경은 한 번만 나간다.

모듈 경계: 판 열의 읽기만 받는다 — 문을 감싸는 자리(:class:`~lncontextservice.surface.stage_name_doors.StageNameDoors`)가
부르고, 빼면 고지만 사라진다.
"""

from __future__ import annotations

from typing import Callable, Optional, Tuple

from lncontext.body.notice import Notice
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_change import difference
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.interface_text import NOTICE_STAGE_DEFINITION_CHANGED, text


class StageDefinitionAnnouncement:
    """한 대화가 어느 판까지 알았는가."""

    def __init__(self, definitions: Callable[[], StageDefinitionStore], told_revision_no: int) -> None:
        self._definitions = definitions
        self._told = told_revision_no

    def pending(self, standing_revision_no: int) -> Tuple[Notice, ...]:
        """지금 판까지의 변경 고지 — 알릴 것이 없으면 빈손이고, 어느 쪽이든 지금 판을 안 것으로 적는다."""
        told, self._told = self._told, standing_revision_no
        if told == standing_revision_no or told == 0:
            return ()
        store = self._definitions()
        notice = _difference(store.revision(told).definition, store.revision(standing_revision_no).definition)
        return () if notice is None else (notice,)


# 도구의 설명이 말하는 것 — 안내 문구와 상담은 설명에 없다.
_SPOKEN = ("transitions", "kinds", "recursion", "reliability", "order", "roles")


def _difference(before: StageDefinition, now: StageDefinition) -> Optional[Notice]:
    changes = difference(before, now)
    renamed = changes.get("renamed_stages", [])
    added = [*changes.get("added_stages", []), *changes.get("returned_stages", [])]
    retired = [one["stage"] for one in changes.get("retired_stages", [])]
    others = [key for key in _SPOKEN if key in changes]
    if not (renamed or added or retired or others):
        return None
    return Notice(NOTICE_STAGE_DEFINITION_CHANGED, {
        "message_text": text("notice.stage_definition_changed"),
        "renamed": renamed, "added": added, "retired": retired, "others": others,
    })


__all__ = ["StageDefinitionAnnouncement"]
