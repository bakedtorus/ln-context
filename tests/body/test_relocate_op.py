"""RelocateOp 공개 계약 — 아직 결론 나지 않은 가지의 이사.

과녁 넷: **생성 부모는 불변이고 현재 부모만 바뀐다**(이사는 출생을 고쳐 쓰지
않는다) · **서브트리가 통째로 따라온다**(간선을 안 건드리므로 저절로) · **닫힌
것은 못 옮긴다**(서브트리 매듭 0 — 자기 포함이라 매듭 자신도 이 문을 못 지난다) ·
**판도 색인도 안 건드린다**(내용이 안 바뀌었으므로 — 구조 변경은 이행 사건 열이
나르고 이력열람 1단계가 사유로 구별해 말한다).

★**옮기는 것은 «자리 = (부모, 층 태그)»다** · 아래 절): 태그를
함께 바꾸는 갈래의 과녁은 넷 — **전이 표가 새 태그로 판정된다**(이 갈래의 존재
이유) · **잎에만 선다**(자식 0 — 삭제의 «엄격 잎»과 다른 조건) · **재분류 판이
하나 서되 요지·본문은 그대로** · **이력에 두 줄**(이행 + 재분류).

★**사유는 두 갈래 모두 필수다**: 부모만 옮기는 이사도 «왜 여기가
아니라 저기인가»를 답해야 하고, 그 갈래에는 실릴 판이 없으므로 **이행 사건의
사유 칸**이 그것을 나른다. 태그까지 바꾸면 같은 사유가 재분류 판에도 실린다.
"""

from __future__ import annotations

import logging

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    IMPLEMENTATION,
    REFLECTION,
    STOREHOUSE,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    GENERATION_ID,
    IMPLEMENTATION_ID,
)
from lncontext.body.history_event import MIGRATION, REVISION
from lncontext.body.history_view import HistoryView
from lncontext.body.migration_event import (
    CAUSE_RELOCATION,
    CAUSE_SUPERSESSION,
    MigrationEvent,
)
from lncontext.body.relocate_op import RelocateOp
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.relocate_outcome import RelocateOutcome
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    ACTION_MOVE,
    EXPECTED_OUTSIDE_SUBTREE,
    REASON_SUBTREE_HAS_VERDICT,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_HANDLE_NODES_FIRST,
    REFUSAL_NOT_RECOVERABLE,
)


def _relocate(
    stage: WriteStage,
    item_no: int,
    body: str,
    new_parent: int,
    new_stage_tag: str = "",
    reason: str = "제자리를 찾았다",
) -> RelocateOutcome:
    return RelocateOp(
        item_no=item_no,
        current_body=body,
        new_parent_ref=new_parent,
        now=stage.tick(),
        actor="시험",
        new_stage_tag=new_stage_tag or None,
        reason=reason,
    ).apply(stage.ctx)


def test_an_open_leaf_moves_and_its_born_parent_does_not() -> None:
    # ★(생성·현재) 쌍에서 **생성은 사실이고 현재는 상태다** — 이사는
    # «어디서 태어났나»를 고쳐 쓰지 않는다.
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")

    outcome = _relocate(stage, design, "설계의 본문", there)

    assert (outcome.item_no, outcome.old_parent, outcome.new_parent) == (
        design,
        here,
        there,
    )
    assert outcome.moved_subtree == 0            # 잎이라 딸려 갈 것이 없다.
    pair = stage.ctx.edges().derivation_of(design)
    assert pair is not None
    assert pair.born_parent == here, "생성 부모는 불변(§2.2)"
    assert pair.current_parent == there
    assert pair.has_migrated()
    assert stage.ctx.edges().children_current(here) == ()


def test_the_whole_subtree_comes_along_and_the_answer_says_how_many() -> None:
    # 서브트리는 «옮기는» 것이 아니라 **따라오는** 것이다 — 현재-부모 축의
    # 간선을 하나도 안 건드리므로. 그 크기가 응답에 실려야 «잎 하나»와 «가지
    # 전체»가 구별된다.
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")
    child = stage.plant("동작", BEHAVIOUR, design)
    grandchild = stage.plant(IMPLEMENTATION_ID, IMPLEMENTATION, child)

    outcome = _relocate(stage, design, "설계의 본문", there)

    assert outcome.moved_subtree == 2
    edges = stage.ctx.edges()
    assert edges.ancestors_current(grandchild) == (
        child,
        design,
        there,
        stage.generation(),
        0,
    )
    # 딸린 것들의 파생 간선은 손대지 않았다 — 사건도 대상 하나에만 남는다.
    assert edges.migrations_of(child) == ()
    assert edges.derivation_of(child) is not None


