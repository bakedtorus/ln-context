"""StageDefinitionDoors — 정의를 내보내고, 미리 보고, 적용하는 세 문.

MCP 도구가 아니다. 명령(:mod:`lncontextservice.stage_definition_cli`)이 이 문을 부른다. 미리 보기는 파일과 지금 판에서 바뀌는 것을 이름으로 풀고 확인값을 주며, 적용은
파일과 확인값을 받아 다시 계산해 같을 때만 한 트랜잭션에 새 판을 쓴다. 다르면 아무것도 바꾸지 않는다.

적용은 상담의 동의를 검사하지 않는다 — 사람에게 묻는 것은 안내 문면이 요구한다.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Mapping, Optional, Set

from lncontext.body.body_context import BodyContext
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_apply import DefinitionMovedUnderApply, lay_definition
from lncontext.body.stage_definition_change import (
    FormerNames,
    change_faults,
    confirmation_of,
    difference,
    unwritten_stages,
)
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.body.tree_status import OPEN
from lncontextservice.surface.stage_definition_file import (
    DefinitionFileError,
    ReadDefinition,
    file_document,
    read_document,
)
from lncontextservice.surface.stage_guides import guides_of

logger = logging.getLogger(__name__)

SURFACE = "stage_definition"

FAULT_REVISION_BEHIND = "revision_behind"
FAULT_OTHER_STORE = "other_store"
FAULT_CONFIRMATION_DIFFERS = "confirmation_differs"


class StageDefinitionDoors:
    """저장소 하나의 정의의 문 — 부를 때마다 문맥 하나를 열고 닫는다."""

    def __init__(self, opened: Callable[[], BodyContext], clock: Callable[[], float]) -> None:
        self._opened = opened
        self._clock = clock

    # ------------------------------------------------------------ 문

    def export(self) -> Dict[str, Any]:
        """지금 판을 파일의 꼴로 — 바꾸는 것이 없다."""
        ctx = self._opened()
        try:
            revision = ctx.stage_definitions().latest()
            assert revision is not None
            return {
                "ok": True, "revision_no": revision.revision_no,
                "document": file_document(revision.definition, revision.revision_no, _store_id(ctx)),
            }
        finally:
            _closed(ctx)

    def preview(self, document: Mapping[str, Any]) -> Dict[str, Any]:
        """무엇이 바뀌는가와 확인값 — 바뀔 것이 없거나 세울 수 없으면 확인값이 없다. 쓰는 것이 없다."""
        ctx = self._opened()
        try:
            return self._previewed(ctx, document)
        finally:
            _closed(ctx)

    def apply(self, document: Mapping[str, Any], confirmation: str, applied_by: str) -> Dict[str, Any]:
        """확인값이 지금 다시 계산한 값과 같을 때만 새 판을 쓴다 — 다르면 무변경으로 거절한다."""
        ctx = self._opened()
        try:
            ctx.begin_immediate()
            ctx.follow_definition()
            seen = self._previewed(ctx, document)
            if not seen["ok"]:
                return seen
            if seen["confirmation"] != confirmation:
                return {"ok": False, "faults": [_fault(
                    FAULT_CONFIRMATION_DIFFERS,
                    "the file, the store's definition or the open nodes it touches are not what was previewed; preview again and show the person "
                    "what changes now",
                )]}
            latest = ctx.stage_definitions().latest()
            assert latest is not None
            definition = read_document(document)[0].definition
            number = lay_definition(ctx, definition, latest.revision_no, self._clock(), applied_by)
            ctx.commit()
            logger.warning("stage definition revision %d applied by %s — %s", number, applied_by, sorted(seen["difference"]))
            return {
                "ok": True, "revision_no": number, "difference": seen["difference"],
                "document": file_document(definition, number, _store_id(ctx)),
            }
        except DefinitionMovedUnderApply as moved:
            return {"ok": False, "faults": [_fault(FAULT_CONFIRMATION_DIFFERS, str(moved))]}
        finally:
            _closed(ctx)

    # ------------------------------------------------------------ 계산

    def _previewed(self, ctx: BodyContext, document: Mapping[str, Any]) -> Dict[str, Any]:
        latest = ctx.stage_definitions().latest()
        assert latest is not None
        try:
            read, filled = read_document(document)
        except DefinitionFileError as wrong:
            return {"ok": False, "faults": wrong.faults}
        faults = [*_place_faults(ctx, read, latest.revision_no), *self._change_faults(ctx, latest.definition, read)]
        if faults:
            return {"ok": False, "faults": faults, "document": filled}
        changes = difference(latest.definition, read.definition)
        answer: Dict[str, Any] = {
            "ok": True, "revision_no": latest.revision_no, "difference": changes, "confirmation": None,
            "document": filled,
        }
        if changes:
            answer["affected"] = _affected(ctx, latest.definition, read.definition)
            answer["confirmation"] = confirmation_of(read.definition, latest.revision_no, answer["affected"])
        unwritten = list(unwritten_stages(read.definition))
        if unwritten:
            answer["unwritten_stages"] = unwritten
        moved = _moved_bases(read.definition)
        if moved:
            answer["base_changed_texts"] = moved
        return answer

    @staticmethod
    def _change_faults(ctx: BodyContext, standing: StageDefinition, read: ReadDefinition) -> List[Dict[str, Any]]:
        store = ctx.stage_definitions()
        former = FormerNames(
            {**store.former_names(), **{name: one for one, name in standing.names_by_stage_id().items()}},
            {**store.former_role_names(), **{name: one for one, name in standing.names_by_role_id().items()}},
        )
        return [one.as_dict() for one in change_faults(standing, read.definition, former, read.created)]


# ---------------------------------------------------------------- 저장소의 사실


def _place_faults(ctx: BodyContext, read: ReadDefinition, standing_revision_no: int) -> List[Dict[str, Any]]:
    faults: List[Dict[str, Any]] = []
    if read.store_id != _store_id(ctx):
        faults.append(_fault(FAULT_OTHER_STORE, "the file was exported from another store"))
    if read.revision_no != standing_revision_no:
        faults.append(_fault(
            FAULT_REVISION_BEHIND,
            f"the file was made from revision {read.revision_no} and the store stands at {standing_revision_no}; export "
            "again and carry the edits over",
        ))
    return faults


def _affected(ctx: BodyContext, before: StageDefinition, after: StageDefinition) -> Dict[str, Any]:
    """바뀌면 닿는 열린 node 의 수 — 닫을 길이 없어지는 것, 자리가 맞지 않게 되는 것, 물러나는 stage 의 것."""
    now, then = before.process_definition(), after.process_definition()
    projection = ctx.projection()
    unclosable: Dict[str, int] = {}
    misplaced: Dict[str, int] = {}
    retired: Dict[str, int] = {}
    stuck = {tag for tag in then.chain_order() if not _closes(then, tag)}
    stuck_before = {tag for tag in now.chain_order() if not _closes(now, tag)}
    for row in TreeStateGate(ctx).reading(SURFACE).each():
        tag = projection.stage_tag_of(row.item_no)
        if row.state != OPEN or tag is None or tag == then.root_tag() or not then.is_known(tag):
            continue
        name = then.name_of(tag)
        if tag in stuck and tag not in stuck_before:
            unclosable[name] = unclosable.get(name, 0) + 1
        if then.retirement_of(tag) is not None and now.retirement_of(tag) is None:
            retired[name] = retired.get(name, 0) + 1
        parent_no = projection.current_parent_of(row.item_no)
        parent = None if parent_no is None else projection.stage_tag_of(parent_no)
        if parent is not None and then.is_known(parent) and now.is_known(parent) and now.is_known(tag):
            if now.allows(parent, tag) and not then.allows(parent, tag):
                misplaced[name] = misplaced.get(name, 0) + 1
    found = {
        "open_nodes_no_longer_closable": unclosable, "open_nodes_out_of_place": misplaced,
        "open_nodes_on_retired_stages": retired,
    }
    return {key: value for key, value in found.items() if value}


def _closes(process: ProcessDefinition, tag: str) -> bool:
    """이 stage 의 새 node 에서, 쓸 수 있는 자리만 밟아 닫음에 닿을 수 있는가 — 물러난 stage 는 새로 밟지 못한다."""
    if tag == process.root_tag():
        return True
    seen: Set[str] = set()
    waiting: List[str] = [tag]
    while waiting:
        here = waiting.pop()
        if process.allows_disposition(here):
            return True
        seen.add(here)
        waiting.extend(
            one for one in process.allowed_from(here) if one not in seen and process.takes_new_writes(one, here)
        )
    return False


def _moved_bases(definition: StageDefinition) -> List[str]:
    """지정한 글의 바탕이 된 제품 글이 바뀐 stage 의 이름."""
    process = definition.process_definition()
    return [
        process.name_of(one.stage_id)
        for one in guides_of(definition, process, list(definition.custom_texts)) if one.base_changed
    ]


def _store_id(ctx: BodyContext) -> str:
    return ctx.store_identity().store_id


def _closed(ctx: BodyContext) -> None:
    ctx.rollback()
    ctx.close()


def _fault(kind: str, detail: str, names: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"kind": kind, "names": names or [], "detail": detail}


__all__ = [
    "FAULT_CONFIRMATION_DIFFERS",
    "FAULT_OTHER_STORE",
    "FAULT_REVISION_BEHIND",
    "StageDefinitionDoors",
]
