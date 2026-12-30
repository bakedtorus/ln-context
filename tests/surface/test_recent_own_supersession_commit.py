"""확정하면서 방금 쓴 제 node를 물린다 — 끝나는 조건 아홉.

실 조립(표면·라이터 큐·색인)으로 잰다. 호출 귀속은 seam(:func:`~lncontextservice.surface.
call_attribution.attributed_as`)을 직접 세워 민다 — 판의 호출자 칸이 그 key를 받는다.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any, ContextManager, Dict, Optional

from surface_stage import CONCEPT, STRUCTURE, SurfaceStage

from lncontext.body.recent_own_supersession import RECENT_OWN_SUPERSEDE_SECONDS
from lncontext.interface_text import (
    REASON_CALLER_UNKNOWN,
    REASON_CITATION_ABSENT,
    REASON_HAS_CHILDREN,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_SAME_SESSION,
    REASON_PAST_RECENT_WINDOW,
    REASON_STAGE_DIFFERS,
    REASON_SUCCESSOR_NOT_NEWER,
    REFUSAL_FIX_ARGUMENT,
)
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as

SESSION = "claude:s1"
OTHER_SESSION = "claude:s2"
ARGUMENT = "supersedes_own_recent_no"
OLD_TEXT = "먼저 써 둔 결정 가나다라 마바사"


def _as(caller: Optional[str]) -> ContextManager[None]:
    if caller is None:
        return nullcontext()
    return attributed_as(CallerResolution(caller_key=caller))


def _write_old(stage: SurfaceStage, parent: int, caller: Optional[str] = SESSION) -> int:
    with _as(caller):
        return stage.number_of(OLD_TEXT, CONCEPT, parent, body=f"{OLD_TEXT}의 본문")


def _open(stage: SurfaceStage, summary: str, stage_tag: str, parent: int) -> int:
    with _as(SESSION):
        opened = stage.draft(summary, stage_tag, parent)
    assert opened["ok"], opened
    return int(opened["result"]["draft_no"])


def _commit(
    stage: SurfaceStage, draft_no: int, parent: int, old: int,
    caller: Optional[str] = SESSION, cite: bool = True,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"draft_no": draft_no, "parent_no": parent, ARGUMENT: old}
    if cite:
        payload["cited_nos"] = [old]
    with _as(caller):
        return stage.write.commit_draft(payload)


def _state(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    entry = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]
    state: Dict[str, Any] = entry["item"]["node_state"]
    return state


def _found(stage: SurfaceStage, node_no: int) -> bool:
    found = stage.read.retrieve_nodes({"query_text": OLD_TEXT})
    assert found["ok"], found
    return node_no in found["result"].get("node_nos", [])


def _refused_with(answer: Dict[str, Any], reason_tag: str, old: int) -> Dict[str, Any]:
    assert not answer["ok"], answer
    faults = answer["rejection"]["faults"]
    fault = next(one for one in faults if one.get("reason_tag") == reason_tag)
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == ARGUMENT
    assert fault["node_no"] == old
    return dict(fault)


def _untouched_and_recommittable(
    stage: SurfaceStage, old: int, draft_no: int, parent: int
) -> None:
    """거절 뒤 X는 그대로이고, 초안은 인자 없이 다시 확정된다."""
    assert _state(stage, old).get("superseded_flag", False) is False
    assert _found(stage, old)
    with _as(SESSION):
        again = stage.write.commit_draft({"draft_no": draft_no, "parent_no": parent})
    assert again["ok"], again
    assert "superseded_no" not in again["result"]


def test_a_rewrite_by_the_same_session_retires_the_old_node(stage: SurfaceStage) -> None:
    """첫째 — 물러난 X는 검색에서 빠지고, 핀포인트가 후계와 근거로 새 node를 답한다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    assert _found(stage, old)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    committed = _commit(stage, new, generation, old, caller=f"{SESSION}/agent:a1")

    assert committed["ok"], committed
    assert committed["result"]["node_no"] == new
    assert committed["result"]["superseded_no"] == old
    assert not _found(stage, old)
    state = _state(stage, old)
    assert state["superseded_flag"] is True
    assert state["successor_no"] == new
    assert state["supersession_reason_no"] == new
    assert _state(stage, new).get("superseded_flag", False) is False


