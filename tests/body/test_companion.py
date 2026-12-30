"""Companion 공개 계약 — 한 홉 동반과 5상태 인용.

과녁 셋:

- **인용의 시제는 «그때-판»이다** — 인용 간선이 스탬프한 판 서수에서 뜬다.
  대상이 개정돼도 인용이 가리키던 문장이 조용히 바뀌지 않는다.
- **5상태는 값이다** — 조용한 빈 문자열이 없다. 못 실은 자리마다 사유가
  다르고, 그 사유가 뭉치지 않는다.
- **예산은 히트를 지우지 않는다** — 번호만 남고 그 사실이 말로 나간다.
"""

from __future__ import annotations

import sqlite3

import pytest
from read_stage import ReadStage
from write_stage import CONCEPT, GENERATION, STRUCTURE

from lncontext.body.companion_citation import (
    FOLDED_DUPLICATE,
    BEYOND_BUDGET,
    CITED,
    NOT_FOUND,
    TARGET_DELETED,
)
from lncontext.interface_text import (
    BODY_BEYOND_BUDGET,
    NOTICE_CITATIONS_TRUNCATED,
    PARENT_ROOT,
    BODY_PREFIX,
    BODY_SHOWN_IN_THIS_RESPONSE,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_WHOLE,
)
from lncontext.body.register_request import RegisterRequest
from lncontext.body.response_bodies import ResponseBodies
from lncontext.verbatim.quotation_budget import QuotationBudget


def _cite(stage: ReadStage, parent: int, target: int, gist: str) -> int:
    reserved = stage.write.reserve(gist, STRUCTURE, parent)
    return stage.write.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist=gist,
            body=f"{gist}의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=parent,
            citations=(target,),
        )
    ).item_no


def _lay_revision(stage: ReadStage, item_no: int, verb: str, body: str) -> None:
    """개정·삭제 판을 손으로 — 두 동사의 쓰기 문이 아직 안 열렸다."""
    items = stage.write.ctx.items()
    head = items.head(item_no)
    assert head is not None
    items.append_revision(
        birth=stage.write.ctx.birth_issuer().issue(),
        item_no=item_no,
        verb=verb,
        gist=head.gist,
        body=body,
        body_digest=head.body_digest,
        captured_at=stage.write.tick(),
        knot_ref=1,
    )
    stage.write.ctx.commit()


def test_a_citation_quotes_the_version_it_stamped_not_todays() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="처음 본문")
    citer = _cite(stage, concept, target, "구조 감마")
    _lay_revision(stage, target, "modify", "나중에 고친 본문")

    entry = stage.pinpoint.build([citer], stage.budget()).entries[0]
    assert entry.companion is not None
    citation = entry.companion.citations[0]

    assert citation.state == CITED
    assert citation.target_ordinal == 1
    assert citation.text() == "처음 본문"      # 그때-판 그대로.
    assert citation.quotation.state() == BODY_WHOLE


def test_a_deleted_target_is_its_own_state_with_no_content() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept)
    citer = _cite(stage, concept, target, "구조 감마")
    _lay_revision(stage, target, "delete", "")

    entry = stage.pinpoint.build([citer], stage.budget()).entries[0]
    assert entry.companion is not None
    citation = entry.companion.citations[0]

    assert citation.state == TARGET_DELETED
    assert citation.text() == ""
    # 사유는 상태 칸 하나가 진다 — 본문 자리에 아무 값도 서지 않는다.
    assert citation.quotation.state() == ""


def test_a_citation_to_a_number_that_never_existed_says_so() -> None:
    # 등록 검증(R9)이 막는 자리라 간선을 손으로 눕혀 읽기의 방어를 본다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stage.write.ctx.edges().add_citation(
        from_no=concept, to_no=9_999, target_ordinal=1, at=1.0
    )
    stage.write.ctx.commit()

    entry = stage.pinpoint.build([concept], stage.budget()).entries[0]
    assert entry.companion is not None

    assert entry.companion.citations[0].state == NOT_FOUND


