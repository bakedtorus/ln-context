"""RecencyView 공개 계약 — 저장소 전체의 시각 축.

과녁 여섯:

- **두 열이 시각 역순의 한 열로 병합된다** — 판과 이행이 같은 축에
  서고, 같은 시각의 차례는 **이력 1단계와 같은 키**를 뒤집은 것이다.
- **축이 검색 가능성이 아니라 시각이다** — 삭제 판·재분류 판·물러난 항목의 판도
  행으로 선다.
- **사건의 칸은 이력 1단계의 한 벌**이다 — 이 창구가 사건을 다시 해석하지 않는다.
- **줄 수는 [1, 천장] 안에서만** — 밖은 깎지 않고 loud 거절이다.
- **0건은 침묵이 아니라 경계의 값들**이고, 정상 응답도 계수를 함께 나른다.
- **차례가 결정론이다** — 같은 저장소는 부를 때마다 같은 열을 답한다.
"""

from __future__ import annotations

import math

from read_stage import ReadStage
from write_stage import BEHAVIOUR, CONCEPT, STRUCTURE

from lncontext.body.history_event import MIGRATION, REVISION
from lncontext.body.item_store import ItemStore
from lncontext.body.migration_event import (
    CAUSE_RELOCATION,
    CAUSE_SUPERSESSION,
)
from lncontext.body.recency_report import RecencyReport
from lncontext.body.recency_view import DEFAULT_LIMIT, LIMIT_CEILING
from lncontext.body.relocate_op import RelocateOp
from lncontext.interface_text import TOOL_GET_CHANGELOG_OF_NODE


def _supersede(stage: ReadStage, parent: int, target: int, knot: int) -> int:
    successor = stage.write.plant("구조 감마", STRUCTURE, parent)
    stage.write.supersede(target, successor, knot)
    return successor


def _lay_deletion(stage: ReadStage, item_no: int, knot_ref: int) -> None:
    """삭제 판을 손으로 눕힌다 — 삭제 문이 잠겨 있기 때문이다.

    이 창구의 계약(«삭제 판도 행으로 선다»)은 지금 서 있으므로, 저장 형태가
    허용하는 판을 직접 눕혀 그 계약을 시험한다(test_history_view의 그 잔손).
    """
    items = stage.write.ctx.items()
    head = items.head(item_no)
    assert head is not None
    items.append_revision(
        birth=stage.write.ctx.birth_issuer().issue(),
        item_no=item_no,
        verb="delete",
        gist=head.gist,
        body="",
        body_digest=head.body_digest,
        captured_at=stage.write.tick(),
        knot_ref=knot_ref,
    )
    stage.write.ctx.commit()


def test_the_two_event_streams_merge_into_one_column_newest_first() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    child = stage.plant("동작 델타", BEHAVIOUR, design)
    # 근거를 품은 가지는 이행되지 않는다 — 근거는 다른 자식 아래에.
    knot = stage.knot_under(stage.plant("동작 엡실론", BEHAVIOUR, design))
    successor = _supersede(stage, concept, design, knot)

    rows = stage.recency.build().rows()
    times = [row.at() for row in rows]

    assert times == sorted(times, reverse=True)
    # 같은 op이 눕힌 판과 이행은 시각이 같다 — 오름차순 키가 «판 먼저»라,
    # 뒤집힌 이 열에서는 이행이 먼저 선다(의 키 한 벌을 그대로 쓴 결과).
    assert (rows[0].kind(), rows[0].item_no) == (MIGRATION, child)
    assert (rows[1].kind(), rows[1].item_no) == (REVISION, successor)
    # «시스템이 말없이 재배선했다»는 사건의 사유 칸이 답한다 — 이 창구는 그
    # 판정을 다시 하지 않고 이력 1단계의 사건을 그대로 싣는다.
    assert rows[0].event.cause == CAUSE_SUPERSESSION