def test_a_knot_anywhere_in_the_subtree_refuses_and_names_it() -> None:
    # 열린 것만 움직인다 — 아래에 닫힌 가지가 있으면 그 손자의 조상 사슬이
    # 따라 바뀌어 «어디서 닫혔고 어디로 이어졌나»가 흔들린다.
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")
    knot = stage.knot_under(design)

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, design, "설계의 본문", there)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_NOT_RECOVERABLE
    )
    assert refusal.values["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
    assert knot in refusal.values["verdict_node_nos"]
    assert refusal.values["node_no"] == design
    # 거절이면 아무것도 안 눕는다 — 부모는 그대로다.
    pair = stage.ctx.edges().derivation_of(design)
    assert pair is not None and pair.current_parent == here


def test_a_knot_itself_cannot_move_without_a_rule_of_its_own() -> None:
    """★매듭은 **구조가** 거절한다 — 자기가 자기 서브트리에 들어 있으므로.

    §3.4의 정리와 같은 결이다: 매듭 전용 규칙을 두지 않고도 «서브트리 매듭 0»
    하나가 «결론은 옮길 자리가 아니다»를 진다. 전용으로 두는 것은 문면뿐이다.
    """
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept, body="설계의 본문")
    knot = stage.knot_under(design)
    current = stage.ctx.projection().current_of(knot)
    assert current is not None
    # 매듭이 설 수 있는 **다른** 자리(종단 직전 칸)를 하나 더 세운다.
    other_rungs = stage.ladder(design, prefix="둘째")

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, knot, current.body, other_rungs[-1])

    assert caught.value.codes() == (REFUSAL_NOT_RECOVERABLE,)
    refusal = caught.value.refusals()[0]
    assert refusal.values["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
    assert refusal.values["node_no"] == knot
    assert knot in refusal.values["verdict_node_nos"]


def test_a_new_parent_off_the_transition_table_is_refused_with_the_whole_row(
) -> None:
    # 사다리 강제는 이사에도 그대로 산다 — 옮겨서 층을 건너뛸 수 있으면
    # 전이 표가 등록에서만 참인 규칙이 된다.
    stage = WriteStage()
    concept = stage.plant("컨셉 가", CONCEPT, body="컨셉 가의 본문")
    other = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, other)
    behaviour = stage.plant("동작", BEHAVIOUR, design)
    implementation = stage.plant(IMPLEMENTATION_ID, IMPLEMENTATION, behaviour)

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, concept, "컨셉 가의 본문", implementation)

    refusal = next(
        one
        for one in caught.value.refusals()
        if "parent_stage_tag" in one.values
    )
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["parent_stage_tag"] == IMPLEMENTATION
    assert refusal.values["actual"] == CONCEPT
    assert refusal.values["expected"]  # 그럼 무엇이 되는가.


def test_moving_under_your_own_descendant_is_a_cycle() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept, body="설계의 본문")
    child = stage.plant("동작", BEHAVIOUR, design)

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, design, "설계의 본문", child)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "new_parent_no"
    )
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["expected"] == EXPECTED_OUTSIDE_SUBTREE
    assert refusal.values["actual"] == child
    assert refusal.values["node_no"] == design


def test_naming_yourself_as_the_new_parent_is_a_cycle_too() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept, body="설계의 본문")

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, design, "설계의 본문", design)

    assert caught.value.codes() == (REFUSAL_FIX_ARGUMENT,)
    refusal = caught.value.refusals()[0]
    assert refusal.values["expected"] == EXPECTED_OUTSIDE_SUBTREE
    assert refusal.values["actual"] == design


def test_relocating_to_where_it_already_hangs_writes_nothing_and_succeeds(
) -> None:
    """★아무것도 안 바뀌면 **거절이 아니라 무기록 성공**이다.

    빈 이행 사건이 이력에 거짓을 남기지 않는 길은 «안 쓰는 것»이고, 무엇이
    눕었는지는 응답의 두 플래그가 말한다. 앞 판은 이 자리를 거절로 답했는데,
    그 검사가 태그를 안 보고 먼저 막아 «부모는 같고 태그만 바꾸는 이사»가 아예
    불가능했다.
    """
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept, body="설계의 본문")

    outcome = _relocate(stage, design, "설계의 본문", concept)

    assert outcome.wrote_nothing()
    assert (outcome.moved_flag, outcome.stage_changed_flag) == (False, False)
    assert stage.ctx.edges().migrations_of(design) == ()
    assert len(stage.ctx.items().versions(design)) == 1