def test_the_placeless_state_is_a_guard_the_storage_form_already_blocks(
) -> None:
    # ★«자리 미상»은 그때-판 좌표가 없는 간선의 자리다 — 저장 형태(CHECK)가
    #   이미 막으므로 읽기의 방어로만 남는다. 그 사실을 관측으로 남긴다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    with pytest.raises(sqlite3.IntegrityError):
        stage.write.ctx.edges().add_citation(
            from_no=concept, to_no=concept, target_ordinal=0, at=1.0
        )


def test_an_exhausted_budget_leaves_the_citation_as_a_stated_reason() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept)
    citer = _cite(stage, concept, target, "구조 감마")

    entry = stage.pinpoint.build(
        [citer], QuotationBudget(per_quote=8, total=8)
    ).entries[0]
    assert entry.companion is not None

    # 본문이 **먼저** 예산을 쓰고(8자), 동반은 남은 것이 없다.
    assert entry.companion.text() == "구조 감마의 본"
    assert entry.companion.body.state() == BODY_PREFIX
    assert entry.companion.body.chars_shown() == 8
    assert entry.companion.body.chars_total() == 9
    assert entry.companion.citations[0].state == BEYOND_BUDGET


def test_a_hit_that_finds_no_budget_left_keeps_its_number() -> None:
    # 예산이 다한 히트는 목록에서 **사라지지 않는다** — 번호와 사유가 남는다.
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT, body="알파 본문 하나")
    stage.plant("컨셉 오메가", CONCEPT, body="알파 본문 둘")

    report = stage.recall.build(
        "알파 본문", QuotationBudget(per_quote=6, total=6), card_total=0
    )

    assert len(report.hits) == 2
    starved = report.hits[1]
    assert starved.gist == ""
    assert starved.body.state() == BODY_BEYOND_BUDGET
    # 조립이 이미 읽은 현행 판의 길이와 서수는 버리지 않는다.
    assert starved.body.chars_shown() == 0
    assert starved.body.chars_total() == len("알파 본문 둘")
    assert starved.body.revision_ordinal() == 1


def test_the_citation_cap_truncates_loudly_never_silently() -> None:
    stage = ReadStage(citation_cap=1)
    concept = stage.plant("컨셉 알파", CONCEPT)
    first = stage.plant("구조 베타", STRUCTURE, concept)
    second = stage.plant("구조 델타", STRUCTURE, concept)
    reserved = stage.write.reserve("구조 감마", STRUCTURE, concept)
    citer = stage.write.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="구조 감마",
            body="구조 감마의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
            citations=(first, second),
        )
    ).item_no

    entry = stage.pinpoint.build([citer], stage.budget()).entries[0]
    assert entry.companion is not None

    assert len(entry.companion.citations) == 1
    assert (
        entry.companion.notices[0].kind == NOTICE_CITATIONS_TRUNCATED
    )
    assert entry.companion.notices[0].value("citations_shown") == 1
    assert entry.companion.notices[0].value("citations_total") == 2
    # 회수 경로는 같은 본문 조회가 아니라 관계 조회다.
    assert entry.companion.notices[0].value("from_no") == citer
    assert (
        entry.companion.notices[0].value("next_tool")
        == "get_links_around_nodes"
    )


def test_the_root_parent_is_a_state_value_not_a_made_up_summary() -> None:
    # §2.3: 루트는 표면에서 숨기되, 부모 자리를 **조용히 비우지도** 않는다 —
    # 요지가 있을 수 없는 자리라는 사실이 값으로 선다.
    stage = ReadStage()
    # 루트의 자식은 세대뿐이다(사슬) — 루트를 부모로 갖는 항목이 과녁이다.
    generation = stage.plant("세대 0.3", GENERATION)

    entry = stage.pinpoint.build([generation], stage.budget()).entries[0]
    assert entry.companion is not None

    assert entry.companion.current_parent == 0
    assert entry.companion.parent_gist == ""
    assert entry.companion.parent_state == PARENT_ROOT