def test_the_same_store_answers_the_same_column_twice() -> None:
    """전역 열이라 항목 번호가 마지막 tie다 — 없으면 차례가 흔들린다."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    child = stage.plant("동작 델타", BEHAVIOUR, design)
    knot = stage.knot_under(child)
    _supersede(stage, concept, design, knot)

    first = stage.recency.build().rows()
    second = stage.recency.build().rows()

    assert [row.order_key() for row in first] == [
        row.order_key() for row in second
    ]
    assert first == second


def test_a_revision_row_carries_its_own_gist_and_a_migration_row_the_current(
) -> None:
    """판 행은 «그때 무엇이라 적혔나»·이행 행은 «누구의 사건인가»다."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    child = stage.plant("동작 델타", BEHAVIOUR, design)
    knot = stage.knot_under(stage.plant("동작 엡실론", BEHAVIOUR, design))
    _supersede(stage, concept, design, knot)

    rows = stage.recency.build().rows()
    moved = next(row for row in rows if row.kind() == MIGRATION)
    born = next(row for row in rows if row.item_no == concept)

    assert moved.item_no == child
    assert moved.gist == "동작 델타"
    assert born.gist == "컨셉 알파"


def test_a_withdrawn_item_keeps_its_rows_the_axis_is_time() -> None:
    """검색에서 빠진 몸체도 «마지막에 움직인 사실»은 여기서 답해진다."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    child = stage.plant("동작 델타", BEHAVIOUR, design)
    knot = stage.knot_under(child)
    _supersede(stage, concept, design, knot)

    rows = stage.recency.build(limit=LIMIT_CEILING).rows()

    assert design in [row.item_no for row in rows]


def test_a_deletion_revision_stands_as_a_row() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)
    _lay_deletion(stage, concept, knot)

    rows = stage.recency.build().rows()

    assert (rows[0].kind(), rows[0].item_no) == (REVISION, concept)
    assert rows[0].event.verb == "delete"
    assert rows[0].gist == "컨셉 알파"      # 삭제 판이 요지를 승계한다.


def test_a_reclassification_stands_as_two_rows_the_move_and_the_retag(
) -> None:
    """태그 변경 재배치 한 번이 이행 + 재분류 판 두 줄로 선다."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stray = stage.plant("자리 모를 것", CONCEPT)
    RelocateOp(
        item_no=stray,
        current_body="자리 모를 것의 본문",
        new_parent_ref=concept,
        now=stage.write.tick(),
        actor="시험",
        new_stage_tag=STRUCTURE,
        reason="컨셉인 줄 알았는데 항목 알파의 구조설계였다",
    ).apply(stage.write.ctx)

    rows = stage.recency.build().rows()

    assert (rows[0].kind(), rows[0].item_no) == (MIGRATION, stray)
    assert (rows[1].kind(), rows[1].item_no) == (REVISION, stray)
    assert rows[0].event.cause == CAUSE_RELOCATION
    # 사유는 **두 줄 다** 나른다 — 이행 줄은 사건의 사유 칸에서,
    # 재분류 줄은 그 판의 note에서. 사건 한 벌은 이력 1단계의 것이다.
    assert rows[0].event.reason == "컨셉인 줄 알았는데 항목 알파의 구조설계였다"
    # 옛 태그는 열의 순서에서만 나온다 — 최근만 읽는 창구도 그것을 되묻는다.
    assert (rows[1].event.old_stage_tag, rows[1].event.new_stage_tag) == (
        CONCEPT,
        STRUCTURE,
    )
    assert rows[1].event.note == "컨셉인 줄 알았는데 항목 알파의 구조설계였다"


def test_a_plain_move_carries_its_reason_on_the_single_row() -> None:
    """부모만 옮기는 이사는 **한 줄**이고, 그 줄이 사유를 나른다."""
    stage = ReadStage()
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    design = stage.plant("설계", STRUCTURE, here)
    reason = "가 갈래가 아니라 나 갈래의 논의였다"
    RelocateOp(
        item_no=design,
        current_body="설계의 본문",
        new_parent_ref=there,
        now=stage.write.tick(),
        actor="시험",
        reason=reason,
    ).apply(stage.write.ctx)

    rows = stage.recency.build().rows()

    assert (rows[0].kind(), rows[0].item_no) == (MIGRATION, design)
    assert rows[0].event.reason == reason
    # 판은 서지 않았다 — 이 이사가 남긴 줄은 이행 하나뿐이다.
    assert len(stage.write.ctx.items().versions(design)) == 1
    assert [row.kind() for row in rows].count(MIGRATION) == 1


