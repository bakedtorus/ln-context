"""공통 문맥은 원문으로 복원되고 생략된 기본값은 예외를 숨기지 않는다."""

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Iterator

import pytest

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.card_member import CardMember
from lncontext.body.corpus_reading import CorpusReading
from lncontext.body.hierarchy_row import HierarchyRow
from lncontext.body.history_event import HistoryEvent, MIGRATION, REVISION
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.pinpoint_entry import ABSENT, PRESENT, PinpointEntry
from lncontext.body.pinpoint_report import PinpointReport
from lncontext.body.overview_card import OverviewCard
from lncontext.body.body_assembly import build_body_context
from lncontext.body.recall_report import RecallReport
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.todo_entry import TodoEntry
from lncontext.body.todo_report import TodoReport
from lncontext.render.section_quotation import SectionQuotation
from lncontextservice.surface.response_wire import (
    companion_dict, confrontation_dict, hierarchy_row_dict, history_event_dict,
    pinpoint_dict, recall_dict, todo_dict, todo_entry_dict,
)
from lncontextservice.surface.write_shapes import (
    COMMIT_DRAFT_SHAPE, COMMIT_DRAFT_AS_VERDICT_SHAPE,
    draft_text_shapes,
    registration_doors,
)


@pytest.fixture()
def levels(tmp_path: Path) -> Iterator[ReliabilityLevels]:
    """빈 기본 저장소의 신뢰 수준 조회 — 이 시험의 번호들은 저장소에 없다."""
    ctx = build_body_context(str(tmp_path / "store.sqlite3"))
    try:
        yield ReliabilityLevels(ctx)
    finally:
        ctx.close()


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


@pytest.mark.parametrize("contexts,shared", [
    ([], False),
    ([("long context " * 10,)], False),
    ([(), ()], False),
    ([("a",), ("a",)], False),  # sharing costs more than it saves
    ([("alpha",), ("beta",)], False),
    ([("prefix " * 20,), ()], False),
    ([("prefix " * 20,), ("prefix " * 20,)], True),
    ([("prefix " * 20,), ("prefix " * 20, "suffix")], True),
    ([("prefix " * 20, "left"), ("prefix " * 20, "right")], True),
    ([("prefix " * 20, "inner", "left"), ("prefix " * 20, "inner", "right")], True),
])
def test_ancestor_context_round_trip(contexts: list[tuple[str, ...]], shared: bool, levels: ReliabilityLevels) -> None:
    entries = tuple(TodoEntry(i, "leaf", "concept", "open", context) for i, context in enumerate(contexts))
    report = TodoReport(entries, (), "boundary", surveyed=len(entries), origin_no=0, derived_state_table_repaired=False)
    original = [todo_entry_dict(entry, levels) for entry in entries]
    answer = todo_dict(report, levels)
    assert ("shared_ancestor_summary_texts" in answer) == shared
    restored = deepcopy(answer["entries"])
    for row in restored:
        row["ancestor_summary_texts"] = answer.get("shared_ancestor_summary_texts", []) + row["ancestor_summary_texts"]
    assert restored == original
    assert [todo_entry_dict(entry, levels) for entry in entries] == original
    baseline = {**answer, "entries": original}
    baseline.pop("shared_ancestor_summary_texts", None)
    assert _size(answer) <= _size(baseline)
    assert answer["unknown_count"] == 0
    assert answer["origin_no"] == 0
    assert answer["derived_state_table_repaired_flag"] is False


def _item(number: int, parent: int | None, text: str) -> ItemCompanion:
    return ItemCompanion(number, "leaf", SectionQuotation.quoted("body", 4), current_parent=parent, parent_gist=text)


@pytest.mark.parametrize("parents,texts,shared", [
    ([0, 0], ["parent " * 20] * 2, True),
    ([7, 7, 9], ["parent " * 20] * 3, True),
    ([7], ["parent " * 20], False),
    ([7, 8], ["parent " * 20] * 2, False),
    ([None, None], ["parent " * 20] * 2, False),
    ([7, 7], ["one", "two"], False),
    ([7, 7], ["parent " * 20, ""], False),
    ([12345678901234567890] * 2, ["x"] * 2, False),
])
def test_parent_context_round_trip(parents: list[int | None], texts: list[str], shared: bool) -> None:
    items = [_item(i, parent, text) for i, (parent, text) in enumerate(zip(parents, texts))]
    original = [companion_dict(item) for item in items]
    report = PinpointReport(tuple(PinpointEntry(i, PRESENT, item) for i, item in enumerate(items)) + (PinpointEntry(99, ABSENT, absence_state="never_issued"),), len(items) + 1, 0)
    answer = pinpoint_dict(report)
    assert ("parent_summaries_by_no" in answer) == shared
    restored = deepcopy([entry["item"] for entry in answer["entries"] if "item" in entry])
    for row in restored:
        key = str(row.get("current_parent_no"))
        if "parent_summary_text" not in row and key in answer.get("parent_summaries_by_no", {}):
            row["parent_summary_text"] = answer["parent_summaries_by_no"][key]
    assert restored == original
    assert [companion_dict(item) for item in items] == original
    assert answer["entries"][-1]["absence_state"] == "never_issued"


