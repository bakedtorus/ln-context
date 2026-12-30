"""응답 기본값의 생략과 예외 상태의 보존."""

from typing import Optional

import pytest

from lncontext.body.companion_citation import CompanionCitation, CITED
from lncontext.body.companion_state import CompanionState
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.pinpoint_entry import ABSENT, DELETED, PRESENT, PinpointEntry
from lncontext.body.pinpoint_report import PinpointReport
from lncontext.render.section_quotation import SectionQuotation
from lncontextservice.surface.response_wire import (
    citation_dict,
    companion_dict,
    pinpoint_dict,
)


@pytest.mark.parametrize("body", ["", "한글 e\u0301 🐈\n본문"])
def test_whole_body_and_citation_omit_only_redundant_lengths(body: str) -> None:
    quotation = SectionQuotation.quoted(body, len(body))
    item = companion_dict(ItemCompanion(1, "summary", quotation))
    citation = citation_dict(CompanionCitation(1, 3, CITED, quotation))
    for answer, text_key in ((item, "body_text"), (citation, "text")):
        assert answer.get(text_key, "") == body
        assert answer["body_state"] == "whole"
        assert "body_chars_shown" not in answer
        assert "body_chars_total" not in answer
    assert citation["cited_revision_ordinal"] == 3


@pytest.mark.parametrize(
    "quotation",
    [
        SectionQuotation.quoted("앞", 10),
        SectionQuotation.beyond_budget(),
        SectionQuotation.shown_this_lifetime(3),
        SectionQuotation.shown_in_this_response(10, 3, 7),
        SectionQuotation.silent(),
    ],
)
def test_nonwhole_body_keeps_reason_lengths_and_coordinates(
    quotation: SectionQuotation,
) -> None:
    item = companion_dict(ItemCompanion(1, "summary", quotation))
    assert item.get("body_state", "") == quotation.state()
    assert item["body_chars_shown"] == quotation.chars_shown()
    # 미상 길이는 키째 빠지고 0으로 서지 않는다.
    assert item.get("body_chars_total") == quotation.chars_total()
    assert ("body_chars_total" in item) == (quotation.chars_total() is not None)
    assert item.get("revision_ordinal") == quotation.revision_ordinal()
    assert item.get("body_carrier_no") == quotation.carrier_no()


def test_partial_citation_still_identifies_truncation() -> None:
    answer = citation_dict(
        CompanionCitation(1, 3, CITED, SectionQuotation.quoted("앞", 10))
    )
    assert answer["text"] == "앞"
    assert answer["body_state"] == "prefix"
    assert answer["partial_flag"] is True
    assert (answer["body_chars_shown"], answer["body_chars_total"]) == (1, 10)
    assert answer["cited_revision_ordinal"] == 3


@pytest.mark.parametrize(
    "outer,inner", [(None, None), (0, 0), (7, 7), (0, 7), (7, 0), (7, None), (None, 0)]
)
def test_parent_default_round_trips_even_with_zero_and_null(
    outer: Optional[int], inner: Optional[int],
) -> None:
    item = companion_dict(
        ItemCompanion(
            1, "summary", SectionQuotation.quoted("body", 4),
            current_parent=outer, state=CompanionState(0, inner),
        )
    )
    state = item["node_state"]
    restored_parent = state.get("current_parent_no", item.get("current_parent_no"))
    assert restored_parent == inner
    assert state["born_parent_no"] == 0
    assert ("current_parent_no" in state) == (outer != inner)


def test_state_defaults_are_omitted_but_active_facts_survive() -> None:
    base = ItemCompanion(1, "summary", SectionQuotation.quoted("body", 4), current_parent=0)
    defaults = companion_dict(base.with_state(CompanionState(0, 0)))["node_state"]
    assert defaults == {"born_parent_no": 0, "revision_count": 1}
    active = companion_dict(base.with_state(CompanionState(
        born_parent=7, current_parent=0, migration_ground=(2, 3),
        successor_no=9, supersession_knot=8, revision_count=2,
        latest_captured_at=0, latest_knot_ref=0, disposition="changed",
        complements=(4, 5),
    )))["node_state"]
    assert active == {
        "born_parent_no": 7, "migrated_flag": True,
        "migration_reason_nos": [2, 3], "superseded_flag": True,
        "successor_no": 9, "supersession_reason_no": 8, "revised_flag": True,
        "revision_count": 2, "latest_captured_time": "1970-01-01T00:00:00+00:00",
        "latest_reason_no": 0, "verdict_tag": "changed", "complements": [4, 5],
    }


def test_query_counts_preserve_duplicates_absence_and_zero_aggregates() -> None:
    item = ItemCompanion(0, "root", SectionQuotation.quoted("body", 4))
    normal = pinpoint_dict(PinpointReport((PinpointEntry(0, PRESENT, item),), 1, 0))
    assert "folded_count" not in normal
    assert "asked_count" not in normal["entries"][0]
    assert normal["asked_count"] == normal["current_count"] == 1
    assert normal["deleted_count"] == normal["absent_count"] == 0
    assert normal["node_nos"] == [0]
    mixed = pinpoint_dict(PinpointReport((
        PinpointEntry(0, PRESENT, item, asked_times=2),
        PinpointEntry(2, DELETED, next_tool="get_changelog_of_node"),
        PinpointEntry(3, ABSENT, absence_state="never_issued"),
    ), 4, 1))
    assert mixed["asked_count"] == 4 and mixed["folded_count"] == 1
    assert mixed["entries"][0]["asked_count"] == 2
    assert mixed["entries"][0]["folded_flag"] is True
    assert mixed["entries"][1]["next_tool"] == "get_changelog_of_node"
    assert mixed["entries"][2]["absence_state"] == "never_issued"
    assert (mixed["current_count"], mixed["deleted_count"], mixed["absent_count"]) == (1, 1, 1)
