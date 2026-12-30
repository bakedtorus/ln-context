"""HistoryView 공개 계약 — 두 단계의 이력열람.

과녁 넷:

- **1단계에 이행 사건이 병합된다** — 대체 이행은 그 항목이 스스로 눕힌 판이
  아니라 **남이 선 사건**이라, 병합이 없으면 «어쩌다 여기 매달렸나»가 어느 창구
  로도 안 답해진다.
- **2단계 서수 범위 밖은 허용 범위를 동반한 loud 거절** — 가까운
  판으로 갈아끼우지 않는다.
- **삭제된 번호도 여기서는 답한다** — 삭제된 내용의 유일한 도달 수단이다.
- **무근거 개정 판은 결함 로그이지 거절이 아니다**.
"""

from __future__ import annotations

import pytest
from read_stage import ReadStage
from write_stage import BEHAVIOUR, CONCEPT, STRUCTURE

from lncontext.body.history_event import MIGRATION, REVISION
from lncontext.body.migration_event import CAUSE_SUPERSESSION
from lncontext.body.read_rejection import ReadRejection
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    REFUSAL_FIX_ARGUMENT,
)
from lncontext.interface_text import LOOKUP_DELETED


def _supersede(stage: ReadStage, parent: int, target: int, knot: int) -> int:
    successor = stage.write.plant("구조 감마", STRUCTURE, parent)
    stage.write.supersede(target, successor, knot)
    return successor


def _lay_revision(
    stage: ReadStage, item_no: int, verb: str, knot_ref: int | None
) -> None:
    """개정 판을 손으로 눕힌다 — 수정 동사의 구현이 후순위이기 때문이다.

    읽기 표면의 계약(개정 판을 어떻게 읽고, 근거 결손을 어떻게 말하나)은 지금
    서 있으므로, 저장 형태가 허용하는 판을 직접 눕혀 그 계약을 시험한다.
    """
    items = stage.write.ctx.items()
    head = items.head(item_no)
    assert head is not None
    items.append_revision(
        birth=stage.write.ctx.birth_issuer().issue(),
        item_no=item_no,
        verb=verb,
        gist=head.gist,
        body="" if verb == "delete" else "고쳐진 본문",
        body_digest=head.body_digest,
        captured_at=stage.write.tick(),
        knot_ref=knot_ref,
    )
    stage.write.ctx.commit()


def test_the_first_stage_merges_the_migration_the_item_never_asked_for(
) -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    child = stage.plant("동작 델타", BEHAVIOUR, design)
    # 근거는 다른 자식 아래에 세운다 — 근거를 품은 가지는 이행되지 않으므로,
    # 이행을 재는 자식은 그 가지 밖이어야 한다.
    grounded = stage.plant("동작 엡실론", BEHAVIOUR, design)
    knot = stage.knot_under(grounded)
    successor = _supersede(stage, concept, design, knot)

    track = stage.history.track(child)
    kinds = [event.kind for event in track.events]

    assert kinds == [REVISION, MIGRATION]       # 시각 축의 차례 그대로.
    migration = track.events[1]
    assert (migration.old_parent, migration.new_parent) == (design, successor)
    assert migration.ground == (successor, design)
    # «시스템이 말없이 재배선했다»는 사유 칸 하나가 답한다 — 행위자의 이사와
    # 갈리는 자리가 그 칸이다.
    assert migration.cause == CAUSE_SUPERSESSION
    assert migration.reason is None


def test_the_first_stage_carries_no_body_and_points_at_the_second() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    track = stage.history.track(concept)

    assert track.total_versions == 1
    assert track.is_current is True
    assert track.ordinals() == (1,)
    assert "get_node_revision" in track.next_tool()
    assert track.flaws() == ()


def test_an_ordinal_out_of_range_is_loud_with_the_total() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    with pytest.raises(ReadRejection) as raised:
        stage.history.snapshot(concept, 7)

    refusal = raised.value.refusal()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "revision_ordinal"
    assert refusal.values["expected"] == {"min": 1, "max": 1}
    assert refusal.values["actual"] == 7


def test_a_number_with_no_revision_column_is_absent_not_empty() -> None:
    stage = ReadStage()

    with pytest.raises(ReadRejection) as raised:
        stage.history.track(9_999)

    refusal = raised.value.refusal()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["node_state"] == NODE_STATE_ABSENT


def test_the_second_stage_marks_the_past_and_gives_the_current_coordinate(
) -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    # 옛 저장의 changed 판 — 스냅샷은 저장 값을 그대로 싣는다.
    knot = stage.knot_under(design, disposition="changed")
    _lay_revision(stage, concept, "modify", knot)

    old = stage.history.snapshot(concept, 1)
    new = stage.history.snapshot(concept, 2)

    assert old.is_past() is True
    # «과거 판»은 표식 산문이 아니라 좌표 두 값의 계산이다.
    assert (old.ordinal, old.total_versions) == (1, 2)
    assert old.current_coordinate() == (concept, 2)
    assert old.body == "컨셉 알파의 본문"        # 그때-판의 본문 그대로.
    assert new.is_past() is False
    # 근거 매듭은 번호와 처분 **두 칸**으로 실린다 — 처분을 동반해야 그 개정이
    # «완료»의 결론이었는지 «변경»의 결론이었는지가 그 자리에서 읽힌다.
    assert (new.knot_ref, new.knot_disposition) == (knot, "changed")


def test_a_revision_without_a_ground_knot_is_recorded_as_a_flaw() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    _lay_revision(stage, concept, "modify", None)

    track = stage.history.track(concept)

    assert len(track.flaws()) == 1              # 거절이 아니라 관측이다.
    flaw = track.flaws()[0]
    # 흔적의 정체는 «근거 매듭 없이 눕은 판»이다 — 그 사실이 칸으로 남는다.
    assert flaw.validation_bypassed() is True
    assert flaw.is_ungrounded is True
    assert flaw.knot_ref is None


def test_a_deleted_item_still_answers_its_history() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)
    _lay_revision(stage, concept, "delete", knot)

    track = stage.history.track(concept)

    assert track.is_current is False
    assert track.total_versions == 2
    assert track.lookup_tag() == LOOKUP_DELETED
    assert stage.history.snapshot(concept, 1).body == "컨셉 알파의 본문"