# ------------------------------------------------- 응답 안의 겹침 (2026-08-14)


def test_two_citers_of_one_target_quote_it_once_in_a_response() -> None:
    """같은 판을 여러 히트가 인용하면 뒤엣것은 자리만 남는다(되먹임).

    이것이 수명 장부가 못 보는 자리다 — 첫 실림 **안에서** 나는 겹침이라,
    «이번 수명에 건넸는가»는 아직 참이 아니다.
    """
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="한 번만 실릴 본문")
    first = _cite(stage, concept, target, "구조 감마")
    second = _cite(stage, concept, target, "구조 델타")

    entries = stage.pinpoint.build([first, second], stage.budget()).entries
    head, tail = entries[0].companion, entries[1].companion
    assert head is not None and tail is not None

    assert head.citations[0].state == CITED
    assert head.citations[0].text() == "한 번만 실릴 본문"
    assert tail.citations[0].state == FOLDED_DUPLICATE
    assert tail.citations[0].text() == ""
    assert tail.citations[0].quotation.carrier_no() == first


def test_an_item_that_a_citation_already_carried_is_not_laid_twice() -> None:
    """인용으로 이미 실린 본문은 제 자리에서 다시 서지 않는다."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="겹치는 본문")
    citer = _cite(stage, concept, target, "구조 감마")

    entries = stage.pinpoint.build([citer, target], stage.budget()).entries
    carried, itself = entries[0].companion, entries[1].companion
    assert carried is not None and itself is not None

    assert carried.citations[0].text() == "겹치는 본문"
    assert itself.text() == ""
    assert itself.body.state() == BODY_SHOWN_IN_THIS_RESPONSE
    assert itself.body.carrier_no() == citer
    # 상태 꼴은 그대로다 — 생략된 것은 본문뿐이지 항목이 아니다.
    assert itself.is_stateful()


def test_a_different_revision_is_a_different_body_and_still_gets_laid() -> None:
    """판이 다르면 글이 실제로 다르다 — 키에 판 서수가 있는 이유."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="처음 본문")
    citer = _cite(stage, concept, target, "구조 감마")
    _lay_revision(stage, target, "modify", "나중에 고친 본문")

    entries = stage.pinpoint.build([citer, target], stage.budget()).entries
    carried, itself = entries[0].companion, entries[1].companion
    assert carried is not None and itself is not None

    assert carried.citations[0].text() == "처음 본문"    # 그때-판.
    assert itself.text() == "나중에 고친 본문"           # 현행 판 — 둘 다 실린다.