def test_the_default_limit_holds_and_the_boundary_says_it_is_not_all() -> None:
    stage = ReadStage()
    # 같은 stage 자식은 여덟까지라 아홉째부터는 앞 컨셉 아래로 단다.
    planted = []
    for index in range(DEFAULT_LIMIT + 5):
        parent = None if index < 8 else planted[(index - 8) // 8]
        planted.append(stage.plant(f"컨셉 {index}", CONCEPT, parent))

    report = stage.recency.build()

    assert len(report.rows()) == DEFAULT_LIMIT
    assert report.limit() == DEFAULT_LIMIT
    assert report.carries_all() is False
    boundary = report.boundary()
    assert boundary["is_everything_flag"] is False
    assert boundary["row_count"] == DEFAULT_LIMIT
    # 전량이 아닌 자리에만 다음 문이 실린다.
    assert boundary["next_tool"] == TOOL_GET_CHANGELOG_OF_NODE


def test_a_limit_inside_the_range_is_honoured() -> None:
    """범위 밖의 거절은 **선언**이 진다(tests/surface)."""
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)

    assert len(stage.recency.build(limit=1).rows()) == 1
    assert stage.recency.build(limit=LIMIT_CEILING).limit() == LIMIT_CEILING


def test_the_counts_are_the_whole_store_not_the_carried_rows() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    report = stage.recency.build()

    # 루트 + 기본 세대 + 컨셉 = 판 셋. 이행은 아직 없다.
    assert report.total_revisions() == 3
    assert report.total_migrations() == 0
    assert report.total_events() == 3
    assert report.carries_all() is True
    boundary = report.boundary()
    assert (boundary["revision_count"], boundary["migration_count"]) == (3, 0)
    # 전량을 실은 자리에는 «더 보려면»이 붙지 않는다.
    assert boundary["is_everything_flag"] is True
    assert "next_tool" not in boundary
    assert report.rows()[0].item_no == concept   # 최근순 그대로.


