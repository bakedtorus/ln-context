"""ProcessDefinition 공개 계약 — 층 어휘·사슬 전이·처분.

표 하나가 세 규율을 낳는다는 것이 이 시험의 과녁이다: 사다리 강제·매듭은 파생
부모 불가·단계 내 세분은 파생이 아니다. 셋째 규율은 **갈래별**이다 — 처분 층에
닿지 못하는 갈래(창고)에는 사슬의 보증이 없어 지킬 것이 없다(2026-08-17).
"""

from __future__ import annotations

import pytest
from write_stage import CONCEPT, REFLECTION, WAREHOUSE, warehouse_definition

from lncontext.body.process_definition import (
    ProcessDefinition,
)

# 성격을 선언하지 않은 옛 꼴의 표 — 이름이 곧 stage 글자이고 창고 갈래 셋에 닫음이 없다. 표의 조회와 검증의 재료다
# (제품의 정의는 test_stage_definition 이 본다).
DEFAULT_CHAIN_ORDER = (
    "project", "generation", "idea", "probe", "potential_problem", "concept", "structure", "behaviour",
    "implementation", "integration", "reflection",
)
DEFAULT_TRANSITIONS = {
    "project": ("generation", "idea", "probe", "potential_problem"),
    "generation": ("concept",),
    "idea": ("idea",),
    "probe": ("probe",),
    "potential_problem": ("potential_problem",),
    "concept": ("structure", "concept"),
    "structure": ("behaviour",),
    "behaviour": ("implementation",),
    "implementation": ("integration",),
    "integration": ("reflection",),
    "reflection": (),
}


def legacy_default() -> ProcessDefinition:
    return ProcessDefinition(
        DEFAULT_CHAIN_ORDER, DEFAULT_TRANSITIONS, disposition_tags=("reflection",),
        unconfirmed_tags=("idea", "potential_problem"), observed_tags=("probe",),
    )


def is_default(definition: ProcessDefinition) -> bool:
    return definition.equals(legacy_default())


def test_default_chain_is_the_0_3_vocabulary() -> None:
    definition = legacy_default()
    assert definition.chain_order() == (
        "project",
        "generation",
        "idea",
        "probe",
        "potential_problem",
        "concept",
        "structure",
        "behaviour",
        "implementation",
        "integration",
        "reflection",
    )
    assert definition.root_tag() == "project"


def test_default_table_forks_at_the_root_into_work_and_storehouse() -> None:
    """기본 표가 창고 갈래 셋(idea·probe·potential_problem)을 내장한다 — 뿌리에 설 수 있는 것이 넷이다."""
    definition = legacy_default()
    assert definition.allowed_from("project") == (
        "generation",
        "idea",
        "probe",
        "potential_problem",
    )
    assert definition.allowed_from("potential_problem") == ("potential_problem",)
    assert not definition.can_reach_disposition("potential_problem")
    # 작업 갈래는 그대로 엄격 사슬이다(창고가 사이에 끼어들지 않는다).
    assert definition.allows("generation", "concept")
    assert not definition.allows("generation", "idea")
    assert not definition.allows("idea", "concept")


def test_chain_allows_only_the_next_step() -> None:
    definition = legacy_default()
    assert definition.allows("concept", "structure")
    # 사다리 결손 — 한 칸 건너뛰기가 표에 없다.
    assert not definition.allows("concept", "implementation")


def test_self_transition_is_absent_so_subdivision_is_not_derivation() -> None:
    # 사슬의 보증이 있는 갈래(= 처분 층에 닿는 태그)에만 해당한다 — 기본 표의
    # 창고 태그는 그 보증이 없어 이 규율의 과녁이 아니다. 세대 바로 아래 층
    # (컨셉)만은 다층이라 예외다.
    definition = legacy_default()
    for tag in definition.chain_order():
        if tag == "concept":
            continue
        if definition.can_reach_disposition(tag):
            assert not definition.allows(tag, tag)


def test_concept_stands_under_concept_and_structure_still_follows_it() -> None:
    """컨셉은 다층이다 — 컨셉 다음에 구조와 컨셉이 선다."""
    definition = legacy_default()
    assert definition.allowed_from("concept") == ("structure", "concept")
    assert definition.concept_tags() == ("concept",)
    # 구조 이하는 지금처럼 자기 아래에 서지 않는다.
    for tag in ("structure", "behaviour", "implementation", "integration"):
        assert not definition.allows(tag, tag)
    # 자기 루프가 있어도 컨셉은 처분 층에 닿고 종단이 아니다.
    assert definition.can_reach_disposition("concept")
    assert not definition.is_terminal("concept")