def test_the_same_parent_with_a_new_stage_tag_lays_only_the_retag() -> None:
    """★부모가 같아도 태그만 바꾸는 이사가 선다(버그 고침)."""
    stage = WriteStage()
    stray = stage.plant("자리 모름", GENERATION, body="세대인 줄 알았다")

    outcome = _relocate(
        stage,
        stray,
        "세대인 줄 알았다",
        ROOT_ITEM_NO,
        new_stage_tag=STOREHOUSE,
        reason="세대가 아니라 창고 갈래였다",
    )

    assert (outcome.moved_flag, outcome.stage_changed_flag) == (False, True)
    assert stage.ctx.edges().migrations_of(stray) == ()
    assert [
        one.verb for one in stage.ctx.items().versions(stray)
    ] == ["add", "retag"]
    assert stage.ctx.projection().stage_tag_of(stray) == STOREHOUSE


def test_relocating_without_having_read_the_body_is_refused() -> None:
    # 재배치도 쓰기다 — «무엇을 옮기는지 모르고 옮기는 일»을 CAS가 막는다.
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, design, "지어낸 본문", there)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "expected_body_text"
    )
    assert refusal.values["expected"] == "설계의 본문"
    assert refusal.values["matched_revision_ordinal"] is None


def test_relocation_lays_no_revision_and_touches_no_index() -> None:
    # ★검색 대상은 내용이고 내용이 안 변했다 — 판을 세우면 판 열이 구조 변경을
    # 내용 변경처럼 말하게 된다.
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")
    versions_before = len(stage.ctx.items().versions(design))
    calls_before = len(stage.corpus.calls)

    _relocate(stage, design, "설계의 본문", there)

    assert len(stage.ctx.items().versions(design)) == versions_before == 1
    assert len(stage.corpus.calls) == calls_before
    current = stage.ctx.projection().current_of(design)
    assert current is not None and current.body == "설계의 본문"


def test_history_tells_the_relocation_apart_from_a_supersession_migration(
) -> None:
    # ★사유가 없으면 «남이 데려갔다»와 «내가 옮겼다»가 한 줄로 뭉개진다.
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")
    _relocate(stage, design, "설계의 본문", there)

    track = HistoryView(stage.ctx).track(design)
    event = next(one for one in track.events if one.kind == MIGRATION)

    assert event.cause == CAUSE_RELOCATION
    assert (event.old_parent, event.new_parent) == (here, there)
    assert event.ground is None, "재배치의 근거는 «없는» 게 아니라 «간선이 아니다»"
    # 사유가 실려 있으므로 이 이사는 검증을 우회한 자리가 아니다 — 대체이행과
    # 갈리는 것은 문면이 아니라 사유 칸 하나다.
    assert event.reason == "제자리를 찾았다"
    assert event.validation_bypassed() is False
    assert not hasattr(event, "statement")


# ------------------------------------------- 자리 = (부모, 층 태그) · §6.1


def _stray_concept(stage: WriteStage) -> int:
    """«아직 어디에 속하는지 몰라» 컨셉으로 세워 둔 잎 하나 — 이 절의 재료.

    컨셉 = «아무것에도 대하지 않는 추상 논의»라는 정의 그대로의 임시 자리다.
    """
    return stage.plant("자리 모름", CONCEPT, body="자리 모를 때 적어 둔 본문")


