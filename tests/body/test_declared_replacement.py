"""밝힌 대체의 판정 잎 — 공개 함수를 명시 인자로 민다."""

from __future__ import annotations

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    STRUCTURE_ID,
)
from lncontext.body.declared_replacement import (
    ReplacedFacts,
    ReplacingCommit,
    as_replacement_reason_refusal,
    declared_replacement_refusals,
    replaced_sibling_refusal,
)
from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_REPLACED_NOT_CURRENT,
    REASON_REPLACED_NOT_SIBLING,
    REASON_REPLACEMENT_MISMATCH,
    REASON_REPLACEMENT_NOT_RETIRED,
    REASON_REPLACEMENT_PATHS_BOTH,
    REASON_REPLACEMENT_UNDECLARED,
    REFUSAL_EXPLANATION_KEY,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_START_OVER,
    TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
)

SIBLING = ReplacedFacts(node_no=7, is_current=True, parent_no=3, stage_tag=BEHAVIOUR_ID)


def _tags(refusals: tuple[Refusal, ...]) -> list[object]:
    return [one.values.get("reason_tag") for one in refusals]


def test_a_current_sibling_on_the_stage_passes_the_draft() -> None:
    assert replaced_sibling_refusal(SIBLING, 3, BEHAVIOUR_ID) is None


def test_a_node_elsewhere_or_gone_is_not_a_sibling() -> None:
    elsewhere = replaced_sibling_refusal(SIBLING, 4, BEHAVIOUR_ID)
    gone = replaced_sibling_refusal(ReplacedFacts(node_no=7, is_current=False), 3, BEHAVIOUR_ID)

    assert elsewhere is not None and gone is not None
    assert elsewhere.code == REFUSAL_FIX_ARGUMENT
    assert elsewhere.values["argument_name"] == "replaces_no"
    assert elsewhere.values["expected"] == {"parent_no": 3, "stage_name": BEHAVIOUR_ID}
    assert gone.values["reason_tag"] == REASON_REPLACED_NOT_SIBLING
    # 물러난 대상은 자리가 없으니 넣을 것을 말로 싣는다.
    assert gone.values["expected"] == "a current child of parent_no on this stage"


def test_an_undeclared_commit_passes_unless_it_brings_a_reason() -> None:
    assert declared_replacement_refusals(None, ReplacingCommit(3, BEHAVIOUR_ID)) == ()
    refused = declared_replacement_refusals(
        None, ReplacingCommit(3, BEHAVIOUR_ID, replacement_reason_no=9)
    )
    assert _tags(refused) == [REASON_REPLACEMENT_UNDECLARED]


def test_a_declared_node_that_left_starts_over_and_says_nothing_else() -> None:
    refused = declared_replacement_refusals(
        ReplacedFacts(node_no=7, is_current=False), ReplacingCommit(4, STRUCTURE_ID)
    )
    assert [one.code for one in refused] == [REFUSAL_START_OVER]
    assert refused[0].values == {"reason_tag": REASON_REPLACED_NOT_CURRENT, "node_no": 7}


def test_each_path_rule_has_its_reason() -> None:
    def judged(**paths: int) -> list[object]:
        return _tags(declared_replacement_refusals(SIBLING, ReplacingCommit(3, BEHAVIOUR_ID, **paths)))

    assert judged() == [REASON_REPLACEMENT_NOT_RETIRED]
    assert judged(supersedes_own_recent_no=7, replacement_reason_no=9) == [
        REASON_REPLACEMENT_PATHS_BOTH
    ]
    assert judged(supersedes_own_recent_no=8) == [REASON_REPLACEMENT_MISMATCH]
    assert judged(supersedes_own_recent_no=7) == []
    assert judged(replacement_reason_no=9) == []


def test_a_moved_parent_or_stage_points_at_the_declared_place() -> None:
    refused = declared_replacement_refusals(
        SIBLING, ReplacingCommit(4, STRUCTURE_ID, replacement_reason_no=9)
    )
    assert [one.values["argument_name"] for one in refused] == ["parent_no", "stage_name"]
    assert all(one.values["reason_tag"] == REASON_REPLACED_NOT_SIBLING for one in refused)


def test_a_supersede_reason_refusal_is_renamed_and_loses_its_explanation() -> None:
    original = Refusal(
        case="successor_not_after_reason",
        values={
            "argument_name": "leaf_no",
            "node_no": 12,
            "reason_no": 9,
            "requirements": {"stage_tag": None, "parent_no": None},
            REFUSAL_EXPLANATION_KEY: "an explanation",
        },
        issuing_tool=TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
    )

    renamed = as_replacement_reason_refusal(original)

    # 다시 짓는 자리는 원래의 경우를 명시해 넘긴다.
    assert renamed.case == "successor_not_after_reason"

    assert renamed.issuing_tool is None
    assert renamed.values == {
        "argument_name": "replacement_reason_no",
        "node_no": 12,
        "reason_no": 9,
    }