def test_confrontation_keeps_hidden_hits_hidden_and_shares_only_delivered_text(levels: ReliabilityLevels) -> None:
    items = {i: _item(i, 0, "common parent " * 10) for i in range(3)}
    hits = tuple(ConfrontationHit(i, "leaf", "body", "concept", 0, "vector") for i in items)
    result = ConfrontationResult(hits, 3, boundary={"population": 3})
    answer = confrontation_dict(result, items, levels, already=(2,))
    assert [row["node_no"] for row in answer["similar_nodes"]] == [0, 1]
    # 출구를 지나지 않은 히트는 상태가 없어 번호만 나간다.
    assert answer["already_shown_nos"] == ["2"]
    assert answer["parent_summaries_by_no"] == {"0": "common parent " * 10}
    assert all("parent_summary_text" not in row for row in answer["similar_nodes"])


def test_recall_shares_context_across_body_and_card_without_changing_members(levels: ReliabilityLevels) -> None:
    parent_text = "shared parent " * 20
    hits = tuple(ConfrontationHit(i, "leaf", "body", "concept", 0, "vector") for i in range(2))
    card = OverviewCard(0, parent_text, (CardMember(1, "card leaf"),))
    answer = recall_dict(RecallReport(
        CorpusReading(hits, population=2), (_item(0, 0, parent_text),), cards=(card,),
    ), levels)
    assert answer["node_nos"] == [0, 1]
    assert answer["parent_summaries_by_no"] == {"0": parent_text}
    assert answer["similar_nodes"][0]["current_parent_no"] == 0
    assert answer["nodes_by_parent"] == [{"parent_no": 0, "members": [{"node_no": 1, "summary_text": "card leaf"}]}]
    assert "parent_summary_text" not in answer["similar_nodes"][0]


def test_history_defaults_preserve_root_reasons_and_validation_failures() -> None:
    assert history_event_dict(HistoryEvent(REVISION, 0, ordinal=1, verb="add")) == {
        "kind_tag": "revision", "at_time": "1970-01-01T00:00:00+00:00",
        "revision_ordinal": 1, "verb_tag": "add",
    }
    for reason in ("moving to root", "", None):
        event = HistoryEvent(MIGRATION, 0, old_parent=7, new_parent=0, cause="relocation", reason=reason)
        answer = history_event_dict(event)
        assert answer["new_parent_no"] == 0
        assert answer.get("reason_text") == reason
        assert answer.get("validation_bypassed_flag", False) == event.validation_bypassed()
    migrated = history_event_dict(HistoryEvent(MIGRATION, 0, old_parent=0, new_parent=7, cause="supersession", ground=(0, 8)))
    assert migrated["migration_reason_nos"] == [0, 8]
    assert migrated["old_parent_no"] == 0


def test_hierarchy_defaults_keep_unknown_truncation_anomalies_and_zero(levels: ReliabilityLevels) -> None:
    basic = hierarchy_row_dict(HierarchyRow(0, "", "concept", "open", False, None, 0, False, None, 0), levels)
    assert basic == {"node_no": 0, "summary_text": "", "stage_tag": "concept", "state_tag": "open", "depth": 0, "child_verdict_count": 0}
    exceptional = hierarchy_row_dict(HierarchyRow(1, "leaf", "concept", "unknown", True, 0, 0, True, 2, 2, "depth", ("missing_parent",)), levels)
    assert exceptional["state_tag"] == "unknown"
    assert exceptional["truncated_by_tag"] == "depth"
    assert exceptional["anomalies"] == ["missing_parent"]
    assert exceptional["current_parent_no"] == 0
    assert all(exceptional[key] is True for key in ("migrated_flag", "review_needed_flag", "unresolved_leaf_flag"))


def test_commit_doors_still_carry_the_entire_live_call_contract() -> None:
    drafted = draft_text_shapes(900)
    shapes = (COMMIT_DRAFT_SHAPE, drafted.modify_and_commit_draft, COMMIT_DRAFT_AS_VERDICT_SHAPE,
              drafted.modify_and_commit_draft_as_verdict)
    for door, shape in zip(registration_doors(100, 0).values(), shapes):
        assert "tool" not in door
        assert door["arguments"] == {"draft_no": 100, "parent_no": 0}
        assert set(door["arguments"]) | set(door.get("required_argument_names", [])) == set(shape.required_names())
        assert door["optional_argument_names"] == list(shape.optional_names())