def test_a_retired_node_cannot_be_retired_again(stage: SurfaceStage) -> None:
    """둘째 — 이미 물러난 X는 node_not_current 하나다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    first = _open(stage, "다시 정한 결정", CONCEPT, generation)
    assert _commit(stage, first, generation, old)["ok"]
    second = _open(stage, "또 다시 정한 결정", CONCEPT, generation)

    answer = _commit(stage, second, generation, old)

    _refused_with(answer, REASON_NODE_NOT_CURRENT, old)
    assert len(answer["rejection"]["faults"]) == 1
    assert _state(stage, old)["successor_no"] == first
    with _as(SESSION):
        assert stage.write.commit_draft({"draft_no": second, "parent_no": generation})["ok"]


def test_another_stage_is_refused(stage: SurfaceStage) -> None:
    """셋째 — 새 node의 stage가 X와 다르다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    concept = stage.number_of("다른 자리 컨셉", CONCEPT, generation)
    new = _open(stage, "구조로 다시 쓴 것", STRUCTURE, concept)

    fault = _refused_with(_commit(stage, new, concept, old), REASON_STAGE_DIFFERS, old)

    assert fault["actual"] == CONCEPT
    _untouched_and_recommittable(stage, old, new, concept)


def test_a_node_with_a_child_is_refused(stage: SurfaceStage) -> None:
    """넷째 — X 아래 이미 다음 층이 섰다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    stage.number_of("그 아래 구조", STRUCTURE, old)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    fault = _refused_with(_commit(stage, new, generation, old), REASON_HAS_CHILDREN, old)

    assert fault["actual"] == 1
    _untouched_and_recommittable(stage, old, new, generation)


def test_an_unattributed_commit_is_refused(stage: SurfaceStage) -> None:
    """다섯째 — 이 확정의 호출자를 모르면 같은 세션을 증명할 수 없다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    answer = _commit(stage, new, generation, old, caller=None)

    _refused_with(answer, REASON_CALLER_UNKNOWN, old)
    _untouched_and_recommittable(stage, old, new, generation)


def test_another_session_is_refused(stage: SurfaceStage) -> None:
    """여섯째 — 다른 세션이 쓴 node는 이 길로 물릴 수 없다."""
    generation = stage.generation()
    old = _write_old(stage, generation, caller=OTHER_SESSION)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    _refused_with(_commit(stage, new, generation, old), REASON_NOT_SAME_SESSION, old)
    _untouched_and_recommittable(stage, old, new, generation)


def test_a_node_older_than_an_hour_is_refused(stage: SurfaceStage) -> None:
    """일곱째 — 확정된 지 한 시간을 넘었다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    stage.advance(RECENT_OWN_SUPERSEDE_SECONDS)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    fault = _refused_with(_commit(stage, new, generation, old), REASON_PAST_RECENT_WINDOW, old)

    assert fault["actual"] > RECENT_OWN_SUPERSEDE_SECONDS
    _untouched_and_recommittable(stage, old, new, generation)


def test_an_uncited_node_is_refused(stage: SurfaceStage) -> None:
    """여덟째 — 새 node가 X를 인용하지 않았다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    answer = _commit(stage, new, generation, old, cite=False)

    _refused_with(answer, REASON_CITATION_ABSENT, old)
    _untouched_and_recommittable(stage, old, new, generation)


def test_a_draft_opened_before_the_node_is_refused(stage: SurfaceStage) -> None:
    """기존 대체의 순서 불변식 — 새 node의 번호가 X보다 커야 한다."""
    generation = stage.generation()
    new = _open(stage, "먼저 연 초안", CONCEPT, generation)
    old = _write_old(stage, generation)

    fault = _refused_with(
        _commit(stage, new, generation, old), REASON_SUCCESSOR_NOT_NEWER, old
    )

    assert fault["expected"] == {"min": old + 1}
    _untouched_and_recommittable(stage, old, new, generation)


def test_without_the_argument_the_commit_is_unchanged(stage: SurfaceStage) -> None:
    """아홉째 — 인자가 없으면 인용만 눕고 아무것도 물러나지 않는다."""
    generation = stage.generation()
    old = _write_old(stage, generation)
    new = _open(stage, "다시 정한 결정", CONCEPT, generation)

    with _as(SESSION):
        committed = stage.write.commit_draft(
            {"draft_no": new, "parent_no": generation, "cited_nos": [old]}
        )

    assert committed["ok"], committed
    assert "superseded_no" not in committed["result"]
    # 명시 인용 뒤에 concept 명세의 주어 인용이 선다.
    assert committed["result"]["cited_nos"] == [old, stage.subject_noun()]
    assert _state(stage, old).get("superseded_flag", False) is False
    assert _found(stage, old)