def test_an_injected_table_may_nest_the_stage_under_its_generation() -> None:
    """같은 규칙이 주입된 표에도 데이터로 선다 — 세대 바로 아래 층만 자기 아래에."""
    order = ("뿌리", "판", "방향", "설계", "반성")
    definition = ProcessDefinition(
        chain_order=order,
        transitions={
            "뿌리": ("판",),
            "판": ("방향",),
            "방향": ("설계", "방향"),
            "설계": ("반성",),
            "반성": (),
        },
        disposition_tags=("반성",),
    )
    assert definition.concept_tags() == ("방향",)
    assert definition.allows("방향", "방향")
    assert definition.allowed_from("방향") == ("설계", "방향")


def _narrow_injected(order: tuple[str, ...]) -> ProcessDefinition:
    return ProcessDefinition(
        chain_order=order,
        transitions={
            "뿌리": ("판",),
            "판": ("방향",),
            "방향": ("설계",),
            "설계": ("반성",),
            "반성": (),
        },
        disposition_tags=("반성",),
    )


def test_an_injected_table_without_the_self_transition_is_widened() -> None:
    """세대 바로 아래 층의 자기 전이는 보증된다.

    상한이 세대 아래가 찬 concept을 기존 concept 아래로 보내므로,
    그 전이가 빠진 주입 표도 허용 전이 끝에 자기 전이를 받는다.
    """
    narrow = _narrow_injected(("뿌리", "판", "방향", "설계", "반성"))
    assert narrow.concept_tags() == ("방향",)
    assert narrow.allows("방향", "방향")
    assert narrow.allowed_from("방향") == ("설계", "방향")
    # 아래 층은 넓어지지 않는다.
    assert not narrow.allows("설계", "설계")


def test_a_table_that_already_nests_is_not_changed_by_widening() -> None:
    """이미 적힌 표는 넓히기 전과 같다 — 같은 정의로 판정된다."""
    order = ("뿌리", "판", "방향", "설계", "반성")
    written = ProcessDefinition(
        chain_order=order,
        transitions={
            "뿌리": ("판",),
            "판": ("방향",),
            "방향": ("설계", "방향"),
            "설계": ("반성",),
            "반성": (),
        },
        disposition_tags=("반성",),
    )
    assert written.allowed_from("방향") == ("설계", "방향")
    assert written.equals(_narrow_injected(order))


def test_a_linear_chain_also_gets_the_self_transition() -> None:
    """표를 주지 않는 선형 유도에도 같은 보증이 선다."""
    definition = ProcessDefinition(
        chain_order=("뿌리", "판", "방향", "설계", "반성"),
        transitions=None,
        disposition_tags=("반성",),
    )
    assert definition.concept_tags() == ("방향",)
    assert definition.allowed_from("방향") == ("설계", "방향")


def test_the_default_chain_without_concept_nesting_is_the_default() -> None:
    """자기 전이만 빠진 기본 사슬을 적은 도메인은 기본과 같은 정의다."""
    transitions = {
        parent: list(children) for parent, children in DEFAULT_TRANSITIONS.items()
    }
    transitions["concept"] = ["structure"]
    restated = ProcessDefinition(
        chain_order=list(DEFAULT_CHAIN_ORDER),
        transitions=transitions,
        disposition_tags=["reflection"],
        unconfirmed_tags=["idea", "potential_problem"],
        observed_tags=["probe"],
    )
    assert restated.allowed_from("concept") == ("structure", "concept")
    assert is_default(restated)


def test_an_injected_table_still_refuses_a_nested_structure() -> None:
    """세대 바로 아래가 아닌 작업 층의 자기 전이는 주입된 표에서도 거절이다."""
    with pytest.raises(ValueError, match="self transition"):
        ProcessDefinition(
            chain_order=("뿌리", "판", "방향", "설계", "반성"),
            transitions={
                "뿌리": ("판",),
                "판": ("방향",),
                "방향": ("설계",),
                "설계": ("설계", "반성"),
                "반성": (),
            },
            disposition_tags=("반성",),
        )


def test_the_storehouse_of_the_default_chain_nests_and_never_closes() -> None:
    """기본 표에 내장된 창고 갈래의 성질 — 새 검사가 아니라 표의 계산이다."""
    definition = legacy_default()
    assert definition.allows("idea", "idea")
    assert definition.allowed_from("idea") == ("idea",)
    assert not definition.can_reach_disposition("idea")
    assert not definition.allows_disposition("idea")
    # 자기 루프가 있어도 종단은 아니다(나가는 전이가 0이 아니다).
    assert not definition.is_terminal("idea")


