"""읽기 표면 다섯 — 경계의 진술·좌표 거절·예산 천장 (~§12).

과녁 셋: ①0건은 거절이 아니라 **경계의 진술**을 실은 정상 응답이다 ②물어본
좌표·어휘가 성립하지 않으면 조용한 빈 목록이 아니라 loud 거절이다 ③부르는 쪽의
예산은 천장 이하로만 — 넘으면 깎지 않고 거절한다.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    STRUCTURE,
    SurfaceStage,
    changelog_rows,
)

from lncontext.body.number_ranges import unfolded
from lncontext.interface_text import (
    EXPECTED_ISO8601,
    NODE_STATE_ABSENT,
    REFUSAL_FIX_ARGUMENT,
)


# ------------------------------------------------------------ 유사도 검색


def test_retrieval_on_an_empty_store_states_the_boundary(
    stage: SurfaceStage,
) -> None:
    """— «볼 것이 0»과 «훑고 0»을 가르는 **경계의 값**이 정상 응답이다."""
    answered = stage.read.retrieve_nodes({"query_text": "아무것도 없는 주제"})
    assert answered["ok"], answered
    result = answered["result"]
    # 0건은 빈 목록이 아니라 **경계**로 답해진다 — 같은 사실을 구조로 다시
    # 싣지 않으므로 빈 목록의 키는 서지 않는다.
    assert "similar_nodes" not in result
    assert "node_nos" not in result
    # 옛 진술이 라벨과 구분자로 이어 붙이던 그 값들이 이제 칸으로 선다
    # «볼 것이 0»은 모집단이 답하고, retrieve의 세 칸은 후보가 없었다는 것을 말한다.
    assert result["population"] == 0
    assert result["above_threshold_count"] == 0
    assert result["candidate_count"] == 0
    assert result["lexical_fused_flag"] is True  # 한글이 든 물음이다.
    assert result["reranked_flag"] is False
    # 축어 몫은 걷혔다 — 그 계수는 응답에 없다.
    assert not {"verbatim_count", "verbatim_returned_count", "verbatim_ran_flag", "query_word_count"} & set(result)


def test_retrieval_carries_body_and_one_hop(stage: SurfaceStage) -> None:
    """— 히트마다 가벼운 꼴(번호·요지·본문·태그·부모·출처 표식)."""
    concept = stage.number_of("압축 컨셉", CONCEPT)
    design = stage.number_of("압축 설계", STRUCTURE, concept)
    stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    # 시험 임베더의 코사인은 측정된 모델의 것이 아니라 후보 문턱(0.7)을 연다 — 문턱 자체는 따로 시험한다.
    answered = stage.read.retrieve_nodes({"query_text": "압축 설계", "candidate_cosine_floor": -1})
    assert answered["ok"], answered
    hits = {hit["node_no"]: hit for hit in answered["result"]["similar_nodes"]}
    assert design in hits
    assert hits[design]["body_text"] == "압축 설계의 본문"
    assert hits[design]["stage_tag"] == STRUCTURE
    assert hits[design]["current_parent_no"] == concept
    assert hits[design]["parent_summary_text"] == "압축 컨셉"
    assert hits[design]["origin_tag"]  # 출처 표식은 비지 않는다


def test_retrieval_with_an_unknown_layer_word_is_refused(
    stage: SurfaceStage,
) -> None:
    """— 오타를 «0건»으로 위장하지 않는다(허용 명칭 전량 동반)."""
    refused = stage.read.retrieve_nodes({"query_text": "무엇", "stage_names": ["컨샙"]})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "stage_names"
    assert fault["actual"] == ["컨샙"]
    assert fault["expected"]


def test_retrieval_with_a_broken_time_is_refused(stage: SurfaceStage) -> None:
    """못 읽은 시각을 «필터 없음»으로 접으면 물어본 답이 아닌 답이 나간다."""
    refused = stage.read.retrieve_nodes(
        {"query_text": "무엇", "after_time": "어제쯤"}
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert (fault["argument_name"], fault["expected"]) == (
        "after_time",
        EXPECTED_ISO8601,
    )


# ------------------------------------------------------------ 번호 조회


def test_get_nodes_answers_each_number_explicitly(
    stage: SurfaceStage,
) -> None:
    """— 요청 번호마다 하나씩, 중복은 접고 접은 수를 명시한다."""
    concept = stage.number_of("핀 컨셉", CONCEPT)
    answered = stage.read.get_nodes({"node_nos": [concept, concept, 9_999]})
    assert answered["ok"], answered
    result = answered["result"]
    assert result["asked_count"] == 3
    assert result["folded_count"] == 1
    kinds = {entry["node_no"]: entry["kind_tag"] for entry in result["entries"]}
    assert kinds[concept] == "current"
    assert kinds[9_999] == "absent"
    present = next(
        entry for entry in result["entries"] if entry["node_no"] == concept
    )
    # 생성 부모와 현재 부모는 복원 가능하며, 같은 현재 부모는 중복하지 않는다.
    assert present["item"]["node_state"]["born_parent_no"] is not None
    assert present["item"]["current_parent_no"] is not None
    assert "current_parent_no" not in present["item"]["node_state"]
    assert present["asked_count"] == 2
    absent = next(e for e in result["entries"] if e["node_no"] == 9_999)
    assert "asked_count" not in absent


def test_get_nodes_over_the_bundle_cap_is_refused(
    stage: SurfaceStage,
) -> None:
    """— 상한 초과는 자르지 않고 거절한다(무엇이 빠졌나가 조용해지지 않게)."""
    refused = stage.read.get_nodes({"node_nos": list(range(1, 30))})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "node_nos"
    assert "max_items" in fault["expected"]


# ------------------------------------------------------------ 이력 2단계


def test_changelog_two_stages_and_the_migration_event(
    stage: SurfaceStage,
) -> None:
    """— 1단계는 구조 전수(본문 없음)·2단계는 판 좌표 단건."""
    concept = stage.number_of("이력 컨셉", CONCEPT)
    design = stage.number_of("이력 설계", STRUCTURE, concept)
    child = stage.number_of("이력 동작", BEHAVIOUR, design)
    verdict = stage.verdict_under(design)
    heir = stage.number_of("이력 설계′", STRUCTURE, concept)
    retired = stage.supersede(design, heir, verdict)
    assert retired["ok"], retired

    # 1단계 — 자식의 «어쩌다 여기 매달렸나»는 남이 선 사건이라 병합돼야 답해진다.
    track = stage.read.get_changelog_of_node({"node_no": child})
    assert track["ok"], track
    kinds = [event["kind_tag"] for event in track["result"]["events"]]
    assert "revision" in kinds and "migration" in kinds
    assert track["result"]["revision_count"] == 1
    for event in track["result"]["events"]:
        assert "body_text" not in event

    # 2단계 — 좌표는 1단계가 낸 것만.
    ordinal = track["result"]["ordinals"][0]
    snapshot = stage.read.get_node_revision(
        {"node_no": child, "revision_ordinal": ordinal}
    )
    assert snapshot["ok"], snapshot
    assert snapshot["result"]["body_text"] == "이력 동작의 본문"
    assert snapshot["result"]["past_flag"] is False

    # 범위 밖은 **총 판 수를 동반한 거절** — 가까운 판으로 갈아끼우지 않는다.
    refused = stage.read.get_node_revision({"node_no": child, "revision_ordinal": 9})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "revision_ordinal"
    assert fault["expected"] == {"min": 1, "max": 1}


def test_changelog_of_an_unknown_number_is_refused(
    stage: SurfaceStage,
) -> None:
    refused = stage.read.get_changelog_of_node({"node_no": 7_777})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["node_state"] == NODE_STATE_ABSENT


# ------------------------------------------------------------ 계층구조


def test_the_subtree_and_the_unresolved_leaves_are_two_doors(stage: SurfaceStage) -> None:
    """— 트리 전수 ⊥ 아직 닫히지 않은 잎만(문이 둘이다)."""
    concept = stage.number_of("지도 컨셉", CONCEPT)
    design = stage.number_of("지도 설계", STRUCTURE, concept)

    whole = stage.read.get_subtree({})
    assert whole["ok"], whole
    # «전체»는 뿌리 목록만이고, 뿌리에 서는 층은 세대뿐이다.
    assert stage.generation() in [row["node_no"] for row in whole["result"]["rows"]]
    under_generation = stage.read.get_subtree({"subtree_root_no": stage.generation()})
    assert under_generation["ok"], under_generation
    assert concept in [
        row["node_no"] for row in under_generation["result"]["rows"]
    ]

    under = stage.read.get_subtree({"subtree_root_no": concept})
    assert under["ok"], under
    rows = {row["node_no"]: row for row in under["result"]["rows"]}
    assert rows[design]["state_tag"] == "open"
    assert rows[design]["unresolved_leaf_flag"] is True

    todo = stage.read.get_unresolved_leaves({"subtree_root_no": concept})
    assert todo["ok"], todo
    lines = [entry["node_no"] for entry in todo["result"]["entries"]]
    # 행이 되는 것은 열린 **잎**뿐 — 그루핑으로 열린 조상은 문맥으로 동행한다.
    assert lines == [design]
    assert todo["result"]["entries"][0]["ancestor_summary_texts"]


def test_the_two_tree_doors_declare_disjoint_arguments(
    stage: SurfaceStage,
) -> None:
    """★한 플래그가 모집단을 뒤집던 자리가 두 문으로 갈렸다.

    ``todo`` 는 어느 쪽 선언에도 없고, 상태 필터와 재개 좌표는 트리 전수 쪽에만
    산다 — 보내면 «선언 밖 키»로 그 자리에서 죽는다. 글자 예산은 두 문이 같은
    이름·같은 뜻으로 쓴다.
    """
    concept = stage.number_of("두 문 컨셉", CONCEPT)
    stage.number_of("두 문 설계", STRUCTURE, concept)

    for refused in (
        stage.read.get_subtree({"todo": True}),
        stage.read.get_unresolved_leaves({"todo": True}),
        stage.read.get_unresolved_leaves({"cursor_text": "x.y"}),
        stage.read.get_unresolved_leaves({"state_tags": ["open"]}),
    ):
        assert not refused["ok"], refused
        fault = refused["rejection"]["faults"][0]
        assert fault["code"] == REFUSAL_FIX_ARGUMENT
        assert isinstance(fault["expected"], list), "선언 이름 전량이 실린다"

    # 기점 이름은 두 문이 같이 쓴다 — 같은 뜻이라 같은 이름이다.
    for answered in (
        stage.read.get_subtree({"subtree_root_no": concept}),
        stage.read.get_unresolved_leaves({"subtree_root_no": concept}),
    ):
        assert answered["ok"], answered


def test_a_subtree_from_an_absent_root_is_refused(
    stage: SurfaceStage,
) -> None:
    """없는 기점의 «0건»은 «구조 없음»과 구별되지 않는다."""
    refused = stage.read.get_subtree({"subtree_root_no": 4_242})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "subtree_root_no"
    assert fault["node_state"] == NODE_STATE_ABSENT


def test_subtree_state_vocabulary_is_closed(stage: SurfaceStage) -> None:
    refused = stage.read.get_subtree({"state_tags": ["열림이겠지"]})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "state_tags"
    assert fault["actual"] == ["열림이겠지"]
    assert "superseded" in fault["expected"]


# ------------------------------------------------------------ 연결관계도


def test_links_answer_topology_only(stage: SurfaceStage) -> None:
    """— 요지·본문은 안 싣는다. 중단 사유는 셋을 구분해 말한다."""
    concept = stage.number_of("그래프 컨셉", CONCEPT)
    design = stage.number_of("그래프 설계", STRUCTURE, concept)

    answered = stage.read.get_links_around_nodes(
        {"seed_nos": [design], "radius_max": 1}
    )
    assert answered["ok"], answered
    result = answered["result"]
    assert result["stop_reason_tag"] in (
        "radius_exhausted",
        "graph_exhausted",
        "node_max_reached",
    )
    edges = [
        (edge["from_no"], edge["to_no"], edge["kind_tag"])
        for edge in result["edges"]
    ]
    assert (design, concept, "derivation") in edges
    for edge in result["edges"]:
        assert "summary_text" not in edge
        assert "body_text" not in edge
        # 간선의 «왜»는 산문이 아니라 칸들로 선다. 근거 매듭이 없는
        # 파생 간선에서도 그 칸들이 사라지지 않는다 — 빈 채로 서서 «없음»을
        # 말하므로 받는 쪽이 «왜»를 조용히 못 받는 자리가 없다.
        assert {
            "born_parent_no",
            "migrated_flag",
            "reason_no",
            "ground_verdict_tag",
        } <= set(edge)


def test_links_with_no_seeds_are_refused(stage: SurfaceStage) -> None:
    """빈 목록의 판정은 **선언**이 진다 — 스키마도 그것을 광고한다."""
    refused = stage.read.get_links_around_nodes({"seed_nos": [], "radius_max": 0})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "seed_nos"
    assert fault["expected"] == {"min_items": 1}


def test_links_with_an_absent_seed_are_refused(stage: SurfaceStage) -> None:
    refused = stage.read.get_links_around_nodes(
        {"seed_nos": [5_150], "radius_max": 0}
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "seed_nos"
    assert fault["actual"] == [5_150]


# ------------------------------------------------------------ 최근 변화


def test_latest_changes_answer_the_time_axis_without_bodies(
    stage: SurfaceStage,
) -> None:
    """행은 시각·번호·요지·**사건의 값들**뿐이다(본문은 핀포인트로)."""
    concept = stage.number_of("최근 컨셉", CONCEPT)
    design = stage.number_of("최근 설계", STRUCTURE, concept)

    answered = stage.read.get_changelog_during_period({})
    assert answered["ok"], answered
    result = answered["result"]
    assert result["empty_flag"] is False
    newest = changelog_rows(result)[0]
    assert newest["node_no"] == design
    assert newest["summary_text"] == "최근 설계"
    # 옛 «사건의 문면»이 말하던 것 — 무슨 사건이 어느 동사로 몇 번째 판에
    # 났는가 — 이 세 칸이 그대로 나른다.
    assert newest["kind_tag"] == "revision"
    assert newest["verb_tag"] == "add"
    assert newest["revision_ordinal"] == 1
    assert "body_text" not in newest
    # 계수는 경계 **한 자리**에만 산다(같은 사실을 두 자리에 두지 않는다).
    assert result["row_count"] == len(changelog_rows(result))
    assert result["revision_count"] == result["row_count"]
    assert result["migration_count"] == 0
    # 전량을 받은 자리에는 다음 문이 붙지 않는다.
    assert result["is_everything_flag"] is True
    assert "next_tool" not in result
    assert design in [row["node_no"] for row in changelog_rows(result)]


def test_latest_changes_with_a_row_max_outside_the_range_is_refused(
    stage: SurfaceStage,
) -> None:
    """조용히 깎지 않는다 — 허용 범위를 실은 loud 거절이다."""
    stage.number_of("최근 컨셉", CONCEPT)
    refused = stage.read.get_changelog_during_period({"row_max": 500})
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "row_max"
    assert fault["expected"] == {"min": 1, "max": 100}
    assert fault["actual"] == 500

    narrowed = stage.read.get_changelog_during_period({"row_max": 2})
    assert narrowed["ok"], narrowed
    assert len(changelog_rows(narrowed["result"])) == 2


def test_latest_changes_neither_read_nor_write_the_lifetime_ledger(
    stage: SurfaceStage,
) -> None:
    """번호로 여는 문들과 같은 결 — 본문을 안 내보내므로 장부 밖이다(§모듈).

    적었다면 곧이은 검색이 그 항목의 본문을 «이번 수명 기실림»으로 접었을
    것이다. 접힘이 없다는 사실이 «안 적었다»의 관측 가능한 얼굴이다.
    """
    concept = stage.number_of("장부 밖 컨셉", CONCEPT)
    design = stage.number_of("장부 밖 설계", STRUCTURE, concept)
    stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    swept = stage.read.get_changelog_during_period({})
    assert swept["ok"], swept
    assert design in [row["node_no"] for row in changelog_rows(swept["result"])]

    found = stage.read.retrieve_nodes({"query_text": "장부 밖 설계", "candidate_cosine_floor": -1})
    assert found["ok"], found
    folded = found["result"].get("already_shown_nos", "")
    assert design not in unfolded(folded)
    hit = next(
        one for one in found["result"]["similar_nodes"] if one["node_no"] == design
    )
    assert hit["body_text"] == "장부 밖 설계의 본문"


# ------------------------------------------------- 최근 변화 · 시각 구간


def _rows_of(
    stage: SurfaceStage, payload: Mapping[str, Any]
) -> Dict[str, Any]:
    """구간 문의 정상 응답 하나 — 거절이면 그 자리에서 선다."""
    answered = stage.read.get_changelog_during_period(payload)
    assert answered["ok"], answered
    rows = changelog_rows(answered["result"])
    return {**answered["result"], "rows": rows, "node_nos": list(dict.fromkeys(row["node_no"] for row in rows))}


def _planted_times(stage: SurfaceStage) -> List[str]:
    """무대가 세운 행들의 시각 — **답이 낸 문자열 그대로**(ISO 8601).

    시험이 시각을 스스로 짓지 않는 것이 요점이다: 구간의 양끝은 이 문이 답으로
    낸 값이고, 그것을 그대로 되묻는 것이 왕복의 정의다.
    """
    rows = _rows_of(stage, {"row_max": 100})["rows"]
    return [row["at_time"] for row in rows]


def _epoch(moment: str) -> float:
    """ISO 8601 → epoch 초 — 시험이 시각의 앞뒤를 견주는 자리."""
    return datetime.fromisoformat(moment).timestamp()


def _shifted(moment: str, seconds: float) -> str:
    """그 시각에서 *seconds* 만큼 옮긴 시각 — 답의 꼴 그대로."""
    return datetime.fromtimestamp(
        _epoch(moment) + seconds, timezone.utc
    ).isoformat()


def test_a_period_leaves_out_the_rows_standing_outside_it(
    stage: SurfaceStage,
) -> None:
    """구간을 주면 그 밖의 행은 답에 없다."""
    concept = stage.number_of("구간 컨셉", CONCEPT)
    design = stage.number_of("구간 설계", STRUCTURE, concept)
    behaviour = stage.number_of("구간 동작", BEHAVIOUR, design)

    times = _planted_times(stage)
    newest = times[0]
    middle = times[1]

    inside = _rows_of(
        stage, {"after_time": middle, "before_time": middle}
    )
    assert [row["node_no"] for row in inside["rows"]] == [design]
    assert behaviour not in inside["node_nos"]
    assert concept not in inside["node_nos"]
    assert inside["row_count"] == 1
    # 물은 구간 밖의 행은 계수에서도 사라지지 않는다 — 저장소 총수는 그대로다.
    assert inside["revision_count"] > 1
    assert _epoch(newest) > _epoch(middle)


def test_a_period_holds_both_of_its_ends(stage: SurfaceStage) -> None:
    """경계 시각에 정확히 선 행이 **들어온다**(배타면 조용히 빠진다)."""
    concept = stage.number_of("양끝 컨셉", CONCEPT)
    design = stage.number_of("양끝 설계", STRUCTURE, concept)

    times = _planted_times(stage)
    newest, oldest = times[0], times[-1]

    whole = _rows_of(
        stage, {"row_max": 100, "after_time": oldest, "before_time": newest}
    )

    assert [row["at_time"] for row in whole["rows"]] == times
    assert whole["newest_time_shown"] == newest
    assert whole["oldest_time_shown"] == oldest
    assert design in whole["node_nos"] and concept in whole["node_nos"]


def test_one_end_of_the_period_closes_only_that_side(
    stage: SurfaceStage,
) -> None:
    """하나만 주면 그쪽만 닫힌다 — 나머지 방향은 열려 무한이다."""
    concept = stage.number_of("한끝 컨셉", CONCEPT)
    design = stage.number_of("한끝 설계", STRUCTURE, concept)

    times = _planted_times(stage)
    middle = times[1]

    upward = _rows_of(stage, {"row_max": 100, "after_time": middle})
    downward = _rows_of(stage, {"row_max": 100, "before_time": middle})

    assert all(
        _epoch(row["at_time"]) >= _epoch(middle) for row in upward["rows"]
    )
    assert all(
        _epoch(row["at_time"]) <= _epoch(middle) for row in downward["rows"]
    )
    assert upward["oldest_time_shown"] == middle
    assert downward["newest_time_shown"] == middle
    assert design in upward["node_nos"]
    assert concept in downward["node_nos"]
    # 두 답이 경계의 행을 **함께** 나른다 — 양끝이 포함이기 때문이다.
    assert len(upward["rows"]) + len(downward["rows"]) == len(times) + 1


def test_no_period_answers_the_whole_stretch_as_before(
    stage: SurfaceStage,
) -> None:
    """양끝을 안 주면 전 구간 — 종전 동작과 한 칸도 다르지 않다(회귀)."""
    concept = stage.number_of("전구간 컨셉", CONCEPT)
    design = stage.number_of("전구간 설계", STRUCTURE, concept)

    bare = _rows_of(stage, {})
    times = _planted_times(stage)
    wide = _rows_of(
        stage, {"after_time": times[-1], "before_time": times[0]}
    )

    assert bare["rows"] == wide["rows"]
    assert bare["node_nos"] == wide["node_nos"]
    assert bare["row_count"] == wide["row_count"]
    assert bare["is_everything_flag"] == wide["is_everything_flag"]
    assert design in bare["node_nos"] and concept in bare["node_nos"]


def test_a_period_written_the_wrong_way_round_is_refused(
    stage: SurfaceStage,
) -> None:
    """빈 답으로 접지 않는다 — «없다»와 «거꾸로 적었다»가 갈려야 한다."""
    stage.number_of("거꾸로 컨셉", CONCEPT)
    times = _planted_times(stage)
    newest, oldest = times[0], times[-1]

    refused = stage.read.get_changelog_during_period(
        {"after_time": newest, "before_time": oldest}
    )

    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "after_time"
    assert fault["expected"] == {"max": oldest}
    assert fault["actual"] == newest


def test_the_shown_times_are_the_ends_of_what_was_answered(
    stage: SurfaceStage,
) -> None:
    """물은 구간의 반향이 아니다 — ``row_max`` 에 잘리면 **좁아진다**."""
    concept = stage.number_of("양끝칸 컨셉", CONCEPT)
    for index in range(4):
        stage.number_of(f"양끝칸 설계 {index}", STRUCTURE, concept)

    times = _planted_times(stage)
    newest, oldest = times[0], times[-1]

    whole = _rows_of(
        stage, {"row_max": 100, "after_time": oldest, "before_time": newest}
    )
    assert _epoch(whole["newest_time_shown"]) == max(
        _epoch(row["at_time"]) for row in whole["rows"]
    )
    assert _epoch(whole["oldest_time_shown"]) == min(
        _epoch(row["at_time"]) for row in whole["rows"]
    )
    assert whole["oldest_time_shown"] == oldest

    cut = _rows_of(
        stage, {"row_max": 2, "after_time": oldest, "before_time": newest}
    )
    assert len(cut["rows"]) == 2
    assert cut["newest_time_shown"] == newest
    # 답한 구간이 물은 구간보다 좁다 — 잘렸다는 사실만으로는 못 읽는 값이다.
    assert _epoch(cut["oldest_time_shown"]) > _epoch(oldest)
    assert cut["is_everything_flag"] is False


def test_a_period_with_no_rows_says_none_instead_of_a_quiet_zero(
    stage: SurfaceStage,
) -> None:
    """0건이면 두 칸은 **키째** 빠진다 — 0.0을 시각으로 읽히게 두지 않는다."""
    stage.number_of("빈구간 컨셉", CONCEPT)
    times = _planted_times(stage)
    future = _shifted(times[0], 10_000.0)

    empty = _rows_of(stage, {"after_time": future})

    assert empty["row_count"] == 0
    assert empty["empty_flag"] is True
    assert "rows" not in empty or empty["rows"] == []
    assert "newest_time_shown" not in empty
    assert "oldest_time_shown" not in empty
    # 저장소가 든 사건의 총수는 그대로 선다 — «구간에 없다»와 «저장소가 비었다»
    # 가 같은 답이 되지 않는 자리다.
    assert empty["revision_count"] > 0


def test_the_time_the_answer_gives_can_be_asked_back(
    stage: SurfaceStage,
) -> None:
    """★**왕복** — 답이 낸 시각을 그대로 인자에 넣으면 그 행이 다시 선다.

    이것이 «인자도 답도 ISO 8601 한 꼴»의 유일한 판정 기준이다:
    두 꼴이 갈리면 여기서 그 행이 사라진다.
    """
    concept = stage.number_of("왕복 컨셉", CONCEPT)
    design = stage.number_of("왕복 설계", STRUCTURE, concept)
    stage.number_of("왕복 동작", BEHAVIOUR, design)

    whole = _rows_of(stage, {"row_max": 100})["rows"]
    assert len(whole) > 2

    for row in whole:
        moment = row["at_time"]
        again = _rows_of(
            stage, {"after_time": moment, "before_time": moment}
        )
        assert [one["at_time"] for one in again["rows"]] == [moment], moment
        assert again["rows"][0]["node_no"] == row["node_no"]
        # 답한 구간의 양끝도 같은 꼴이라 그것을 다시 물어도 같은 행이 온다.
        once_more = _rows_of(
            stage,
            {
                "after_time": again["oldest_time_shown"],
                "before_time": again["newest_time_shown"],
            },
        )
        assert once_more["rows"] == again["rows"]


def test_the_round_trip_holds_for_a_time_between_two_ticks(
    stage: SurfaceStage,
) -> None:
    """시각이 표면의 눈금(마이크로초) 사이에 서도 왕복이 성립한다.

    저장은 float라 눈금 사이에 설 수 있고 문자열은 눈금 위에 눕는다 — 그 차이를
    구간이 흡수하지 않으면 «답에서 본 시각을 그대로 되물었더니 그 행이 없다»가
    된다(:mod:`~lncontextservice.surface.wire_time`).
    """
    stage.advance(0.1234567)
    concept = stage.number_of("눈금 사이 컨셉", CONCEPT)
    stage.advance(0.0000004)
    design = stage.number_of("눈금 사이 설계", STRUCTURE, concept)

    rows = _rows_of(stage, {"row_max": 100})["rows"]
    on_the_grid = [row for row in rows if row["node_no"] == design]
    assert on_the_grid
    moment = on_the_grid[0]["at_time"]
    # 무대의 시계가 정수 초가 아니다 — 소수 자리가 실제로 서는 자리에서 본다.
    assert "." in moment

    again = _rows_of(stage, {"after_time": moment, "before_time": moment})

    assert design in again["node_nos"]
    assert again["newest_time_shown"] == moment


def test_asking_a_time_back_gives_that_cell_and_not_its_neighbours(
    stage: SurfaceStage,
) -> None:
    """★답이 낸 시각을 되물으면 **그 칸의 행만** 선다.

    구간이 눈금 하나씩 넓혀 읽히던 앞의 꼴에서는 앞뒤 칸의 남의 행이 함께 섰다.
    """
    concept = stage.number_of("이웃 컨셉", CONCEPT)
    design = stage.number_of("이웃 설계", STRUCTURE, concept)
    stage.number_of("이웃 동작", BEHAVIOUR, design)

    rows = _rows_of(stage, {"row_max": 100})["rows"]
    middle = rows[1]
    moment = middle["at_time"]

    only = _rows_of(stage, {"after_time": moment, "before_time": moment})

    assert [row["at_time"] for row in only["rows"]] == [moment]
    assert [row["node_no"] for row in only["rows"]] == [middle["node_no"]]
    for neighbour in (rows[0], rows[2]):
        assert neighbour["at_time"] != moment
        assert neighbour["at_time"] not in [
            row["at_time"] for row in only["rows"]
        ]


def test_the_next_tick_is_outside_the_period(stage: SurfaceStage) -> None:
    """★위 끝은 **배타**다 — ``T`` 칸은 통째로 들어오고 그다음 칸은 안 들어온다.

    무대의 시계를 겨눠 «바로 다음 눈금 칸»의 행을 눈금 **하나** 뒤에 세운다 —
    초 단위로 떨어진 행으로는 이 경계가 안 드러나고, 이 행의 저장값은 이 칸의
    위 끝에 정확히 서 있어 경계에 여유가 있으면 함께 들어온다.
    """
    concept = stage.number_of("눈금 컨셉", CONCEPT)

    def moment_of(node_no: int) -> str:
        rows = _rows_of(stage, {"row_max": 100})["rows"]
        return next(row for row in rows if row["node_no"] == node_no)["at_time"]

    opened = stage.tick()
    first = stage.number_of("눈금 설계", STRUCTURE, concept)
    earlier = moment_of(first)
    # 등재가 «시작 시계에서 판까지» 쓰는 거리를 재고, 다음 등재의 판이 **다음
    # 눈금 칸의 첫 저장값**에 서도록 시계를 그 자리로 겨눈다. 눈금 하나를 그냥
    # 더한 값은 십진 경계 **아래**에 설 수 있어(그러면 같은 칸이다) 한 칸 위로
    # 올린다.
    reach = _epoch(earlier) - opened
    wanted = math.nextafter(_epoch(earlier) + 1e-6, math.inf)
    stage.advance(wanted - reach - stage.tick())
    second = stage.number_of("눈금 설계′", STRUCTURE, concept)
    later = moment_of(second)

    # 무대가 실제로 «바로 다음 칸»을 세웠다 — 아니면 이 시험은 아무것도 안 잠근다.
    assert earlier != later, (earlier, later)
    assert 0 < _epoch(later) - _epoch(earlier) <= 1e-6, (earlier, later)
    # 두 행은 **붙어 있는 두 칸**에 선다 — 인쇄가 눈금 하나만큼 갈린다.
    assert (
        datetime.fromisoformat(later) - datetime.fromisoformat(earlier)
        == timedelta(microseconds=1)
    ), (earlier, later)

    inside = _rows_of(
        stage, {"after_time": earlier, "before_time": earlier}
    )

    assert first in inside["node_nos"]
    assert second not in inside["node_nos"]
    # 그 칸까지 물으면 함께 선다 — 배타는 «그다음 칸»에만 걸린다.
    both = _rows_of(stage, {"after_time": earlier, "before_time": later})
    assert first in both["node_nos"] and second in both["node_nos"]


def test_a_time_from_the_other_changelog_door_can_be_asked_here(
    stage: SurfaceStage,
) -> None:
    """두 문의 시각이 한 꼴이라 **문을 건너서도** 왕복이 된다.

    «이 사건이 저 수정의 앞인가 뒤인가»를 이 문 하나로 좁혀 가는 자리가 그것이다.
    """
    concept = stage.number_of("건너 컨셉", CONCEPT)
    design = stage.number_of("건너 설계", STRUCTURE, concept)

    track = stage.read.get_changelog_of_node({"node_no": design})
    assert track["ok"], track
    moment = track["result"]["events"][0]["at_time"]

    same = _rows_of(stage, {"after_time": moment, "before_time": moment})
    later = _rows_of(stage, {"after_time": moment})

    assert design in same["node_nos"]
    assert design in later["node_nos"]
    # 판 좌표의 문이 내는 시각도 같은 꼴이라 그대로 이어 물을 수 있다.
    snapshot = stage.read.get_node_revision(
        {"node_no": design, "revision_ordinal": 1}
    )
    assert snapshot["ok"], snapshot
    assert snapshot["result"]["captured_time"] == moment


def _times_in(payload: Any, path: str = "") -> List[Any]:
    """응답 어디에 있든 «시각의 칸»에 실린 값 전량 — 꼴을 안 가리고 줍는다."""
    found: List[Any] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            found.extend(_times_in(value, f"{path}.{key}"))
    elif isinstance(payload, list):
        for one in payload:
            found.extend(_times_in(one, f"{path}[]"))
    elif "time" in path.rsplit(".", 1)[-1]:
        found.append(payload)
    return found


def test_every_time_the_surface_gives_is_written_the_same_way(
    stage: SurfaceStage,
) -> None:
    """★표면이 내는 시각은 **전부** ISO 8601이다 — 저장의 꼴은 안 새어 나온다.

    한 자리만 epoch 초로 남아도 부르는 쪽은 «어느 칸이 어느 꼴인가»를 외워야
    하고, 그 칸의 값은 인자에 그대로 못 넣는다.
    """
    concept = stage.number_of("한꼴 컨셉", CONCEPT)
    design = stage.number_of("한꼴 설계", STRUCTURE, concept)
    opened = stage.draft("한꼴 초안", STRUCTURE, concept)
    assert opened["ok"], opened

    answers = [
        opened,
        stage.read.get_nodes({"node_nos": [design]}),
        stage.read.get_changelog_of_node({"node_no": design}),
        stage.read.get_node_revision(
            {"node_no": design, "revision_ordinal": 1}
        ),
        stage.read.get_changelog_during_period({}),
    ]

    seen = 0
    for answer in answers:
        for moment in _times_in(answer):
            seen += 1
            assert isinstance(moment, str), (answer["tool"], moment)
            # 인자가 읽는 그 파서로 다시 읽힌다 = 그대로 되물을 수 있다.
            assert datetime.fromisoformat(moment)
    # 칸이 하나도 안 걸렸으면 이 시험은 아무것도 안 잠근다.
    assert seen >= 5


# ------------------------------------------------------------ 예산 천장


def test_a_budget_over_the_policy_ceiling_is_refused(
    stage: SurfaceStage,
) -> None:
    """조용히 천장으로 깎으면 잘린 답이 온전한 답으로 위장된다."""
    concept = stage.number_of("예산 컨셉", CONCEPT)
    refused = stage.read.get_subtree(
        {"subtree_root_no": concept, "node_max": 10_000}
    )
    assert not refused["ok"], refused
    fault = refused["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "node_max"
    assert fault["expected"] == {"min": 1, "max": 500}
    assert fault["actual"] == 10_000

    # 좁게 묻는 것은 정상이다.
    narrowed = stage.read.get_subtree({"subtree_root_no": concept, "node_max": 5})
    assert narrowed["ok"], narrowed