def test_a_truncated_citation_does_not_fold_a_full_read_in_the_same_pinpoint() -> None:
    """잘린 앞부분은 응답 장부에 «이 응답에 있다»로 서지 않는다 — 번호로 연 대상은 접히지 않는다."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="가" * 40)
    citer = _cite(stage, concept, target, "구조 감마")

    budget = ReadStage.budget(per_quote=10, total=10_000)
    entries = stage.pinpoint.build([citer, target], budget).entries
    carried, itself = entries[0].companion, entries[1].companion
    assert carried is not None and itself is not None

    assert carried.citations[0].is_partial()
    assert itself.text() == "가" * 10   # 접히지 않고 제 예산만큼 실린다.


def test_인용이_실어_준_것도_상위_장부로_전파된다() -> None:
    """불변식 — 컨텍스트에 들어간 것은 **어느 경로로 갔든** 적힌다.

    실사용에서 샜던 자리다: 인용으로 실어 준 본문이 응답 장부에만
    적히고 수명 장부에는 안 적혀, 다음 대면에서 같은 본문이 다시 실렸다.
    """

    class _기록장부:
        """수명 장부의 자리 — 적힌 것을 그대로 보여 주는 시험용 한 벌."""

        def __init__(self) -> None:
            self.적힌것: list[tuple[int, int]] = []

        def remembers(self, item_no: int, ordinal: int) -> bool:
            return (item_no, ordinal) in self.적힌것

        def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
            self.적힌것.append((item_no, ordinal))

    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="인용될 본문")
    citer = _cite(stage, concept, target, "구조 감마")

    lifetime = _기록장부()
    within = ResponseBodies(lifetime=lifetime)
    stage.companion.assemble_light(citer, stage.budget(), within=within)

    # 인용으로 나간 대상도, 제 자리로 나간 히트도 함께 적힌다.
    assert (target, 1) in lifetime.적힌것
    assert (citer, 1) in lifetime.적힌것


def test_예산에_잘린_인용도_수명_장부에_적힌다() -> None:
    """인용이 실은 그때-판은 잘렸든 아니든 준 것이다 — 다음 대면에 같은 앞부분을 다시 싣지 않는다."""

    class _기록장부:
        """수명 장부의 자리 — 적힌 것을 그대로 보여 주는 시험용 한 벌."""

        def __init__(self) -> None:
            self.적힌것: list[tuple[int, int]] = []

        def remembers(self, item_no: int, ordinal: int) -> bool:
            return (item_no, ordinal) in self.적힌것

        def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
            self.적힌것.append((item_no, ordinal))

    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="가" * 40)
    citer = _cite(stage, concept, target, "구조 감마")

    lifetime = _기록장부()
    within = ResponseBodies(lifetime=lifetime)
    stage.companion.assemble_light(
        citer, ReadStage.budget(per_quote=10, total=10_000), within=within
    )

    assert (target, 1) in lifetime.적힌것


def test_예산이_0이라_번호만_낸_인용은_적히지_않는다() -> None:
    """아무것도 안 실은 자리는 준 것이 없다 — 다음 대면에 실린다."""

    class _기록장부:
        def __init__(self) -> None:
            self.적힌것: list[tuple[int, int]] = []

        def remembers(self, item_no: int, ordinal: int) -> bool:
            return (item_no, ordinal) in self.적힌것

        def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
            self.적힌것.append((item_no, ordinal))

    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="가" * 40)
    citer = _cite(stage, concept, target, "구조 감마")
    lifetime = _기록장부()
    budget = ReadStage.budget(per_quote=40, total=len("구조 감마의 본문"))
    carried = stage.companion.assemble_light(citer, budget, within=ResponseBodies(lifetime=lifetime))
    assert carried.citations and carried.citations[0].text() == ""   # 예산 밖
    assert (target, 1) not in lifetime.적힌것


def test_이미_준_판은_인용으로도_다시_나가지_않는다() -> None:
    """접기가 겨누는 것은 자격이 아니라 내용이다.

    실사용에서 관측된 자리다: 이미 준 항목이 다른 히트의 **인용**으로 전문이
    다시 실려 나갔다. 히트로 섰으면 번호만 남았을 것이다.
    """

    class _수명장부:
        def __init__(self) -> None:
            self.적힌것: list[tuple[int, int]] = []

        def remembers(self, item_no: int, ordinal: int) -> bool:
            return (item_no, ordinal) in self.적힌것

        def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
            self.적힌것.append((item_no, ordinal))

    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    target = stage.plant("구조 베타", STRUCTURE, concept, body="지난번에 준 본문")
    citer = _cite(stage, concept, target, "구조 감마")

    lifetime = _수명장부()
    lifetime.record(target, 1)          # 지난 대면에서 이미 줬다.

    within = ResponseBodies(lifetime=lifetime)
    companion = stage.companion.assemble_light(
        citer, stage.budget(), within=within
    )
    citation = companion.citations[0]

    assert citation.state == FOLDED_DUPLICATE
    assert citation.text() == ""
    # 이 응답에 없고 수명 장부가 접은 자리라 크기를 모른다 — 상태와 판 서수뿐.
    assert citation.quotation.state() == BODY_SHOWN_THIS_LIFETIME
    assert citation.quotation.revision_ordinal() == 1