def test_the_probe_branch_has_the_same_shape_as_idea() -> None:
    """probe도 표의 계산만으로 창고 갈래다 — 자기 중첩·닫힘 없음."""
    definition = legacy_default()
    assert definition.allowed_from("probe") == ("probe",)
    assert not definition.can_reach_disposition("probe")
    assert not definition.allows_disposition("probe")
    assert not definition.is_terminal("probe")
    # 두 창고 갈래는 서로 섞이지 않고, 작업 갈래로도 이어지지 않는다.
    assert not definition.allows("probe", "idea")
    assert not definition.allows("idea", "probe")
    assert not definition.allows("probe", "concept")
    assert not definition.allows("generation", "probe")
    # 세대·세대 아래 층의 계산은 창고가 늘어도 그대로다.
    assert definition.generation_tags() == ("generation",)
    assert definition.concept_tags() == ("concept",)


def test_terminal_layer_has_no_outgoing_transition() -> None:
    definition = legacy_default()
    assert definition.is_terminal("reflection")
    assert definition.allowed_from("reflection") == ()
    assert not definition.is_terminal("implementation")


def test_allowed_from_gives_the_whole_transition_set_for_the_refusal() -> None:
    definition = legacy_default()
    assert definition.allowed_from("behaviour") == ("implementation",)


def test_unknown_tag_is_loud_on_every_surface() -> None:
    definition = legacy_default()
    assert not definition.is_known("설계2")
    for call in (
        lambda: definition.allows("설계2", "implementation"),
        lambda: definition.allows("implementation", "설계2"),
        lambda: definition.allowed_from("설계2"),
        lambda: definition.is_terminal("설계2"),
        lambda: definition.allows_disposition("설계2"),
        lambda: definition.can_reach_disposition("설계2"),
    ):
        with pytest.raises(ValueError, match="outside the closed vocabulary"):
            call()


def test_disposition_is_vocabulary_bound_and_reflection_only() -> None:
    definition = legacy_default()
    assert definition.disposition_vocabulary() == ("done", "changed")
    assert definition.allows_disposition("reflection")
    assert not definition.allows_disposition("implementation")


def test_the_write_vocabulary_is_done_alone_inside_the_stored_one() -> None:
    """저장 어휘는 옛 changed 까지 받고, 새 판은 done 하나만 받는다."""
    definition = legacy_default()
    assert definition.disposition_write_vocabulary() == ("done",)
    assert definition.written_disposition() == "done"
    assert set(definition.disposition_write_vocabulary()) <= set(
        definition.disposition_vocabulary()
    )


@pytest.mark.parametrize(
    ("written", "message"),
    [
        ((), "write vocabulary is empty"),
        (("끝",), "outside the stored verdict vocabulary"),
        (("done", "changed"), "exactly one value"),
    ],
    ids=["empty", "not_a_subset", "two_values"],
)
def test_a_write_vocabulary_that_is_not_one_stored_value_stops_startup(
    written: tuple[str, ...], message: str
) -> None:
    """verdict 문에는 값을 고를 인자가 없다 — 하나가 아니면 기동에서 크게 멈춘다."""
    with pytest.raises(ValueError, match=message):
        ProcessDefinition(
            DEFAULT_CHAIN_ORDER, DEFAULT_TRANSITIONS, disposition_tags=("reflection",),
            disposition_write_vocabulary=written,
        )


def test_the_write_vocabulary_is_part_of_the_definitions_identity() -> None:
    other = ProcessDefinition(
        DEFAULT_CHAIN_ORDER, DEFAULT_TRANSITIONS, disposition_tags=("reflection",),
        disposition_write_vocabulary=("changed",),
    )
    assert other.written_disposition() == "changed"
    assert not other.equals(legacy_default())
    assert not is_default(other)


def test_record_layer_can_be_inserted_by_amending_the_table() -> None:
    """기록 계층의 배치는 표의 몫이다 — 어휘·전이 확장이 국소적이다."""
    order = ("project", "시험", "결과기록", "reflection")
    definition = ProcessDefinition(
        chain_order=order, transitions=None, disposition_tags=("reflection",)
    )
    assert definition.allows("시험", "결과기록")
    assert definition.allows("결과기록", "reflection")
    assert definition.is_terminal("reflection")