def test_the_transition_table_is_read_with_the_new_tag_not_the_old_one(
) -> None:
    """★이 갈래의 **존재 이유** — 옛 태그로 물으면 고치려는 그 오분류가 막는다.

    「이건 컨셉인 줄 알았는데 구조설계 N에 대한 **동작설계**였다」: 부모만 옮기면
    전이 표가 «구조설계 → 컨셉»을 보고 거절하므로, 제자리가 밝혀져도 영영 그
    자리로 못 간다. 태그를 함께 실으면 표가 «구조설계 → 동작설계»를 본다.
    (컨셉 → 컨셉은 다층 컨셉으로 표에 선다 — 설계.)
    """
    stage = WriteStage()
    about = stage.plant(
        "구조설계 N", STRUCTURE, stage.plant("항목 N", CONCEPT)
    )
    stray = _stray_concept(stage)
    body = "자리 모를 때 적어 둔 본문"

    with pytest.raises(WriteRejection) as caught:
        _relocate(stage, stray, body, about)
    refusal = next(
        one
        for one in caught.value.refusals()
        if "parent_stage_tag" in one.values
    )
    assert refusal.values["parent_stage_tag"] == STRUCTURE
    assert refusal.values["actual"] == CONCEPT

    outcome = _relocate(
        stage,
        stray,
        body,
        about,
        new_stage_tag=BEHAVIOUR,
        reason="무엇에 대한 것인지 모르는 채로 적어 두어 컨셉으로 세웠었다",
    )

    assert (outcome.old_stage_tag, outcome.new_stage_tag) == (
        CONCEPT,
        BEHAVIOUR,
    )
    assert stage.ctx.projection().stage_tag_of(stray) == BEHAVIOUR
    assert stage.ctx.projection().current_parent_of(stray) == about


def test_a_retag_lays_one_revision_and_carries_the_gist_and_body_over(
) -> None:
    # ★판 하나가 서는 것은 «정직한 예외»다 — 태그가 판에 살아서 판 없이는
    # 못 바꾸고, 태그가 바뀌면 항목 자신이 달라진 것이다. 그래도 내용은 그대로다.
    stage = WriteStage()
    about = stage.plant("항목 N", CONCEPT)
    stray = _stray_concept(stage)
    body = "자리 모를 때 적어 둔 본문"
    calls_before = len(stage.corpus.calls)

    outcome = _relocate(
        stage, stray, body, about, new_stage_tag=STRUCTURE, reason="오분류였다"
    )

    versions = stage.ctx.items().versions(stray)
    assert [one.verb for one in versions] == ["add", "retag"]
    assert outcome.retag_ordinal == 2 and outcome.is_retagged()
    retag = versions[-1]
    assert retag.stage_tag == STRUCTURE
    assert (retag.gist, retag.body) == (versions[0].gist, versions[0].body)
    assert retag.body_digest == versions[0].body_digest
    assert retag.knot_ref is None, "재배치는 근거 매듭을 요구하지 않는다"
    # 색인은 그대로다 — 검색 대상은 내용이고 내용이 안 변했다.
    assert len(stage.corpus.calls) == calls_before
    current = stage.ctx.projection().current_of(stray)
    assert current is not None and current.body == body


def test_the_reason_rides_on_that_revision_as_free_prose() -> None:
    """사유는 **자유 산문**이다 — 어휘로 가두면 정보만 준다.

    집계가 필요한 «어떤 오분류가 흔한가»는 옛 태그 → 새 태그 쌍이 이미 말하므로,
    남는 «왜 그렇게 봤었나»는 가둘 이유가 없다.
    """
    stage = WriteStage()
    about = stage.plant("항목 N", CONCEPT)
    stray = _stray_concept(stage)
    reason = "대면에서 비슷한 것이 안 떠서 새 논의인 줄 알았다"

    _relocate(
        stage,
        stray,
        "자리 모를 때 적어 둔 본문",
        about,
        new_stage_tag=STRUCTURE,
        reason=reason,
    )

    assert stage.ctx.items().versions(stray)[-1].note == reason


def test_a_tag_change_refuses_a_parent_but_the_plain_move_of_the_same_item_does_not(
) -> None:
    """★자식 0은 **태그 변경만의 조건**이다 — 두 문의 조건이 다름을 시험이 본다.

    태그가 바뀌면 자식들과의 전이 정합이 깨지므로 잎에만 선다. 부모만 옮기는
    이사는 그 문제가 없어 **가지째** 움직인다(같은 항목·같은 자식이 그대로 통과
    한다). 새 상위가 둘로 갈리는 것은 조건이 아니라 사슬의 귀결이다 — 옛 태그와
    새 태그는 애초에 설 수 있는 부모가 다르다.
    """
    stage = WriteStage()
    about = stage.plant("항목 N", CONCEPT)
    other_generation = stage.plant("다음 세대", GENERATION_ID)
    parented = stage.plant("자리 모름", CONCEPT, body="가지의 본문")
    child = stage.plant("딸린 설계", STRUCTURE, parented)

    with pytest.raises(WriteRejection) as caught:
        _relocate(
            stage,
            parented,
            "가지의 본문",
            about,
            new_stage_tag=STRUCTURE,
            reason="제자리를 찾았다",
        )
    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_HANDLE_NODES_FIRST
    )
    assert refusal.values["node_nos"] == [child]
    assert refusal.values["action_tag"] == ACTION_MOVE
    assert refusal.values["node_no"] == parented
    assert len(stage.ctx.items().versions(parented)) == 1, "판이 안 누웠다"

    # 같은 항목·같은 자식이 **부모만 옮기는 문**은 그대로 지난다.
    outcome = _relocate(stage, parented, "가지의 본문", other_generation)

    assert outcome.moved_subtree == 1 and not outcome.is_retagged()
    assert stage.ctx.edges().ancestors_current(child)[:2] == (
        parented,
        other_generation,
    )


