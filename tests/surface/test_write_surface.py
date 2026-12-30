"""쓰기 표면 — 계약 §4의 시나리오 넷을 **표면 e2e**로.

요청 dict를 넣고 응답 dict를 받는다. op을 직접 ``apply`` 하지 않는 것이 이
무대의 전부다 — 표면·큐·검증·간선·색인이 실제로 한 줄로 이어지는지가 과녁이다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
    index_nos,
)

from lncontext.interface_text import (
    ABSENCE_DRAFT_CANCELLED,
    DRAFT_STATE_OPEN,
    ROOT_NODE_NO,
    EXPECTED_NON_BLANK,
    EXPECTED_REQUIRED,
    REASON_EMBEDDER_UNAVAILABLE,
    REASON_SUBTREE_HAS_VERDICT,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
    REFUSAL_RETRY_SAME,
    REFUSAL_USE_OTHER_TOOL,
)
from lncontextservice.surface import drift_measurement

_FULL_LADDER = (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION)


# ------------------------------------------------------------ 시나리오 A


def test_scenario_a_descends_and_subdivides(stage: SurfaceStage) -> None:
    """정상 하강 + **단계 내 세분은 형제 + 병립(보완)**이다(계약)."""
    concept = stage.number_of("컨셉 A", CONCEPT)
    design = stage.number_of("설계 S", STRUCTURE, concept)

    # 3항 — 같은 부모(A) 아래 형제 추가 + 보완 지정. 자기 전이가 아니다.
    first = stage.plant(
        "설계 S1", STRUCTURE, concept, responses={design: "complements"}
    )
    assert first["ok"], first
    assert first["result"]["sibling_complement_nos"] == [design]
    assert first["result"]["stage_tag"] == STRUCTURE

    second = stage.plant(
        "설계 S2", STRUCTURE, concept, responses={design: "complements"}
    )
    assert second["ok"], second
    assert second["result"]["sibling_complement_nos"] == [design]

    # 4~5항 — S1 아래로 사다리를 채우고 종단에 매듭(처분=완료).
    rungs = stage.ladder(first["result"]["node_no"], prefix="A")
    closed = stage.plant(
        "A 매듭", REFLECTION, rungs[-1], verdict="done"
    )
    assert closed["ok"], closed

    # 6항 — 그 사슬이 계층구조에서 닫힌다.
    tree = stage.read.get_subtree({"subtree_root_no": concept})
    assert tree["ok"], tree
    rows = {row["node_no"]: row for row in tree["result"]["rows"]}
    assert rows[first["result"]["node_no"]]["state_tag"] == "resolved"
    # S·S2는 각자의 사슬로 각자 닫는다 — 보완으로 전파되지 않는다.
    assert rows[design]["state_tag"] == "open"
    assert rows[second["result"]["node_no"]]["state_tag"] == "open"


# ------------------------------------------------------------ 시나리오 B


def test_scenario_b_early_retirement_is_refused_then_laddered(
    stage: SurfaceStage,
) -> None:
    """조기 은퇴 — 매듭 직행은 loud 거절이고 **허용 전이 전량**이 실린다."""
    concept = stage.number_of("컨셉 B", CONCEPT)

    straight = stage.draft("성립 불가 결론", REFLECTION, concept)
    assert not straight["ok"], straight
    fault = next(
        one
        for one in straight["rejection"]["faults"]
        if "parent_stage_tag" in one
    )
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["parent_stage_tag"] == CONCEPT
    assert fault["actual"] == REFLECTION
    # «그럼 무엇이 되는가» — 허용 전이 전량이 값으로 실린다(사다리 강제의 실물).
    assert STRUCTURE in fault["expected"]

    # 사다리를 채우면 같은 매듭이 선다 — 비용이 비싼 것은 의도다.
    rungs = stage.ladder(concept, _FULL_LADDER, prefix="B")
    verdict = stage.plant(
        "성립 불가 결론", REFLECTION, rungs[-1], verdict="done"
    )
    assert verdict["ok"], verdict
    assert stage.read.get_unresolved_leaves({"subtree_root_no": concept})["result"][
        "empty_flag"
    ]


# ------------------------------------------------------------ 시나리오 C


def test_scenario_c_the_supersede_door_migrates_children(
    stage: SurfaceStage,
) -> None:
    """반성 복귀 → 대체 — **이행된 자식 수**가 재배선의 유일한 표면이다.

    ★후계는 **먼저 잎으로 등록되고** 그 다음에 대체 문이 관계를 눕힌다
    (등록이 겸하던 대체 인자가 걷혔다).
    """
    concept = stage.number_of("컨셉 C", CONCEPT)
    design = stage.number_of("설계 B", STRUCTURE, concept)
    behaviour = stage.number_of("동작 C", BEHAVIOUR, design)
    built = stage.number_of("구현 D", IMPLEMENTATION, behaviour)
    integrated = stage.number_of("통합 E", INTEGRATION, built)
    verdict = stage.number_of(
        "모순 매듭", REFLECTION, integrated, verdict="changed"
    )
    other = stage.number_of("동작 C2", BEHAVIOUR, design)
    successor = stage.number_of("설계 B′", STRUCTURE, concept)

    retired = stage.supersede(design, successor, verdict)

    assert retired["ok"], retired
    assert retired["result"]["target_no"] == design
    assert retired["result"]["successor_no"] == successor
    # 자식(동작 C2)이 말없이 재배선됐다 — 그 사실이 응답에 실린다. 근거(매듭)를
    # 품은 가지(동작 C)는 물러난 설계 아래 남는다.
    assert retired["result"]["migrated_children"] == 1
    assert retired["result"]["kept_child_no"] == behaviour
    assert stage.read.get_nodes({"node_nos": [other]})["result"]["entries"][0][
        "item"
    ]["current_parent_no"] == successor

    # 물러난 몸체는 사라지지 않는다 — 핀포인트가 상태 전부를 답한다.
    answered = stage.read.get_nodes({"node_nos": [design]})
    assert answered["ok"], answered
    entry = answered["result"]["entries"][0]
    assert entry["kind_tag"] == "current"
    assert entry["item"]["node_state"]["superseded_flag"] is True
    assert entry["item"]["node_state"]["successor_no"] == successor
    assert entry["item"]["node_state"]["supersession_reason_no"] == verdict


def test_the_commit_doors_reject_a_supersession_argument(
    stage: SurfaceStage,
) -> None:
    """★확정에는 대체 인자가 없다 — 선언 밖 키로 죽는다.

    형식층의 «선언 밖 키» 거절은 옛 인자를 기억하는 부르는 쪽에게 그 칸이
    사라졌다는 사실을 그 자리에서 말해 준다(조용히 버리면 «보냈는데 아무
    일도 안 일어난» 자리가 된다).
    """
    concept = stage.number_of("컨셉 C2", CONCEPT)
    design = stage.number_of("설계 B", STRUCTURE, concept)
    verdict = stage.verdict_under(design)
    opened = stage.draft("설계 B′", STRUCTURE, concept)
    assert opened["ok"], opened

    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "설계 B′",
            "body_text": "설계 B′의 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
            "supersession": {
                "node_no": design,
                "reason_no": verdict,
            },
        }
    )

    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "supersession"
    assert stage.read.get_nodes({"node_nos": [design]})["result"]["entries"][
        0
    ]["item"]["node_state"].get("superseded_flag", False) is False


# ------------------------------------------------------------ 시나리오 D


def test_scenario_d_complement_and_independent_addition(
    stage: SurfaceStage,
) -> None:
    """보완 ⊥ 독립적 추가 — **무간선이 그 관계의 표현**이다."""
    concept = stage.number_of("컨셉 D", CONCEPT)
    first = stage.number_of("구성요소 S1", STRUCTURE, concept)

    complemented = stage.plant(
        "구성요소 S3", STRUCTURE, concept, responses={first: "complements"}
    )
    assert complemented["ok"], complemented
    assert complemented["result"]["sibling_complement_nos"] == [first]
    # 인용 0은 «빈 목록»이 아니라 **계수 칸**이 말한다 — 안 눕은
    # 간선은 목록의 자리를 차지하지 않되, 0이라는 사실은 조용해지지 않는다.
    assert "cited_nos" not in complemented["result"]
    assert complemented["result"]["citation_count"] == 0
    assert complemented["result"]["complement_count"] == 1

    # «무관» = 봤고 관계없음 — 간선은 안 눕고 사건에만 남는다.
    independent = stage.plant(
        "구성요소 S4", STRUCTURE, concept, responses={first: "unrelated"}
    )
    assert independent["ok"], independent
    assert "sibling_complement_nos" not in independent["result"]
    assert "cited_nos" not in independent["result"]
    # 간선이 하나도 안 눕었다는 사실은 계수 둘이 진다 — 목록이 빠져도 조용해지지
    # 않는다(:func:`_dense` 는 0을 빼지 않는다).
    assert independent["result"]["citation_count"] == 0
    assert independent["result"]["complement_count"] == 0

    # 확정은 «관련» 답을 받지 않는다 — related 연결은 옛 저장소에만 있고
    # (무대가 재현한다) 이 확정의 응답에는 related_nos도 인용도 서지 않는다.
    related = stage.plant(
        "구성요소 S5", STRUCTURE, concept, responses={first: "related"}
    )
    assert related["ok"], related
    assert "related_nos" not in related["result"]
    assert "cited_nos" not in related["result"]
    assert related["result"]["citation_count"] == 0


def test_a_named_complement_travels_the_wire_and_lays_the_edge(
    stage: SurfaceStage,
) -> None:
    """명시 병립 지정이 선언·검증·간선·읽기까지 한 줄로 이어진다.

    대면에 안 뜬 형제에 병립을 놓는 길이라(그 «안 뜸» 자체는 폭 정책이 작은
    모집단에서 사실상 전량을 고르므로 본체 시험이 증명한다) 여기서 보는 것은
    **인자가 실제로 그 간선이 되는가**다.
    """
    concept = stage.number_of("컨셉 G", CONCEPT)
    first = stage.number_of("구성요소 T1", STRUCTURE, concept)

    opened = stage.draft("구성요소 T2", STRUCTURE, concept)
    assert opened["ok"], opened
    registered = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "구성요소 T2",
            "body_text": "구성요소 T2의 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
            "sibling_complement_nos": [first],
            "author_text": "시험",
        }
    )

    assert registered["ok"], registered
    assert registered["result"]["sibling_complement_nos"] == [first]
    # 읽기 쪽에서 «보완 형제»로 되읽힌다 — 응답한 것과 같은 간선이다.
    seen = stage.read.get_nodes({"node_nos": [first]})
    assert seen["ok"], seen
    state = seen["result"]["entries"][0]["item"]["node_state"]
    assert registered["result"]["node_no"] in state["complements"]


def test_a_named_complement_in_another_place_is_refused_loudly(
    stage: SurfaceStage,
) -> None:
    """지목한 길도 R21의 같은 문을 지난다 — 문면이 깨진 조건을 싣는다."""
    concept = stage.number_of("컨셉 H", CONCEPT)
    other = stage.number_of("컨셉 I", CONCEPT)
    elsewhere = stage.number_of("남의 설계", STRUCTURE, other)

    opened = stage.draft("구성요소 U1", STRUCTURE, concept)
    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "구성요소 U1",
            "body_text": "구성요소 U1의 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
            "sibling_complement_nos": [elsewhere],
        }
    )

    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["argument_name"] == "sibling_complement_nos"
    assert fault["expected"]["parent_no"] == other
    assert fault["actual"]["parent_no"] == concept


# ------------------------------------------------------------ 대면


def test_reservation_meets_the_siblings_the_search_ranked(
    stage: SurfaceStage,
) -> None:
    """계층 대면 — 같은 부모 아래 같은 stage 형제는 옆 칸의 위치 열에 선다.

    옛 판에서는 형제도 유사도 검색과 같은 눈금으로 경쟁했다. 지금은 아래 stage일수록
    tree 위치가 중요하므로, 형제는 유사도 칸이 아니라 형제 칸에 번호 차례로 서고 본문을 입지
    않는다. 부모 concept은 위 칸에 서고, 그 본문은 형제를 세울 때의 대면이 이미 건넸으므로 번호로
    접힌다. 제시 집합(R10의 재료)은 칸들의 합집합이고, 계수는 «상위의 현재 자식»을 센다.
    """
    concept = stage.number_of("컨셉 E", CONCEPT)
    first = stage.number_of("형제 하나", STRUCTURE, concept)
    second = stage.number_of("형제 둘", STRUCTURE, concept)

    opened = stage.draft("형제 셋", STRUCTURE, concept)
    assert opened["ok"], opened
    confrontation = opened["result"]["similarity_report"]
    assert index_nos(confrontation["sibling_nos"]) == [first, second]
    # 카드 예산이 0인 무대라 형제의 내용 줄은 없고, 위치는 sibling_nos가 나른다.
    rows = {row["node_no"] for row in confrontation.get("listed_nodes", [])}
    assert not rows & {first, second}
    assert first not in [hit["node_no"] for hit in confrontation.get("similar_nodes", [])]
    assert concept in index_nos(confrontation["already_shown_nos"])
    assert confrontation["sibling_count"] == 2


def test_responding_about_an_unpresented_number_is_refused(
    stage: SurfaceStage,
) -> None:
    """R10 — 본 적 없는 번호에 답할 수 없다. 설계 뒤로 확정 문은 관계 답 인자 자체를
    받지 않으므로, 표면에서는 그 인자가 선언 밖 인자로 먼저 거절된다(본체의 R10은 test_register_op가 잰다).

    과녁을 **물러난 항목**으로 고른 것이 요점이다: 폭 정책의 최소 보장(least)이
    작은 모집단에서는 사실상 전량을 제시하므로, «제시되지 않은 번호»가 실제로
    생기는 자리는 모집단 밖 — 즉 물러난 몸체다(«검색 가능 현행»).
    """
    concept = stage.number_of("컨셉 F", CONCEPT)
    design = stage.number_of("설계 B", STRUCTURE, concept)
    verdict = stage.verdict_under(design)
    heir = stage.number_of("설계 B′", STRUCTURE, concept)
    retired = stage.supersede(design, heir, verdict)
    assert retired["ok"], retired

    # design은 색인에서 철거됐고 형제 동반에서도 빠진다 — 제시될 수 없다.
    # 제시 전량 = 히트의 번호 ∪ 접힌 번호이므로 둘 다에 없어야 한다([58]).
    opened = stage.draft("설계 B″", STRUCTURE, concept)
    confrontation = opened["result"]["similarity_report"]
    assert design not in [
        hit["node_no"] for hit in confrontation.get("similar_nodes", [])
    ]
    assert design not in index_nos(confrontation.get("already_shown_nos", []))
    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "설계 B″",
            "body_text": "설계 B″의 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
            "relation_tag_by_no": {str(design): "unrelated"},
        }
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["argument_name"] == "relation_tag_by_no"
    assert fault["actual"] == ["relation_tag_by_no"]


# ------------------------------------------------------------ 형식층


def test_unknown_key_is_refused_loudly(stage: SurfaceStage) -> None:
    """— 선언 밖 키는 조용히 버려지지 않는다."""
    refused = stage.write.create_draft(
        {
            "summary_text": "요지",
            "body_text": "본문",
            "stage_name": CONCEPT,
            "parnet_no": 3,  # 오타
        }
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "parnet_no"
    assert fault["actual"] == ["parnet_no"]
    # «그럼 무엇이 되는가» — 선언 전량이 실린다.
    assert "parent_no" in fault["expected"]


def test_missing_required_key_is_refused(stage: SurfaceStage) -> None:
    refused = stage.write.create_draft(
        {"summary_text": "요지", "stage_name": CONCEPT}
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "body_text"
    assert fault["expected"] == EXPECTED_REQUIRED


def test_wrong_kind_is_refused_not_coerced(stage: SurfaceStage) -> None:
    """«12» → 12로 억지로 바꾸지 않는다 — 오해가 저장된 사실이 되지 않게."""
    refused = stage.write.create_draft(
        {
            "summary_text": "요지",
            "body_text": "본문",
            "stage_name": CONCEPT,
            "parent_no": "3",
        }
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert (fault["argument_name"], fault["expected"], fault["actual"]) == (
        "parent_no",
        "integer",
        "string",
    )


def test_gist_over_the_cap_is_refused_not_truncated(
    stage: SurfaceStage,
) -> None:
    """요지 상한 120자 — 넘친 만큼 잘라 받지 않는다."""
    refused = stage.write.create_draft(
        {
            "summary_text": "가" * 121,
            "body_text": "본문",
            "stage_name": CONCEPT,
            "parent_no": ROOT_NODE_NO,
        }
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "summary_text"
    assert fault["expected"] == {"max_chars": 120}
    assert fault["actual"] == 121


# ------------------------------------------------------------ 삭제(잠김)


# ------------------------------------------------------------ 취소


def test_discarding_closes_an_open_draft(stage: SurfaceStage) -> None:
    opened = stage.draft("접을 것", CONCEPT)
    number = opened["result"]["draft_no"]
    cancelled = stage.write.discard_draft(
        {"draft_no": number, "reason_text": "already_covered", "duplicate_of_no": 0}
    )
    assert cancelled["ok"], cancelled

    # 번호는 재사용되지 않는다 — 구멍의 사유가 **상태 토큰으로** 노출되고,
    # 그 자리에서 어디로 가면 되는지도 값으로 선다.
    entry = stage.read.get_nodes({"node_nos": [number]})["result"]["entries"][0]
    assert entry["kind_tag"] == "absent"
    assert entry["absence_state"] == ABSENCE_DRAFT_CANCELLED
    assert entry["next_tool"]


def test_discarding_without_a_reason_is_refused(stage: SurfaceStage) -> None:
    """사유 열은 «중복의 자석» 집계의 유일한 재료다."""
    opened = stage.draft("접을 것", CONCEPT)
    refused = stage.write.discard_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "reason_text": "   ",
        }
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "reason_text"
    assert fault["expected"] == EXPECTED_NON_BLANK


# ------------------------------------------------------------ 등록 표류


def test_drift_over_the_threshold_is_refused_with_a_fresh_confrontation(
    stage: SurfaceStage,
) -> None:
    """— 벌이 아니라 **한 바퀴 더 도는 문**이다(예약은 살아 있다)."""
    concept = stage.number_of("표류 컨셉", CONCEPT)
    opened = stage.draft(
        "설계", STRUCTURE, concept, body="가나다 라마바 사아자 차카타"
    )
    number = opened["result"]["draft_no"]

    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": number,
            "summary_text": "설계",
            "body_text": "전혀 다른 글 완전히 딴판 새로운 내용 갈아엎음",
            "stage_name": STRUCTURE,
            "parent_no": concept,
        }
    )
    assert not refused["ok"], refused
    fault = next(
        one
        for one in refused["rejection"]["faults"]
        if one["code"] == REFUSAL_RETRY_SAME
    )
    assert fault["draft_no"] == number
    # 확정 내용으로 **재대면한 결과**가 거절에 동반된다.
    assert "similar_nodes" in fault

    # ★거절이 가리킨 «그대로 다시»가 실제로 성립한다(버그 고침):
    #   재대면이 제출 본문을 baseline으로 앉혔으므로 **같은 호출**이 지난다.
    accepted = stage.write.modify_and_commit_draft(
        {
            "draft_no": number,
            "summary_text": "설계",
            "body_text": "전혀 다른 글 완전히 딴판 새로운 내용 갈아엎음",
            "stage_name": STRUCTURE,
            "parent_no": concept,
        }
    )
    assert accepted["ok"], accepted
    assert accepted["result"]["node_no"] == number


def test_an_unchanged_body_needs_no_measurement(stage: SurfaceStage) -> None:
    """바이트 동일 = 표류 0 — 임베더를 부르지도 않는다."""
    concept = stage.number_of("무표류 컨셉", CONCEPT)
    opened = stage.draft("설계", STRUCTURE, concept)
    before = stage.embedder.calls
    registered = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "설계",
            "body_text": "설계의 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
        }
    )
    assert registered["ok"], registered
    # 색인 편입 한 번은 부른다 — 계량이 그 위에 얹히지 않았음을 본다.
    assert stage.embedder.calls - before <= 1


# ------------------------------------------------- 고정 꼴의 등록 두 문


def test_reserved_registration_has_no_content_arguments(
    stage: SurfaceStage,
) -> None:
    """예약본 문에는 내용 모드가 없다 — 내용 인자는 선언 밖이라 바로 거절된다."""
    concept = stage.number_of("고정 꼴 컨셉", CONCEPT)
    opened = stage.draft("설계", STRUCTURE, concept)

    refused = stage.write.commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "body_text": "그래도 다듬은 본문",
            "parent_no": concept,
        }
    )

    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "body_text"
    assert "body_text" not in fault["expected"]


def test_edited_registration_requires_all_content_in_its_schema(
    stage: SurfaceStage,
) -> None:
    """편집본 문의 필수 집합은 호출마다 같다 — 내용 셋 모두 스키마 필수다."""
    concept = stage.number_of("결손 컨셉", CONCEPT)
    opened = stage.draft("설계", STRUCTURE, concept)

    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": concept,
        }
    )

    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["expected"] == EXPECTED_REQUIRED
    assert fault["argument_name"] in (
        "summary_text",
        "body_text",
        "stage_tag",
    )


def test_reserved_registration_never_touches_the_drift_measurement(
    stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """본문이 구성상 예약과 같으므로 계량의 재료를 떠 올 일조차 없다.

    스텁이 «불리면 터지는» 꼴이라 «안 불렸다»가 증명된다 — 임베더 호출 수로
    세면 색인 편입분과 섞여 과녁이 흐려진다.
    """
    concept = stage.number_of("생략 컨셉", CONCEPT)
    opened = stage.draft("설계", STRUCTURE, concept, body="예약 때의 본문")

    def _forbidden(reservation_no: int) -> object:
        raise AssertionError("예약본 그대로 확정에서 표류 계량 재료를 떠 왔다")

    monkeypatch.setattr(
        drift_measurement, "ReservedBodyProbe", _forbidden
    )

    registered = stage.write.commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": concept,
        }
    )

    assert registered["ok"], registered
    item_no = registered["result"]["node_no"]
    assert registered["result"]["stage_tag"] == STRUCTURE
    laid = stage.read.get_nodes({"node_nos": [item_no]})["result"]["entries"][0]
    assert laid["item"]["summary_text"] == "설계"
    assert laid["item"]["body_text"] == "예약 때의 본문"


def test_a_dead_embedder_refuses_loudly_instead_of_skipping_the_check(
    stage: SurfaceStage,
) -> None:
    """— 검증을 조용히 끄지 않는다. 0으로 채우지도 않는다."""
    concept = stage.number_of("사망 컨셉", CONCEPT)
    opened = stage.draft("설계", STRUCTURE, concept, body="원래 본문")
    stage.embedder.fails = True
    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "설계",
            "body_text": "아주 다른 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
        }
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_EMBEDDER_UNAVAILABLE
    assert "EmbeddingError" in fault["detail"]


def test_a_restarted_server_refuses_reserved_registration_and_keeps_the_reservation(
    tmp_path: Path,
) -> None:
    """확정 재료는 서버 수명의 메모리다 — 재기동은 그 재료만 잃는다.

    예약은 원장에 살아 있으므로 «취소됐다»가 아니라 «본문이 이 수명에 없다»가
    그 자리의 사실이고, 다음 문은 **같은 문**이다(내용을 실어 다시).
    """
    database = str(tmp_path / "vault.sqlite3")
    opener = SurfaceStage(database)
    try:
        concept = opener.number_of("재기동 컨셉", CONCEPT)
        opened = opener.draft(
            "설계", STRUCTURE, concept, body="예약 때의 본문"
        )
        number = opened["result"]["draft_no"]
    finally:
        opener.close()

    reborn = SurfaceStage(database)
    try:
        refused = reborn.write.commit_draft(
            {
                "draft_no": number,
                "parent_no": concept,
            }
        )
        assert not refused["ok"], refused
        fault = refused["rejection"]["faults"][0]
        assert fault["code"] == REFUSAL_USE_OTHER_TOOL
        assert fault["tool"] == "modify_and_commit_draft"
        assert fault["draft_state"] == DRAFT_STATE_OPEN
        assert fault["arguments"] == {"draft_no": number}

        # 내용을 실어 보내도 한 바퀴는 더 돈다 — 표류를 잴 기준이 없어서다.
        carried = {
            "draft_no": number,
            "summary_text": "설계",
            "body_text": "예약 때의 본문",
            "stage_name": STRUCTURE,
            "parent_no": concept,
        }
        again = reborn.write.modify_and_commit_draft(carried)
        assert not again["ok"], again
        drifted = next(
            one
            for one in again["rejection"]["faults"]
            if one["code"] == REFUSAL_RETRY_SAME
        )
        assert drifted["draft_no"] == number
        assert "similar_nodes" in drifted

        # 그 재대면이 기준을 세웠으므로 같은 요청이 그대로 선다.
        accepted = reborn.write.modify_and_commit_draft(carried)
        assert accepted["ok"], accepted
        assert accepted["result"]["node_no"] == number
    finally:
        reborn.close()


# ------------------------------------------------- 판정으로 닫는 두 문


def test_a_verdict_door_closes_the_chain_it_hangs_under(
    stage: SurfaceStage,
) -> None:
    """★판정 문으로 닫으면 사슬이 실제로 닫히고 처분은 done 이다.

    판정 값 인자는 없다 — 어느 문으로 왔는가가 처분 유무를 정한다.
    """
    concept = stage.number_of("판정 컨셉", CONCEPT)
    rungs = stage.ladder(concept, _FULL_LADDER, prefix="판정")
    opened = stage.draft("판정 잎", REFLECTION, rungs[-1])
    assert opened["ok"], opened

    closed = stage.write.commit_draft_as_verdict(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": rungs[-1],
            "author_text": "시험",
        }
    )

    assert closed["ok"], closed
    assert closed["result"]["stage_tag"] == REFLECTION
    assert _verdict_of(stage, closed["result"]["node_no"]) == "done"
    empty = stage.read.get_unresolved_leaves({"subtree_root_no": concept})
    assert empty["ok"], empty
    assert empty["result"]["empty_flag"]


def test_the_plain_commit_doors_have_no_verdict_argument(
    stage: SurfaceStage,
) -> None:
    """일반 확정 둘에 판정을 보내면 **선언 밖 키**로 그 자리에서 죽는다."""
    concept = stage.number_of("무판정 컨셉", CONCEPT)
    rungs = stage.ladder(concept, _FULL_LADDER, prefix="무판정")

    for door, extra in (
        (stage.write.commit_draft, {}),
        (
            stage.write.modify_and_commit_draft,
            {
                "summary_text": "판정 잎",
                "body_text": "판정 잎의 본문",
                "stage_name": REFLECTION,
            },
        ),
    ):
        opened = stage.draft("판정 잎", REFLECTION, rungs[-1])
        assert opened["ok"], opened
        refused = door(
            {
                "draft_no": opened["result"]["draft_no"],
                "parent_no": rungs[-1],
                "verdict_tag": "done",
                **extra,
            }
        )
        assert not refused["ok"], refused
        fault = refused["rejection"]["faults"][0]
        assert fault["code"] == REFUSAL_FIX_ARGUMENT
        assert fault["argument_name"] == "verdict_tag"


def test_a_verdict_door_needs_a_layer_that_accepts_one(
    stage: SurfaceStage,
) -> None:
    """판정을 못 받는 층의 초안은 R13으로 거절된다 — 층의 어휘가 문면에 실린다."""
    generation = stage.generation()
    opened = stage.draft("판정 없는 층의 글", CONCEPT, generation)
    assert opened["ok"], opened

    refused = stage.write.commit_draft_as_verdict(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": generation,
        }
    )

    assert not refused["ok"], refused
    fault = next(
        one
        for one in refused["rejection"]["faults"]
        if one["code"] == REFUSAL_USE_OTHER_TOOL
    )
    assert fault["stage_tag"] == CONCEPT
    assert fault["tool"] == "commit_draft"
    assert REFLECTION in fault["expected"]


def test_the_verdict_doors_refuse_a_verdict_argument_as_undeclared(
    stage: SurfaceStage,
) -> None:
    """판정 값 칸은 선언되지 않는다 — 보내면 선언 밖 키로 죽는다."""
    concept = stage.number_of("어휘 컨셉", CONCEPT)
    rungs = stage.ladder(concept, _FULL_LADDER, prefix="어휘")

    for door, extra in (
        (stage.write.commit_draft_as_verdict, {}),
        (
            stage.write.modify_and_commit_draft_as_verdict,
            {
                "summary_text": "판정 잎",
                "body_text": "판정 잎의 본문",
                "stage_name": REFLECTION,
            },
        ),
    ):
        for value in ("done", "changed"):
            opened = stage.draft("판정 잎", REFLECTION, rungs[-1])
            assert opened["ok"], opened
            refused = door(
                {
                    "draft_no": opened["result"]["draft_no"],
                    "parent_no": rungs[-1],
                    "verdict_tag": value,
                    **extra,
                }
            )
            assert not refused["ok"], refused
            (fault,) = refused["rejection"]["faults"]
            assert fault["code"] == REFUSAL_FIX_ARGUMENT
            assert fault["argument_name"] == "verdict_tag"


def test_the_edited_verdict_door_records_done_without_an_argument(
    stage: SurfaceStage,
) -> None:
    concept = stage.number_of("고친 판정 컨셉", CONCEPT)
    rungs = stage.ladder(concept, _FULL_LADDER, prefix="고친판정")
    opened = stage.draft("판정 잎", REFLECTION, rungs[-1])
    assert opened["ok"], opened

    closed = stage.write.modify_and_commit_draft_as_verdict(
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "고친 판정 잎",
            "body_text": "고친 판정 잎의 본문",
            "stage_name": REFLECTION,
            "parent_no": rungs[-1],
        }
    )

    assert closed["ok"], closed
    assert _verdict_of(stage, closed["result"]["node_no"]) == "done"


def test_a_store_with_an_old_changed_verdict_reopens_and_reads_it(
    tmp_path: Path,
) -> None:
    """옛 저장의 changed 판 — 기동·읽기·지도가 지금처럼 지난다."""
    database = str(tmp_path / "vault.sqlite3")
    first = SurfaceStage(database)
    try:
        concept = first.number_of("옛 컨셉", CONCEPT)
        old = first.verdict_under(
            concept, _FULL_LADDER, verdict="changed", prefix="옛"
        )
    finally:
        first.close()

    reborn = SurfaceStage(database)
    try:
        assert _verdict_of(reborn, old) == "changed"
        leaves = reborn.read.get_unresolved_leaves(
            {"subtree_root_no": concept}
        )
        assert leaves["ok"], leaves
        assert leaves["result"]["empty_flag"]
    finally:
        reborn.close()


def _verdict_of(stage: SurfaceStage, node_no: int) -> object:
    """읽기 표면이 내는 그 node의 처분 — 저장 값 그대로다."""
    read = stage.read.get_nodes({"node_nos": [node_no]})
    assert read["ok"], read
    (entry,) = read["result"]["entries"]
    return entry["item"]["node_state"]["verdict_tag"]


# ------------------------------------------------------------ 이동


def test_moving_an_open_branch_reports_both_ends(
    stage: SurfaceStage,
) -> None:
    """— 잘못 매단 것은 지우는 게 아니라 옮긴다. 응답이 두 끝점을 싣는다."""
    here = stage.number_of("컨셉 H", CONCEPT)
    there = stage.number_of("컨셉 I", CONCEPT)
    design = stage.number_of("설계 R", STRUCTURE, here, body="설계 R의 본문")
    child = stage.number_of("동작 R", BEHAVIOUR, design)

    moved = stage.write.move_subtree_if_none_resolved(
        {
            "node_no": design,
            "new_parent_no": there,
            "expected_body_text": "설계 R의 본문",
            "reason_text": "H 갈래가 아니라 I 갈래의 논의였다",
            "author_text": "시험",
        }
    )

    assert moved["ok"], moved
    assert moved["result"] == {
        "node_no": design,
        "old_parent_no": here,
        "new_parent_no": there,
        "moved_subtree": 1,          # 자식 하나가 딸려 왔다.
        # 태그 칸 셋이 비어 있는 것이 «판이 서지 않았다»의 표면이다.
        "old_stage_tag": None,
        "new_stage_tag": None,
        "retag_ordinal": None,
        # 두 플래그가 «무엇이 실제로 눕었나»를 말한다.
        "moved_flag": True,
        "stage_changed_flag": False,
    }
    # 핀포인트가 (생성·현재)를 갈라 말한다 — 이사는 출생을 고쳐 쓰지 않는다.
    item = stage.read.get_nodes({"node_nos": [design]})["result"]["entries"][0][
        "item"
    ]
    state = item["node_state"]
    assert (state["born_parent_no"], item["current_parent_no"]) == (here, there)
    assert state["migrated_flag"] is True
    assert state.get("migration_reason_nos") is None, "재배치의 근거는 간선이 아니다"
    assert state["revision_count"] == 1, "판을 만들지 않는다(내용 무변경)"
    # 계층구조에서 가지째 옮겨 갔다.
    rows = stage.read.get_subtree({"subtree_root_no": there})["result"]["rows"]
    assert {row["node_no"] for row in rows} >= {design, child}
    # 이력 1단계가 그 사건을 **행위자의 동사**로 말한다.
    events = stage.read.get_changelog_of_node({"node_no": design})["result"]["events"]
    migration = next(one for one in events if one["kind_tag"] == "migration")
    assert migration["migration_kind_tag"] == "relocation"
    # 사유는 두 갈래 모두 필수이고, 판이 없는 갈래에서는 이 줄이 그것을
    # 나르는 유일한 자리다 — 옛 문면 대신 자유 산문 칸이 그대로
    # 그것이고, 그 칸이 비면 사건이 스스로 «왜가 없다»를 말한다.
    assert migration["reason_text"] == "H 갈래가 아니라 I 갈래의 논의였다"
    assert migration.get("validation_bypassed_flag", False) is False


def test_moving_a_concluded_branch_is_refused_with_the_verdict(
    stage: SurfaceStage,
) -> None:
    """닫힌 것은 역사라 그 자리에 남는다 — 거절이 그 판정 번호를 싣는다."""
    here = stage.number_of("컨셉 J", CONCEPT)
    there = stage.number_of("컨셉 K", CONCEPT)
    design = stage.number_of("설계 C", STRUCTURE, here, body="설계 C의 본문")
    verdict = stage.verdict_under(design)

    refused = stage.write.move_subtree_if_none_resolved(
        {
            "node_no": design,
            "new_parent_no": there,
            "expected_body_text": "설계 C의 본문",
            "reason_text": "닫힌 가지를 옮겨 보려 한다",
        }
    )

    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
    assert verdict in fault["verdict_node_nos"]
    # 아무것도 안 옮겨졌다.
    item = stage.read.get_nodes({"node_nos": [design]})["result"]["entries"][0][
        "item"
    ]
    assert item["current_parent_no"] == here


def test_moving_a_leaf_can_carry_the_stage_tag_too(
    stage: SurfaceStage,
) -> None:
    """— 옮기는 것은 «자리 = (부모, 층 태그)»다.

    「이건 컨셉인 줄 알았는데 항목 N에 대한 **구조설계**였다」의 왕복 하나.
    표면이 보는 것 넷: 새 태그로 전이가 판정되고 · 재분류 판이 하나 서고 ·
    지도가 새 층에서 그 항목을 말하고 · 이력이 두 줄로 답한다.
    """
    about = stage.number_of("항목 N", CONCEPT)
    stray = stage.number_of(
        "자리 모름", CONCEPT, body="자리 모를 때 적어 둔 본문"
    )
    reason = "무엇에 대한 것인지 모르는 채로 적어 두어 컨셉으로 세웠었다"

    moved = stage.write.move_leaf_to_other_stage(
        {
            "node_no": stray,
            "new_parent_no": about,
            "expected_body_text": "자리 모를 때 적어 둔 본문",
            "new_stage_name": STRUCTURE,
            "reason_text": reason,
            "author_text": "시험",
        }
    )

    assert moved["ok"], moved
    assert moved["result"]["old_stage_tag"] == CONCEPT
    assert moved["result"]["new_stage_tag"] == STRUCTURE
    assert moved["result"]["retag_ordinal"] == 2
    # 지도가 새 층에서 말한다 — 스코프·지도가 읽는 태그는 판 열의 계산이라
    # 사본이 없고, 그래서 낡을 자리도 없다.
    rows = stage.read.get_subtree({"subtree_root_no": about})["result"]["rows"]
    moved_row = next(row for row in rows if row["node_no"] == stray)
    assert moved_row["stage_tag"] == STRUCTURE
    # 검색 스코프도 같은 계산을 읽는다 — 색인은 안 건드렸는데도 층 한정이 따라온다
    # (색인이 태그 사본을 들고 있었다면 여기서 옛 층에 남아 있었을 것이다).
    found = stage.read.retrieve_nodes(
        {"query_text": "자리 모를 때 적어 둔 본문", "stage_names": [STRUCTURE]}
    )
    assert found["ok"], found
    assert stray in {hit["node_no"] for hit in found["result"]["similar_nodes"]}
    missing = stage.read.retrieve_nodes(
        {"query_text": "자리 모를 때 적어 둔 본문", "stage_names": [CONCEPT]}
    )
    # ★히트 줄이 아니라 **모집단**을 묻는다: 만난 번호 전량에도 없어야 스코프가
    #   실제로 걸러 낸 것이다 — 줄만 보면 «수명 장부가 접은 것»과 «스코프가 뺀
    #   것»이 구별되지 않는다(검색도 수명 장부를 문다).
    assert stray not in missing["result"].get("node_nos", [])
    # 이력 1단계에 두 줄 — 이행(어쩌다 여기 매달렸나) + 재분류(왜 성격이 바뀌었나).
    events = stage.read.get_changelog_of_node({"node_no": stray})["result"]["events"]
    migration = next(one for one in events if one["kind_tag"] == "migration")
    retag = next(one for one in events if one["verb_tag"] == "retag")
    assert migration["migration_kind_tag"] == "relocation"
    assert (retag["old_stage_tag"], retag["new_stage_tag"]) == (
        CONCEPT,
        STRUCTURE,
    )
    assert retag["note_text"] == reason
    # 사유가 실렸으므로 «왜가 빈 채로 눕은 판»이 아니다.
    assert retag.get("validation_bypassed_flag", False) is False
    # 내용은 그대로다 — 색인이 안 건드려졌음의 표면.
    item = stage.read.get_nodes({"node_nos": [stray]})["result"]["entries"][0][
        "item"
    ]
    assert item["body_text"] == "자리 모를 때 적어 둔 본문"
    assert item["node_state"]["revision_count"] == 2


def test_a_move_without_a_reason_is_refused_at_the_surface(
    stage: SurfaceStage,
) -> None:
    """사유는 **이동 두 문 모두** 필수다.

    빈 사유는 선언이 못 보는 병이라(선언은 «왔는가»까지만 본다) 표면이 문장
    으로 진다 — 상위만 옮기는 이사는 판을 안 세우므로 사유가 실릴 자리가
    이행 사건 하나뿐이고, 그것을 비우면 «왜 여기가 아니라 저기인가»가 어느
    창구로도 안 답해진다.
    """
    about = stage.number_of("항목 M", CONCEPT)
    stray = stage.number_of("자리 모름 둘", CONCEPT, body="둘째 본문")

    doors = (
        (stage.write.move_leaf_to_other_stage, {"new_stage_name": STRUCTURE}),
        (stage.write.move_subtree_if_none_resolved, {}),
    )
    for door, extra in doors:
        for blank in ({}, {"reason_text": ""}, {"reason_text": "   "}):
            refused = door(
                {
                    "node_no": stray,
                    "new_parent_no": about,
                    "expected_body_text": "둘째 본문",
                    **extra,
                    **blank,
                }
            )
            assert not refused["ok"], refused
            fault = refused["rejection"]["faults"][0]
            assert fault["code"] == REFUSAL_FIX_ARGUMENT
            assert fault["argument_name"] == "reason_text"
    # 아무것도 안 눕었다 — 부모도 태그도 그대로다.
    entry = stage.read.get_nodes({"node_nos": [stray]})["result"]["entries"][0]
    assert entry["item"]["node_state"]["revision_count"] == 1
    assert entry["item"]["stage_tag"] == CONCEPT


# ------------------------------------------------------------ 근거 잔손


def _reason_node(stage: SurfaceStage, prefix: str = "근거길") -> int:
    """근거가 될 판정 잎 하나 — **대상과 다른 가지**에.

    이 두 문은 덮음을 요구하지 않으므로 근거는 어디에 서 있어도 된다.
    다른 가지에 세우는 것이 요점이다: 대상 아래에 사다리를 놓으면 그 순간
    «열린 하위 0»(수정)과 «엄격 잎»(대체)이 그 자리에서 깨진다.
    """
    concept = stage.number_of(f"{prefix} 컨셉", CONCEPT)
    design = stage.number_of(f"{prefix} 설계", STRUCTURE, concept)
    return stage.verdict_under(design, prefix=prefix)


# ------------------------------------------------- 리프 한정 대체


def test_supersede_with_existing_hands_the_seat_over_without_a_revision(
    stage: SurfaceStage,
) -> None:
    """★표면 e2e — 대상이 검색 모집단에서 빠지고 핀포인트가 후계를 답한다."""
    verdict = _reason_node(stage)
    concept = stage.number_of("대체 컨셉", CONCEPT)
    target = stage.number_of(
        "설계 A", STRUCTURE, concept, body="흩어진 자리의 본문 마바사"
    )
    successor = stage.number_of(
        "설계 A′", STRUCTURE, concept, body="정본이 된 본문 마바사"
    )

    answered = stage.write.supersede_node_by_newer_leaf(
        {
            "node_no": target,
            "leaf_no": successor,
            "target_expected_body_text": "흩어진 자리의 본문 마바사",
            "successor_expected_body_text": "정본이 된 본문 마바사",
            "reason_no": verdict,
            "author_text": "시험",
        }
    )

    assert answered["ok"], answered
    # 응답은 **이 넷이 전부**다: 옛 «이행의 문면»이 지던 말은 이
    # 계수와 두 번호가 그대로 말하므로, 칸을 통째로 못박아 산문이 다시 끼어들
    # 자리를 남기지 않는다.
    assert answered["result"] == {
        "target_no": target,
        "successor_no": successor,
        "reason_no": verdict,
        "migrated_children": 0,
    }

    # 검색은 후계만 답한다 — 물러난 몸체는 모집단에서 빠진다.
    found = stage.read.retrieve_nodes({"query_text": "마바사"})
    assert found["ok"], found
    assert target not in found["result"].get("node_nos", ())
    assert successor in found["result"]["node_nos"]

    # 그러나 사라지지 않았다 — 핀포인트가 물러남과 후계를 답한다(도달의 문).
    entry = stage.read.get_nodes({"node_nos": [target]})["result"]["entries"][0]
    assert entry["kind_tag"] == "current"
    assert entry["item"]["node_state"]["superseded_flag"] is True
    assert entry["item"]["node_state"]["successor_no"] == successor
    assert entry["item"]["node_state"]["supersession_reason_no"] == verdict
    # 판은 서지 않았다 — 두 글 다 안 바뀌었고 바뀐 것은 관계다.
    assert entry["item"]["node_state"]["revision_count"] == 1


def test_superseding_a_branch_carries_its_children_over(
    stage: SurfaceStage,
) -> None:
    """★대상은 잎이 아니어도 된다 — 자식이 후계 아래로 간다."""
    verdict = _reason_node(stage)
    concept = stage.number_of("가지 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    child = stage.number_of("동작", BEHAVIOUR, target)
    successor = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")

    answered = stage.supersede(target, successor, verdict)

    assert answered["ok"], answered
    assert answered["result"]["migrated_children"] == 1
    item = stage.read.get_nodes({"node_nos": [child]})["result"]["entries"][
        0
    ]["item"]
    assert (item["node_state"]["born_parent_no"], item["current_parent_no"]) == (
        target,
        successor,
    )


def test_a_successor_that_already_leads_a_chain_is_refused(
    stage: SurfaceStage,
) -> None:
    """★후계에 자식이 있으면 두 사슬이 섞인다 — 잎으로 새로 쓰라고 답한다."""
    verdict = _reason_node(stage, prefix="후계길")
    concept = stage.number_of("후계 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    heir_child = stage.number_of("후계의 동작", BEHAVIOUR, successor)

    refused = stage.supersede(target, successor, verdict)

    assert not refused["ok"], refused
    fault = next(
        one
        for one in refused["rejection"]["faults"]
        if one["code"] == REFUSAL_COMMIT_FIRST
    )
    assert fault["argument_name"] == "leaf_no"
    assert heir_child in fault["child_nos"]


def test_one_successor_retires_two_leaves_through_the_wire(
    stage: SurfaceStage,
) -> None:
    """★다대일 — 같은 후계·같은 매듭이 잎 둘을 차례로 물린다(정상 사용)."""
    verdict = _reason_node(stage)
    concept = stage.number_of("다대일 컨셉", CONCEPT)
    first = stage.number_of("흩어진 가", STRUCTURE, concept, body="가의 본문")
    second = stage.number_of("흩어진 나", STRUCTURE, concept, body="나의 본문")
    successor = stage.number_of("한 정본", STRUCTURE, concept, body="정본의 본문")

    for target, body in ((first, "가의 본문"), (second, "나의 본문")):
        answered = stage.write.supersede_node_by_newer_leaf(
            {
                "node_no": target,
                "leaf_no": successor,
                "target_expected_body_text": body,
                "successor_expected_body_text": "정본의 본문",
                "reason_no": verdict,
            }
        )
        assert answered["ok"], answered

    entries = stage.read.get_nodes({"node_nos": [first, second, successor]})
    states = {
        one["item"]["node_no"]: one["item"]["node_state"]
        for one in entries["result"]["entries"]
    }
    assert states[first]["successor_no"] == successor
    assert states[second]["successor_no"] == successor
    assert states[successor].get("superseded_flag", False) is False