def test_custom_table_rejects_out_of_vocabulary_transition() -> None:
    with pytest.raises(ValueError, match="outside the vocabulary"):
        ProcessDefinition(
            chain_order=("가", "나"),
            transitions={"가": ("다",), "나": ()},
        )


def test_custom_table_rejects_self_transition() -> None:
    # 처분 층에 닿는 갈래라야 거절할 보증이 있다 — «나»가 그 자리다.
    with pytest.raises(ValueError, match="self transition"):
        ProcessDefinition(
            chain_order=("가", "나"),
            transitions={"가": ("가", "나"), "나": ()},
            disposition_tags=("나",),
        )


def test_custom_table_rejects_missing_vocabulary_entry() -> None:
    with pytest.raises(ValueError, match="missing stages"):
        ProcessDefinition(chain_order=("가", "나"), transitions={"가": ("나",)})


def test_duplicate_vocabulary_is_loud() -> None:
    with pytest.raises(ValueError, match="duplicates"):
        ProcessDefinition(chain_order=("가", "가"), transitions=None)


def test_every_tag_of_the_work_branch_reaches_the_disposition_layer() -> None:
    # 작업 갈래는 어느 칸에서 출발해도 종단에 닿는다 — 종단 자신도 참이다
    # (반사적: 처분이 서는 자리가 곧 거기다). 뿌리는 두 갈래를 다 갖지만
    # «하나라도 닿으면» 참이라 여기 함께 선다.
    definition = legacy_default()
    for tag in definition.chain_order():
        if tag in ("idea", "probe", "potential_problem"):
            continue
        assert definition.can_reach_disposition(tag)


def test_warehouse_branch_cannot_reach_the_disposition_layer() -> None:
    """창고 갈래는 반성에 닿지 못한다 — 닫힘이 표현되지 않는다는 뜻."""
    definition = warehouse_definition()
    assert not definition.can_reach_disposition(WAREHOUSE)
    # 같은 표의 작업 갈래는 그대로 사슬이다.
    assert definition.can_reach_disposition(CONCEPT)
    assert definition.can_reach_disposition(REFLECTION)
    # 뿌리는 두 갈래를 다 갖지만 «하나라도 닿으면» 참이다.
    assert definition.can_reach_disposition(definition.root_tag())


def test_self_transition_stands_where_the_chain_gives_no_guarantee() -> None:
    """반성에 못 닿는 갈래의 자기 중첩은 규칙 위반이 아니라 그 갈래의 성질."""
    definition = warehouse_definition()
    assert definition.allows(WAREHOUSE, WAREHOUSE)
    assert definition.allowed_from(WAREHOUSE) == (WAREHOUSE,)
    # 자기 루프가 있어도 종단 판정은 그대로다(나가는 전이가 0이 아니다).
    assert not definition.is_terminal(WAREHOUSE)


def test_self_transition_is_refused_when_the_branch_also_reaches_reflection(
) -> None:
    # 자기 전이 + 처분 도달을 겸하면 사슬의 보증이 살아 있다 — 거절.
    with pytest.raises(ValueError, match="self transition"):
        ProcessDefinition(
            chain_order=("project", "메모", "reflection"),
            transitions={
                "project": ("메모",),
                "메모": ("메모", "reflection"),
                "reflection": (),
            },
            disposition_tags=("reflection",),
        )


def test_identity_is_the_table_not_where_it_came_from() -> None:
    """동일성의 눈금은 «어디서 왔는가»가 아니라 «표가 같은가»다.

    도구 설명의 갈림이 이 판정을 읽으므로, 기본 사슬을 그대로 다시 적어 준
    정의는 기본과 **같은 정의**여야 한다 — 아니면 같은 표를 세운 저장소가
    도메인 파일의 유무만으로 다른 문면을 받는다.
    """
    assert is_default(legacy_default())
    restated = ProcessDefinition(
        chain_order=list(DEFAULT_CHAIN_ORDER),
        transitions={
            parent: list(children)
            for parent, children in DEFAULT_TRANSITIONS.items()
        },
        disposition_tags=["reflection"],
        unconfirmed_tags=["idea", "potential_problem"],
        observed_tags=["probe"],
    )
    assert is_default(restated)
    assert restated.equals(legacy_default())
    assert is_default(legacy_default())