def test_a_knot_still_cannot_move_even_though_it_is_a_leaf() -> None:
    # 매듭은 자식이 없어 «자식 0»을 만족하지만, 자기가 자기 서브트리에 들어
    # 서브트리 매듭 0에서 먼저 죽는다 — 결론은 옮길 자리가 아니다(의 결).
    stage = WriteStage()
    about = stage.plant("항목 N", CONCEPT)
    elsewhere = stage.plant("다른 컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, elsewhere, body="설계의 본문")
    knot = stage.knot_under(design)
    current = stage.ctx.projection().current_of(knot)
    assert current is not None

    with pytest.raises(WriteRejection) as caught:
        _relocate(
            stage,
            knot,
            current.body,
            about,
            new_stage_tag=STRUCTURE,
            reason="매듭도 옮겨 보고 싶다",
        )

    assert REFUSAL_NOT_RECOVERABLE in caught.value.codes()
    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_NOT_RECOVERABLE
    )
    assert refusal.values["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
    assert refusal.values["node_no"] == knot
    assert stage.ctx.projection().stage_tag_of(knot) == REFLECTION


def test_a_relocation_without_a_reason_never_reaches_the_store() -> None:
    """사유는 **두 갈래 모두** 필수다 — 없으면 op을 조립하는 자리에서 죽는다.

    행위자에게 «무엇이·왜·다음 문»으로 답하는 것은 표면의 몫이고(선언은 «왔는가»
    까지만 보고 «비었는가»는 못 본다), 여기 raise는 표면을 우회한 배선 사고의
    최후 보루다 — 거절이 아니라 예외인 이유가 그것이다.
    """
    stage = WriteStage()
    stray = _stray_concept(stage)

    for extra in ({"new_stage_tag": STRUCTURE}, {}):
        for blank in (None, "", "   "):
            with pytest.raises(ValueError, match="carries no reason"):
                RelocateOp(
                    item_no=stray,
                    current_body="자리 모를 때 적어 둔 본문",
                    new_parent_ref=stage.generation(),
                    now=stage.tick(),
                    reason=blank,
                    **extra,
                )


def test_a_plain_move_carries_its_reason_on_the_migration_event() -> None:
    """★부모만 옮기는 이사에는 판이 없다 — 사유가 사는 자리는 사건뿐이다.

    그래서 이력 1단계와 최근활동이 그 줄에 «사유: …»를 싣는다.
    """
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here, body="설계의 본문")
    reason = "가 갈래가 아니라 나 갈래의 논의였다"

    _relocate(stage, design, "설계의 본문", there, reason=reason)

    # 판은 서지 않았다 — 사유는 사건 열이 든다.
    assert len(stage.ctx.items().versions(design)) == 1
    event = stage.ctx.edges().migrations_of(design)[-1]
    assert (event.cause, event.reason) == (CAUSE_RELOCATION, reason)
    line = next(
        one
        for one in HistoryView(stage.ctx).track(design).events
        if one.kind == MIGRATION
    )
    assert line.reason == reason
    # 사유가 있으므로 검증 우회의 흔적이 아니다(사유 없는 재배치가 그 흔적이다).
    assert line.validation_bypassed() is False


def test_a_tag_outside_the_vocabulary_is_refused_with_the_whole_vocabulary(
) -> None:
    # 오타를 «그런 층이 없다»가 아니라 «그럼 무엇이 되는가»로 답한다.
    stage = WriteStage()
    about = stage.plant("항목 N", CONCEPT)
    stray = _stray_concept(stage)

    with pytest.raises(WriteRejection) as caught:
        _relocate(
            stage,
            stray,
            "자리 모를 때 적어 둔 본문",
            about,
            new_stage_tag="구조 설계",
            reason="오타로 보냈다",
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "new_stage_name"
    )
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["actual"] == "구조 설계"
    for tag in stage.ctx.process_definition().chain_order():
        assert tag in refusal.values["expected"]
    assert len(stage.ctx.items().versions(stray)) == 1


