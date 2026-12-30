"""반성을 읽으면 그것이 선 컨셉과 설계가 함께 온다."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Tuple

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STOREHOUSE,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.body import reflection_axis
from lncontext.body.reflection_axis import AXIS_CHARS_CAP, AxisCarriage, ReflectionAxis
from lncontext.body.reviewer_upstream import reviewer_upstream
from lncontext.body.stage_work import StageWork
from lncontext.body.upstream_reading import UpstreamReading
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.tool_catalog import build_catalog

BODIES = {
    CONCEPT: "컨셉의 본문 달팽이", STRUCTURE: "구조의 본문 고슴도치", BEHAVIOUR: "동작의 본문 두루미",
    REFLECTION: "반성의 본문 오소리",
}


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _chain(stage: SurfaceStage, tail: str = "", length: int = 0) -> Dict[str, int]:
    """세대 → 컨셉 → … → 반성. 본문 앞에 stage 의 글이 서고 *length* 만큼 늘린다."""

    def body(tag: str) -> str:
        return f"{BODIES[tag]}{tail} " + "가" * length

    found: Dict[str, int] = {}
    found[CONCEPT] = stage.number_of(f"컨셉{tail}", CONCEPT, body=body(CONCEPT))
    found[STRUCTURE] = stage.number_of(f"구조{tail}", STRUCTURE, found[CONCEPT], body=body(STRUCTURE))
    found[BEHAVIOUR] = stage.number_of(f"동작{tail}", BEHAVIOUR, found[STRUCTURE], body=body(BEHAVIOUR))
    found[IMPLEMENTATION] = stage.number_of(f"구현{tail}", IMPLEMENTATION, found[BEHAVIOUR])
    found[INTEGRATION] = stage.number_of(f"시험{tail}", INTEGRATION, found[IMPLEMENTATION])
    found[REFLECTION] = stage.number_of(f"반성{tail}", REFLECTION, found[INTEGRATION], body=f"{BODIES[REFLECTION]}{tail}")
    return found


def _axis(chain: Mapping[str, int]) -> List[int]:
    return [chain[CONCEPT], chain[STRUCTURE], chain[BEHAVIOUR]]


def _nos(indexes: Any) -> List[int]:
    return [int(one.rstrip("ovfclt")) for one in indexes]


def _read(stage: SurfaceStage, *node_nos: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    answer = stage.read.get_nodes({"node_nos": list(node_nos)})
    assert answer["ok"], answer
    return answer["result"], {one["kind_tag"]: one for one in answer.get("notices", [])}


def test_reading_a_reflection_brings_the_decision_and_the_designs_from_the_concept_down(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    result, notices = _read(stage, chain[REFLECTION])
    [one] = result["reflection_axes"]
    assert one["node_no"] == chain[REFLECTION] and _nos(one["axis_nos"]) == _axis(chain)
    assert [row["node_no"] for row in result["axis_nodes"]] == _axis(chain)
    for row, tag in zip(result["axis_nodes"], (CONCEPT, STRUCTURE, BEHAVIOUR)):
        assert row["body_text"].startswith(BODIES[tag]) and (row["body_state"], row["stage_tag"]) == ("whole", tag)
    assert result["entries"][0]["item"]["body_text"] == BODIES[REFLECTION]
    assert "reflection_axis_first" not in notices


def test_the_axis_is_the_reviewer_s_axis_and_no_citation(stage: SurfaceStage) -> None:
    other = _chain(stage, " 다른")
    chain = _chain(stage)
    cited = stage.number_of("인용한 동작", BEHAVIOUR, chain[STRUCTURE], cited=[other[BEHAVIOUR]])
    below = stage.number_of("시험", INTEGRATION, stage.number_of("구현", IMPLEMENTATION, cited))
    reflection = stage.number_of("반성", REFLECTION, below)
    ctx = stage.assembly._read_ctx
    reading = UpstreamReading(ctx)
    expected = reviewer_upstream(below, reading.material(), StageWork(ctx.process_definition()).first_work_stage())
    assert expected is not None and other[BEHAVIOUR] in expected.cited
    axis = ReflectionAxis(ctx).of(reflection)
    assert axis is not None and tuple(reversed(axis)) == expected.axis
    assert other[BEHAVIOUR] not in axis


def test_a_body_already_shown_in_this_context_is_not_sent_again(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    _read(stage, chain[REFLECTION])
    second = stage.number_of("둘째 반성", REFLECTION, chain[INTEGRATION], body="둘째 반성의 본문")
    result, _ = _read(stage, second)
    assert "axis_nodes" not in result
    assert _nos(result["reflection_axes"][0]["axis_nos"]) == _axis(chain)
    assert result["entries"][0]["item"]["body_text"] == "둘째 반성의 본문"


def test_a_new_context_gets_the_axis_again(stage: SurfaceStage) -> None:
    """컴팩션 뒤 — 자기가 쓴 설계를 잊은 문맥이 바로 이 자리다. 쓴 문맥은 그 본문을 이미 쥐고 있어 번호만 받는다."""
    chain = _chain(stage)
    written, _ = _read(stage, chain[REFLECTION])
    assert "axis_nodes" not in written and _nos(written["reflection_axes"][0]["axis_nos"]) == _axis(chain)
    CompactionMark.beside(str(stage.assembly.database_path())).stamp(9_999_999_999.0)
    result, notices = _read(stage, chain[REFLECTION])
    assert "context_epoch_cleared" in notices
    assert [row["node_no"] for row in result["axis_nodes"]] == _axis(chain)


def test_a_node_asked_beside_the_reflection_is_not_sent_twice(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    for asked in ([chain[BEHAVIOUR], chain[REFLECTION]], [chain[REFLECTION], chain[BEHAVIOUR]]):
        stage.new_reading_context()
        result, _ = _read(stage, *asked)
        assert str(result).count(BODIES[BEHAVIOUR]) == 1


def test_only_the_first_chain_passes_the_cap_and_the_later_one_waits(stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = _chain(stage, " 하나", 400), _chain(stage, " 둘", 400)
    monkeypatch.setattr(reflection_axis, "AXIS_CHARS_CAP", 600)
    stage.new_reading_context()
    result, notices = _read(stage, first[REFLECTION], second[REFLECTION])
    assert [one["node_no"] for one in result["reflection_axes"]] == [first[REFLECTION]]
    waiting = result["entries"][1]["item"]
    assert waiting["body_state"] == "axis_first" and "body_text" not in waiting
    assert waiting["summary_text"] == "반성 둘" and waiting["current_parent_no"] == second[INTEGRATION]
    assert notices["reflection_axis_first"] == {
        "kind_tag": "reflection_axis_first", "node_nos": [second[REFLECTION]], "next_tool": "get_nodes",
    }
    alone, _ = _read(stage, second[REFLECTION])
    assert _nos(alone["reflection_axes"][0]["axis_nos"]) == _axis(second)
    assert alone["entries"][0]["item"]["body_text"].startswith(BODIES[REFLECTION])


def test_the_axis_stands_outside_the_quote_budget_and_is_not_cut(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 850)
    stage.new_reading_context()
    result, _ = _read(stage, chain[REFLECTION])
    assert all(row["body_state"] == "whole" and len(row["body_text"]) > 850 for row in result["axis_nodes"])
    assert result["entries"][0]["item"]["body_state"] == "whole"
    assert AXIS_CHARS_CAP > 3 * 900


def test_a_past_revision_of_a_reflection_comes_with_its_axis(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    answer = stage.read.get_node_revision({"node_no": chain[REFLECTION], "revision_ordinal": 1})["result"]
    assert answer["body_text"] == BODIES[REFLECTION]
    assert [row["node_no"] for row in answer["axis_nodes"]] == _axis(chain)
    other = stage.read.get_node_revision({"node_no": chain[BEHAVIOUR], "revision_ordinal": 1})["result"]
    assert "reflection_axes" not in other and "axis_nodes" not in other


def test_a_search_finds_a_reflection_by_its_summary_and_reads_it_after_its_axis(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()

    def found() -> Tuple[Dict[str, Any], Dict[str, Any]]:
        result = stage.read.retrieve_nodes({"query_text": BODIES[REFLECTION], "stage_names": [REFLECTION]})["result"]
        [hit] = [one for one in result["similar_nodes"] if one["node_no"] == chain[REFLECTION]]
        return hit, {one["kind_tag"]: one for one in result.get("notices", [])}

    hit, notices = found()
    assert hit["body_state"] == "axis_first" and hit["summary_text"] == "반성" and "body_text" not in hit
    assert notices["reflection_axis_first"]["node_nos"] == [chain[REFLECTION]]
    assert notices["reflection_axis_first"]["next_tool"] == "get_nodes"
    stage.read.retrieve_nodes({"query_text": "본문", "stage_names": [CONCEPT, STRUCTURE, BEHAVIOUR]})
    hit, notices = found()
    assert hit["body_text"] == BODIES[REFLECTION] and "reflection_axis_first" not in notices


def test_a_citation_of_a_reflection_carries_its_summary_alone(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    cites = stage.number_of("그 반성을 이어받은 동작", BEHAVIOUR, chain[STRUCTURE], cited=[chain[REFLECTION]])
    stage.new_reading_context()
    result, _ = _read(stage, cites)
    [citation] = result["entries"][0]["item"]["citations"]
    assert citation == {"cited_no": chain[REFLECTION], "summary_text": "반성", "stage_tag": REFLECTION}
    assert BODIES[REFLECTION] not in str(result)


def test_a_closing_of_a_chain_without_decisions_is_read_as_before(stage: SurfaceStage) -> None:
    idea = stage.number_of("생각", STOREHOUSE, ROOT_NODE_NO)
    closing = stage.number_of("생각을 살핀 글", f"{STOREHOUSE}_reflection", idea, body="살핀 글의 본문")
    stage.new_reading_context()
    result, _ = _read(stage, closing)
    assert "reflection_axes" not in result and result["entries"][0]["item"]["body_text"] == "살핀 글의 본문"


def test_a_place_that_knows_no_axis_gives_no_body_of_a_reflection(stage: SurfaceStage) -> None:
    """조립이 축을 나르는 자리를 받지 못하면 본문을 미룬다 — 새 읽기 자리가 반성만 내보내는 길이 없다."""
    chain = _chain(stage)
    companion = stage.assembly._parts.companion
    from lncontext.verbatim.quotation_budget import QuotationBudget

    dressed = companion.assemble_light(chain[REFLECTION], QuotationBudget(per_quote=4000, total=10000))
    assert dressed.text() == "" and dressed.body.state() == "axis_first" and dressed.gist == "반성"
    assert AxisCarriage(stage.assembly._parts.read_ctx, gives=False).admits(chain[REFLECTION]) is False


# ------------------------------------------------------------------ 게이트

_AXIS_MARKS = tuple(BODIES[tag] for tag in (CONCEPT, STRUCTURE, BEHAVIOUR))


def _calls(chain: Mapping[str, int]) -> Dict[str, Callable[[Mapping[str, Any]], Mapping[str, Any]]]:
    """읽기 문마다 반성에 닿는 인자 — 카탈로그에 새 읽기 문이 서면 이 표에 없어 시험이 떨어진다."""
    number = chain[REFLECTION]
    return {
        "retrieve_nodes": lambda _: {"query_text": BODIES[REFLECTION]},
        "get_nodes": lambda _: {"node_nos": [number]},
        "get_changelog_of_node": lambda _: {"node_no": number},
        "get_node_revision": lambda _: {"node_no": number, "revision_ordinal": 1},
        "get_subtree": lambda _: {"subtree_root_no": ROOT_NODE_NO},
        "get_unresolved_leaves": lambda _: {},
        "get_waiting_work": lambda _: {},
        "get_links_around_nodes": lambda _: {"seed_nos": [number], "radius_max": 2},
        "get_changelog_during_period": lambda _: {},
        "get_upstream_report": lambda _: {"node_no": number},
        "get_work_chain_omitting_bodies_in_context": lambda _: {"node_nos": [number]},
    }


# 반성의 글이 닿지 않는 읽기 문 — 다른 프로젝트 사이의 메시지와 복구 병합의 자료다.
_NOT_A_READING_OF_THE_STORE = {
    "get_project_messages", "get_unread_project_messages", "wait_for_project_message",
    "get_recovery_merge", "get_recovery_origin",
}


def test_no_reading_door_gives_a_reflection_s_body_without_its_axis(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    specs = {spec.name: spec for spec in build_catalog(stage.assembly)}
    reading = {name for name, spec in specs.items() if name.startswith(("get_", "retrieve_", "wait_"))}
    calls = _calls(chain)
    assert reading == set(calls) | _NOT_A_READING_OF_THE_STORE
    for name, arguments in calls.items():
        stage.new_reading_context()
        answer = specs[name].call(arguments({}))
        assert answer["ok"], (name, answer)
        said = str(answer)
        if BODIES[REFLECTION] in said:
            assert all(mark in said for mark in _AXIS_MARKS), name