def test_the_same_item_twice_is_one_number_but_two_rows() -> None:
    """번호는 다음 문에 넣을 좌표라 한 번씩만 선다(행은 사건마다 하나다)."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)
    _lay_deletion(stage, concept, knot)

    report = stage.recency.build(limit=LIMIT_CEILING)

    assert [row.item_no for row in report.rows()].count(concept) == 2
    assert [row.item_no for group in report.groups() for row in group.rows].count(concept) == 2


def test_a_store_with_no_events_states_the_boundary_instead_of_falling_silent(
) -> None:
    """빈 목록만 돌려주면 «아무 일도 없었다»와 «못 실었다»가 같은 답이 된다.

    실 저장소는 프로젝트 루트의 판 하나를 늘 갖고 있으므로, 이 경계는
    응답 값객체에서 직접 본다.
    """
    empty = RecencyReport(
        rows=(), total_revisions=0, total_migrations=0, limit=DEFAULT_LIMIT
    )

    assert empty.is_empty() is True
    assert empty.groups() == ()
    boundary = empty.boundary()
    # 사건이 하나도 없는 저장소도 같은 칸들을 0으로 답한다 — 빈 목록만 돌려주면
    # «아무 일도 없었다»와 «상한이 0이라 못 실었다»가 같은 답이 된다.
    assert boundary["row_count"] == 0
    assert (boundary["revision_count"], boundary["migration_count"]) == (0, 0)
    assert boundary["limit"] == DEFAULT_LIMIT
    assert boundary["is_everything_flag"] is True


def test_the_store_takes_only_the_recent_slice_of_each_column() -> None:
    """전수를 뜨지 않는다 — 두 열의 최근 N을 합쳐 고르면 전체의 최근 N이다."""
    stage = ReadStage()
    for index in range(5):
        stage.plant(f"컨셉 {index}", CONCEPT)
    items: ItemStore = stage.write.ctx.items()

    recent = items.recent_revisions(3)

    assert len(recent) == 3
    assert [one.captured_at for one in recent] == sorted(
        [one.captured_at for one in recent], reverse=True
    )
    assert recent[0].captured_at == max(
        one.captured_at for one in items.recent_revisions(50)
    )


def _above(at: float) -> float:
    """그 시각의 **바로 위** 값 — 위 끝이 배타라 그 행까지 넣으려면 이것이다.

    가장 작은 «더 큰 값»이라 배타의 경계가 실제로 그 자리인 것도 함께 잠근다
    (표면에서는 «다음 눈금»이 이 자리를 맡는다).
    """
    return math.nextafter(at, math.inf)


def test_the_period_is_cut_in_the_query_not_after_the_recent_slice() -> None:
    """구간이 질의에 실린다(뜬 뒤에 거르면 있는 것이 사라진다).

    최근 두 줄만 뜬 뒤 파이썬에서 걸렀다면 이 답은 0건이 된다: 물은 구간은
    **가장 오래된** 쪽이라 최근 두 줄 안에 없다.
    """
    stage = ReadStage()
    for index in range(5):
        stage.plant(f"컨셉 {index}", CONCEPT)
    times = [row.at() for row in stage.recency.build(limit=LIMIT_CEILING).rows()]
    oldest, next_oldest = times[-1], times[-2]

    narrow = stage.recency.build(
        limit=2, after=oldest, before=_above(next_oldest)
    )

    assert [row.at() for row in narrow.rows()] == [next_oldest, oldest]
    assert narrow.newest_time_shown() == next_oldest
    assert narrow.oldest_time_shown() == oldest


def test_the_column_takes_the_lower_end_and_leaves_the_upper_end() -> None:
    """구간은 ``[after, before)`` 다 — 아래는 포함·위는 배타.

    표면은 이 두 값에 «그 눈금 칸의 시작»과 «그 다음 눈금»을 넣으므로, 부르는
    쪽이 보는 것은 여전히 «양끝의 칸이 통째로 들어온다»이다. 이 층이 지는 것은
    그 반개구간 하나다.
    """
    stage = ReadStage()
    for index in range(3):
        stage.plant(f"컨셉 {index}", CONCEPT)
    times = [row.at() for row in stage.recency.build(limit=LIMIT_CEILING).rows()]
    middle = times[len(times) // 2]

    upward = stage.recency.build(limit=LIMIT_CEILING, after=middle)
    downward = stage.recency.build(limit=LIMIT_CEILING, before=middle)

    assert middle in [row.at() for row in upward.rows()]
    assert all(row.at() >= middle for row in upward.rows())
    # 위 끝은 배타다 — 그 시각의 행은 안 든다.
    assert middle not in [row.at() for row in downward.rows()]
    assert all(row.at() < middle for row in downward.rows())
    # 그 행까지 넣으려면 **그보다 큰** 값을 준다(표면이 다음 눈금을 넣는 자리).
    included = stage.recency.build(
        limit=LIMIT_CEILING, before=_above(middle)
    )
    assert middle in [row.at() for row in included.rows()]
    # 한 점의 칸만 물어도 그 행이 선다(빈 구간이 아니다).
    pinned = stage.recency.build(
        limit=LIMIT_CEILING, after=middle, before=_above(middle)
    )
    assert [row.at() for row in pinned.rows()] == [middle]


def test_no_period_answers_the_same_column_as_before() -> None:
    """양끝을 안 주면 전 구간 — 종전 동작 그대로다(회귀)."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stage.plant("구조 베타", STRUCTURE, concept)

    bare = stage.recency.build(limit=LIMIT_CEILING)
    times = [row.at() for row in bare.rows()]
    wide = stage.recency.build(
        limit=LIMIT_CEILING, after=times[-1], before=_above(times[0])
    )

    assert [row.at() for row in wide.rows()] == times
    assert bare.boundary() == wide.boundary()
    assert bare.carries_all() is True