def test_a_retag_to_the_tag_it_already_has_lays_no_revision() -> None:
    """★안 바뀐 것은 **안 쓴다** — 거절이 아니라 무기록이다.

    안 바뀐 것을 «재분류»로 적으면 판 열이 «성격이 달라졌다»고 거짓을 말하므로
    판을 안 세운다. 그러면서도 부모는 실제로 옮겨진다 — 두 축이 각자 답한다.
    """
    stage = WriteStage()
    other_generation = stage.plant("다음 세대", GENERATION_ID)
    stray = _stray_concept(stage)

    outcome = _relocate(
        stage,
        stray,
        "자리 모를 때 적어 둔 본문",
        other_generation,
        new_stage_tag=CONCEPT,
        reason="자리만 옮긴다",
    )

    assert (outcome.moved_flag, outcome.stage_changed_flag) == (True, False)
    assert outcome.new_stage_tag is None
    assert len(stage.ctx.items().versions(stray)) == 1


def test_history_stands_the_migration_and_the_retag_side_by_side() -> None:
    """★한 번의 «자리» 이사가 이력 1단계에 **두 줄**로 선다.

    둘은 다른 사실이라 뭉치지 않는다 — 이행은 «어쩌다 여기 매달렸나»를, 재분류는
    «왜 성격이 바뀌었나»를 답한다.
    """
    stage = WriteStage()
    about = stage.plant("항목 N", CONCEPT)
    stray = _stray_concept(stage)
    reason = "무엇에 대한 것인지 모르는 채로 적어 두었다"

    _relocate(
        stage,
        stray,
        "자리 모를 때 적어 둔 본문",
        about,
        new_stage_tag=STRUCTURE,
        reason=reason,
    )

    track = HistoryView(stage.ctx).track(stray)
    migration = next(one for one in track.events if one.kind == MIGRATION)
    retag = next(one for one in track.events if one.is_retag())

    assert migration.new_parent == about
    assert migration.reason == reason
    assert (retag.old_stage_tag, retag.new_stage_tag) == (CONCEPT, STRUCTURE)
    assert retag.note == reason
    # 사유가 실린 재분류 판은 검증을 우회한 자리가 아니다(사유 없는 재분류가
    # 그 흔적이다) — 옛 문면이 나르던 세 값이 그대로 칸에 서 있다.
    assert retag.validation_bypassed() is False
    # 재분류는 «무근거 개정»이 아니다 — 근거 매듭은 내용을 고치는 판의 것이다.
    assert not retag.is_ungrounded
    assert track.flaws() == ()
    assert track.ordinals() == (1, 2)
    # 한 op이 눕힌 둘이라 시각이 같고, 같은 시각이면 판이 먼저 선다(의 차례) —
    # 요점은 순서가 아니라 **둘 다 서고 나란히 있다**는 것이다.
    assert [one.kind for one in track.events] == [REVISION, REVISION, MIGRATION]
    assert migration.at == retag.at


def test_a_half_filled_ground_is_loud_and_never_dressed_up_as_a_pair(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """★근거 두 칸의 셋째 갈래 — «반쪽»은 «없음»과 다른 병이다.

    두 소비자(이력 1단계·핀포인트 상태)가 각자 접으면 이 갈래의 처리가 언젠가
    갈리므로 :meth:`MigrationEvent.ground_pair` 한 벌이 진다. 반쪽을 0으로
    채우면 없는 간선이 이력에 사실처럼 서므로, 조용히 접지 않고 loud error를
    남긴 뒤 근거 없이 다룬다.
    """
    relocation = MigrationEvent(
        seq=1,
        child_no=3,
        old_parent=2,
        new_parent=7,
        cause=CAUSE_RELOCATION,
        ground_from=None,
        ground_to=None,
        at=9.0,
    )
    assert relocation.ground_pair() is None
    assert relocation.is_relocation()

    broken = MigrationEvent(
        seq=2,
        child_no=3,
        old_parent=2,
        new_parent=7,
        cause=CAUSE_SUPERSESSION,
        ground_from=7,
        ground_to=None,
        at=9.0,
    )
    with caplog.at_level(logging.ERROR):
        assert broken.ground_pair() is None
    assert any(
        "only one end" in record.message for record in caplog.records
    )