def test_the_dogfood_domain_file_now_restates_the_default() -> None:
    """dogfood 배선(`.ln_context/domain.json`)의 표를 **낱말 그대로** 적은 것이
    기본과 같은 정의다 — 창고 갈래가 기본에 내장됐다는 것의 실물 눈금.

    상수를 들여쓰지 않고 문자열로 적는 것이 요점이다: 기본 표가 이 꼴에서
    벗어나면 여기서 잡힌다(주입 파일 쪽은 못 따라오므로).
    """
    dogfood = ProcessDefinition(
        chain_order=(
            "project",
            "generation",
            "idea",
            "probe",
            "potential_problem",
            "concept",
            "structure",
            "behaviour",
            "implementation",
            "integration",
            "reflection",
        ),
        transitions={
            "project": ("generation", "idea", "probe", "potential_problem"),
            "generation": ("concept",),
            "idea": ("idea",),
            "probe": ("probe",),
            "potential_problem": ("potential_problem",),
            "concept": ("structure", "concept"),
            "structure": ("behaviour",),
            "behaviour": ("implementation",),
            "implementation": ("integration",),
            "integration": ("reflection",),
            "reflection": (),
        },
        disposition_tags=("reflection",),
        unconfirmed_tags=("idea", "potential_problem"),
        observed_tags=("probe",),
    )
    assert is_default(dogfood)
    assert dogfood.embeds(legacy_default())


def test_a_widened_vocabulary_is_no_longer_the_default() -> None:
    """어휘가 하나만 늘어도 다른 정의다 — 다른 창고 어휘를 쓴 표가 그렇다."""
    widened = warehouse_definition()
    assert not is_default(widened)
    assert not widened.equals(legacy_default())
    # 처분 어휘·처분 층도 동일성의 성분이다(표만 같고 닫힘이 다르면 다른 표다).
    other_disposition = ProcessDefinition(
        DEFAULT_CHAIN_ORDER, DEFAULT_TRANSITIONS, disposition_tags=("reflection",),
        unconfirmed_tags=("idea", "potential_problem"), observed_tags=("probe",),
        disposition_vocabulary=("done",),
    )
    assert not is_default(other_disposition)


# ------------------------------------------------ 신뢰 수준


def test_the_default_definition_declares_idea_probe_and_potential_problem() -> None:
    """기본 정의는 idea·potential_problem을 unconfirmed, probe를 observed로 선언한다."""
    definition = legacy_default()
    assert definition.reliability_level_of("idea") == "unconfirmed"
    assert definition.reliability_level_of("probe") == "observed"
    assert definition.reliability_level_of("potential_problem") == "unconfirmed"
    for tag in definition.chain_order():
        if tag not in ("idea", "probe", "potential_problem"):
            assert definition.reliability_level_of(tag) is None
    assert definition.unconfirmed_tags() == ("idea", "potential_problem")
    assert definition.observed_tags() == ("probe",)


def test_the_level_is_not_inferred_from_the_branch_shape() -> None:
    """창고 갈래라도 선언이 없으면 수준이 없다 — 다른 도메인의 창고는 정본일 수 있다."""
    definition = warehouse_definition()
    assert not definition.can_reach_disposition(WAREHOUSE)
    assert definition.reliability_level_of(WAREHOUSE) is None
    assert definition.unconfirmed_tags() == ()
    assert definition.observed_tags() == ()


def test_equality_compares_the_level_lists() -> None:
    """같은 표라도 수준 선언이 다르면 다른 정의다 — 내장 판정도 같다."""
    table = {
        parent: list(children)
        for parent, children in DEFAULT_TRANSITIONS.items()
    }
    without = ProcessDefinition(list(DEFAULT_CHAIN_ORDER), table, disposition_tags=("reflection",))
    swapped = ProcessDefinition(
        list(DEFAULT_CHAIN_ORDER),
        table,
        unconfirmed_tags=["probe"],
        observed_tags=["idea"],
    )
    for other in (without, swapped):
        assert not other.equals(legacy_default())
        assert not is_default(other)
        assert not other.embeds(legacy_default())


def test_a_stage_in_both_lists_is_refused_by_name() -> None:
    with pytest.raises(ValueError) as raised:
        ProcessDefinition(
            list(DEFAULT_CHAIN_ORDER),
            dict(DEFAULT_TRANSITIONS),
            unconfirmed_tags=["idea", "probe"],
            observed_tags=["probe", "idea"],
        )
    assert "['idea', 'probe']" in str(raised.value)


def test_a_level_stage_outside_the_vocabulary_is_refused_by_name() -> None:
    with pytest.raises(ValueError) as raised:
        ProcessDefinition(
            list(DEFAULT_CHAIN_ORDER),
            dict(DEFAULT_TRANSITIONS),
            observed_tags=["measurement"],
        )
    assert "observed_tags" in str(raised.value)
    assert "measurement" in str(raised.value)