def test_the_shown_times_narrow_when_the_row_limit_cuts_the_column() -> None:
    """답한 구간은 물은 구간보다 좁아질 수 있다 — 그 사실이 값으로 선다."""
    stage = ReadStage()
    for index in range(5):
        stage.plant(f"컨셉 {index}", CONCEPT)
    times = [row.at() for row in stage.recency.build(limit=LIMIT_CEILING).rows()]
    newest, oldest = times[0], times[-1]

    cut = stage.recency.build(limit=2, after=oldest, before=_above(newest))

    assert cut.newest_time_shown() == newest
    assert cut.oldest_time_shown() > oldest
    # 값객체는 **저장의 꼴**(epoch 초)을 쥔다 — 표면의 꼴로 옮기는 것은 wire다.
    assert isinstance(cut.oldest_time_shown(), float)
    assert "oldest_time_shown" not in cut.boundary()


def test_a_column_with_no_rows_carries_no_shown_times() -> None:
    """0건이면 두 칸은 키째 빠진다 — 0.0을 시각으로 읽히게 두지 않는다."""
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)
    latest = stage.recency.build(limit=LIMIT_CEILING).rows()[0].at()

    future = stage.recency.build(limit=LIMIT_CEILING, after=latest + 10_000.0)

    assert future.is_empty() is True
    assert future.newest_time_shown() is None
    assert future.oldest_time_shown() is None
    boundary = future.boundary()
    # 저장소가 든 총수는 그대로 선다 — «구간에 없다»와 «저장소가 비었다»는 다르다.
    assert boundary["revision_count"] > 0


def test_carrying_all_is_about_what_was_asked_not_what_the_store_holds() -> None:
    """«물은 것을 다 실었는가»가 눈금이다(상한에 걸렸는가).

    저장소의 총수와 견주면 구간을 준 요청은 그 구간을 남김없이 답해도 언제나
    거짓이 되어, 이 칸이 잘림을 말할 수 없고 다음 문 안내가 늘 따라붙는다.
    """
    stage = ReadStage()
    for index in range(5):
        stage.plant(f"컨셉 {index}", CONCEPT)
    times = [row.at() for row in stage.recency.build(limit=LIMIT_CEILING).rows()]

    # 구간을 남김없이 답했다 — 저장소에 그 구간 밖의 사건이 있어도 참이다.
    narrow = stage.recency.build(
        limit=LIMIT_CEILING, after=times[-2], before=_above(times[-1])
    )
    assert len(narrow.rows()) < narrow.total_events()
    assert narrow.carries_all() is True
    assert "next_tool" not in narrow.boundary()

    # 상한에 걸렸다 — 그때만 거짓이고, 그때만 다음 문이 붙는다.
    cut = stage.recency.build(
        limit=2, after=times[-1], before=_above(times[0])
    )
    assert cut.carries_all() is False
    assert cut.boundary()["next_tool"] == TOOL_GET_CHANGELOG_OF_NODE


def test_with_no_period_carrying_all_answers_as_before() -> None:
    """구간이 없을 때의 답은 종전과 같다(회귀).

    상한보다 적게 실었으면 전량이고, 상한에 걸렸으면 아니다 — 저장소의 총수로
    재던 옛 판정과 **같은 답**이 나오는 자리다.
    """
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)

    whole = stage.recency.build(limit=LIMIT_CEILING)
    assert whole.carries_all() is True
    assert len(whole.rows()) == whole.total_events()
    assert "next_tool" not in whole.boundary()

    # 같은 stage 자식은 여덟까지라 세대가 차면 앞 컨셉 아래로 단다.
    planted = []
    for index in range(DEFAULT_LIMIT + 5):
        parent = None if index < 7 else planted[(index - 7) // 8]
        planted.append(stage.plant(f"컨셉 {index}", CONCEPT, parent))
    filled = stage.recency.build()
    assert len(filled.rows()) == DEFAULT_LIMIT
    assert filled.carries_all() is False
    assert filled.boundary()["next_tool"] == TOOL_GET_CHANGELOG_OF_NODE
