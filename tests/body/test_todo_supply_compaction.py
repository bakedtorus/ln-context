"""주입 지도의 짧은 표현에서도 조상 경로·표식·생략 번호가 복원된다."""

import re

from write_stage import CONCEPT, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    STRUCTURE_ID,
)
from lncontext.body.todo_entry import TodoEntry
from lncontext.body.todo_map import TodoMap
from lncontext.body.tree_status import OPEN, UNKNOWN


def test_shared_context_preserves_distinct_suffixes_and_marks() -> None:
    shared = "세대의 공통 맥락 " * 12
    entries = [
        TodoEntry(i, f"leaf {i}", STRUCTURE, UNKNOWN if i == 2 else OPEN,
                  (shared, f"branch {i}"), has_migrated=i == 3)
        for i in range(1, 9)
    ]
    block = TodoMap._section_block(STRUCTURE_ID, entries, 10000, True).text()
    assert block.count(shared) == 1
    assert len(block) < len("\n".join([STRUCTURE_ID, *(e.line() for e in entries)]))
    for entry in entries:
        row = next(row for row in block.splitlines() if row.startswith(f"[{entry.item_no}]"))
        suffix = row.split("context suffix: ", 1)[1].split(" · ", 1)[0]
        assert (shared, suffix) == entry.ancestor_gists
        assert ("unknown" in row) == entry.is_unknown()
        assert ("migrated" in row) == entry.has_migrated


def test_budget_does_not_drop_more_rows_to_pay_for_shared_header() -> None:
    from lncontext.render.bounded_lines import BoundedLines

    entries = [TodoEntry(i, "leaf", CONCEPT, OPEN, ("long context " * 8,))
               for i in range(1, 8)]
    for headed in (True, False):
        for budget in range(1, 1800, 13):
            lines = [entry.line() for entry in entries]
            original = (BoundedLines.headed(CONCEPT_ID, lines, budget) if headed
                        else BoundedLines.fitting([CONCEPT_ID, *lines], budget))
            compact = TodoMap._section_block(CONCEPT_ID, entries, budget, headed)
            assert len(compact.each()) >= len(original.each())
            if len(compact.each()) == len(original.each()):
                assert len(compact.text()) <= len(original.text())


def test_public_map_keeps_full_entries_and_exact_omission_numbers() -> None:
    from lncontext.body.number_ranges import unfolded

    stage = WriteStage()
    parent = stage.plant("공통 부모의 충분히 긴 설명 " * 5, CONCEPT)
    # 같은 stage 자식은 여덟까지다.
    numbers = [stage.plant(f"child {i}", STRUCTURE, parent) for i in range(8)]
    report = TodoMap(stage.ctx).build(max_chars=250, origin=stage.generation())
    shown = {int(value) for value in re.findall(r"^\[(\d+)\]", report.text(), re.M)}
    omitted = {value for notice in report.notices()
               for value in unfolded(notice.value("dropped_nos"))}
    assert shown and omitted
    assert shown.isdisjoint(omitted)
    assert shown | omitted == set(numbers)
    assert all(len(entry.ancestor_gists) == 2 for entry in report.entries())
    assert "shared context" in report.text()


def test_no_shared_path_and_single_row_keep_original_rendering() -> None:
    entries = [TodoEntry(1, "one", CONCEPT, OPEN, ("first",)),
               TodoEntry(2, "two", CONCEPT, OPEN, ("second",))]
    for selected in (entries, entries[:1]):
        assert TodoMap._section_block(CONCEPT_ID, selected, 10000, True).text() == (
            "\n".join([CONCEPT_ID, *(entry.line() for entry in selected)])
        )
