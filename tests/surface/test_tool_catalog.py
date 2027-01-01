"""도구 카탈로그 — 이름 열여덟·부류·인자 이름과, 층 어휘를 나르는 자리의 조립.

과녁: 1) 문의 이름 열여덟과 각 문의 인자 이름이 고정이다 2) 기본
사슬 저장소의 설명이 그 표를 렌더하고 층별 산문·매뉴얼 경로를 그대로 싣는다
3) 도메인을 갈아 끼운 저장소의 설명이 **그 어휘**를 싣고(갈림·자기 중첩·판정
표기까지) 기본 사슬의 산문과 매뉴얼 경로는 사라진다 4) 갈림의 눈금은 «주입
했는가»가 아니라 **표가 같은가**다 5) 부류 열이 창 패키지의 은퇴 이름 표와
겹치지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Dict, Iterator, List, Sequence, Tuple

import pytest
from lncontext.interface_text import TOOL_REFUSAL_CODES
from stage_definition_stage import definition_of, stage_id
from surface_stage import SurfaceStage

from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition, StageRecord, definition_from_text
from lncontextservice.surface.mcp_server import build_conversation_server
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.surface.tool_catalog import (
    ToolSpec,
    build_catalog,
    tool_classes,
)
from lncontext.window.item_coordinate_port import (
    DEFAULT_TOOL_CLASSES,
    TOOL_ACCESS,
    TOOL_GENERAL,
    TOOL_SEARCH,
    classify_by_default_table,
)

# 명사·컨셉의 전용 문 넷이 더해졌다.
_TOOL_COUNT = 45
_PRODUCT_NAMES = tuple(one.name for one in PRODUCT_DEFINITION.stages if "potential_problem" not in one.name)
_MANUAL_PATH = "the references of the ln-context plugin skill"
_LAYER_PROSE_HEAD = "WHAT BELONGS IN EACH STAGE"
_DOMAIN_CANON = "THIS STORE'S DOMAIN DEFINITION"

# 이야기를 쓰는 프로젝트의 꼴 —
# 작업 갈래는 반성 종단의 엄격 사슬, 창고 갈래는 «배경설정» 하나의 자기 중첩.
_STOREHOUSE = "배경설정"
_INJECTED_ORDER: Tuple[str, ...] = (
    "project",
    "시즌",
    _STOREHOUSE,
    "전개방향",
    "이야기구성",
    "이야기묘사",
    "재형식화요소",
    "reflection",
)
_INJECTED_TRANSITIONS: Dict[str, Sequence[str]] = {
    "project": ["시즌", _STOREHOUSE],
    "시즌": ["전개방향"],
    "전개방향": ["이야기구성"],
    "이야기구성": ["이야기묘사"],
    "이야기묘사": ["재형식화요소"],
    "재형식화요소": ["reflection"],
    "reflection": [],
    _STOREHOUSE: [_STOREHOUSE],
}


def _catalog(stage: SurfaceStage) -> Dict[str, ToolSpec]:
    tools = build_catalog(stage.assembly)
    assert len(tools) == _TOOL_COUNT
    return {tool.name: tool for tool in tools}


def _opened(
    tmp_path: Path, name: str, definition: StageDefinition
) -> Iterator[SurfaceStage]:
    # Its own directory: the store lock is per directory and one assembly owns it, so a store
    # beside the default stage's would be the same store to the lock.
    built = SurfaceStage(
        str(tmp_path / name / f"{name}.sqlite3"), initial_definition=definition
    )
    try:
        yield built
    finally:
        built.close()


@pytest.fixture()
def injected_stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    """이야기를 쓰는 프로젝트의 도메인을 주입한 저장소 하나."""
    yield from _opened(
        tmp_path,
        "story",
        definition_of(_INJECTED_ORDER, _INJECTED_TRANSITIONS),
    )


@pytest.fixture()
def restated_stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    """기본 사슬을 **그대로 다시 적어** 주입한 저장소 하나(dogfood 배선의 꼴)."""
    yield from _opened(
        tmp_path,
        "restated",
        definition_from_text(PRODUCT_DEFINITION.canonical_text()),
    )


def test_the_default_chain_is_rendered_with_its_own_prose(
    stage: SurfaceStage,
) -> None:
    """기본 사슬 저장소: 표가 렌더되고 층별 산문·매뉴얼 경로가 그대로 선다."""
    reserve = _catalog(stage)["create_draft"].description
    for row in (
        "project → {generation, idea, probe, noun}",
        "noun → {noun, noun_reflection}",
        "noun_reflection → (terminal)",
        "generation → concept",
        "idea → {idea, idea_reflection}",
        "idea_reflection → (terminal)",
        "probe → {probe, probe_reflection}",
        "concept → {structure, concept}",
        "structure → behaviour",
        "behaviour → implementation",
        "implementation → integration",
        "integration → reflection",
        "reflection → (terminal)",
    ):
        assert row in reserve
    # 매듭이 서는 층에는 verdict 문이 싣는 값이 함께 선다(쓰기 어휘 하나).
    assert "records the verdict done." in reserve
    assert "done or changed" not in reserve
    assert _LAYER_PROSE_HEAD in reserve
    assert _MANUAL_PATH in reserve
    # 기본 사슬 그 자체이므로 정본 안내는 서지 않는다(설명이 곧 정본이다).
    assert _DOMAIN_CANON not in reserve
    # 기본 표가 뿌리에서 갈라지므로 갈림 범례와 제 chain 의 성질이 함께 선다.
    assert "is a fork" in reserve
    assert "It also stands under itself, and a node of the stage idea_reflection under it closes it." in reserve
    assert '"idea" — proposals, sketches' in reserve and '"potential_problem" —' not in reserve
    # 역할 밖 쓰기의 거절 대처는 그 경우의 문단이 나르고, 역할을 바꾸라고 안내한다.
    assert "declare_roles" in case_paragraph("role_stage_outside")


def test_the_concept_doors_say_how_wide_a_concept_under_design_is_where_tools_are_listed(stage: SurfaceStage) -> None:
    """tools/list 만 읽는 호출자도 구조로 이어지는 컨셉의 너비를 안다."""
    server = build_conversation_server(stage.assembly, "ctx-listing")
    listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert listed is not None
    described = {one["name"]: " ".join(one["description"].split()) for one in listed["result"]["tools"]}
    width = ("A concept that leads into a structure covers at most one source file (excluding its tests, generated outputs and "
             "module registration); divide multi-file decisions into child concepts first.")
    agreed = "Only agreed decisions stand here — it is not the writer's own space,"
    for name in ("create_concept_draft", "modify_and_commit_concept_draft"):
        said = described[name]
        assert said.count(width) == 1, name
        assert said.index(agreed) < said.index(width) < said.index("NOT WHEN"), name


def test_an_injected_domain_speaks_its_own_vocabulary(
    injected_stage: SurfaceStage,
) -> None:
    """주입 저장소: 그 어휘가 실리고 기본 사슬의 산문·매뉴얼은 사라진다."""
    reserve = _catalog(injected_stage)["create_draft"].description
    for row in (
        "project → {시즌, 배경설정}",
        "시즌 → 전개방향",
        "재형식화요소 → reflection",
        "reflection → (terminal)",
        f"{_STOREHOUSE} → {_STOREHOUSE}",
    ):
        assert row in reserve
    assert "is a fork" in reserve
    assert "It nests under itself freely." in reserve
    assert "listed by get_unresolved_leaves." in reserve
    assert "records the verdict done." in reserve
    # 기본 사슬에서만 참인 문면은 통째로 빠진다 — 없는 층을 설명할 수는 없다.
    assert _LAYER_PROSE_HEAD not in reserve
    assert _MANUAL_PATH not in reserve
    assert "structure" not in reserve
    assert "concept" not in reserve
    assert _DOMAIN_CANON in reserve


def test_the_fork_is_the_definition_not_the_injection(
    stage: SurfaceStage, restated_stage: SurfaceStage
) -> None:
    """같은 표면 같은 문면 — 눈금은 «주입했는가»가 아니라 «표가 같은가»다."""
    default = _catalog(stage)
    restated = _catalog(restated_stage)
    assert set(default) == set(restated)
    for name, tool in default.items():
        assert restated[name].description == tool.description


def test_retrieval_carries_the_layers_it_can_be_scoped_to(
    stage: SurfaceStage, injected_stage: SurfaceStage
) -> None:
    """스코프 인자 옆의 어휘 한 줄 — 저장소마다 제 어휘로."""
    default = _catalog(stage)["retrieve_nodes"].description
    assert "stage_names (str[], optional)" in default
    assert " · ".join(_PRODUCT_NAMES) in default

    injected = _catalog(injected_stage)["retrieve_nodes"].description
    assert " · ".join(_INJECTED_ORDER) in injected
    assert " · ".join(_PRODUCT_NAMES) not in injected


_EXAMPLES_HEAD = (
    "  BEST PRACTICE EXAMPLES. When several generations are active, as with parallel\n"
    "  worktrees, go down one level at a time:\n"
)
_OF_GENERATION = "    get_waiting_work(origin_no=GENERATION_NO)   the waiting work of that generation only\n"


def _generations_row(names: str) -> str:
    return (
        f"    get_subtree(depth_max=1, stage_names={names})   "
        "the generations only; closing marks one a newer generation took over\n"
    )


def _concept_tree_row(names: str) -> str:
    return (
        f"    get_subtree(subtree_root_no=GENERATION_NO, stage_names={names})   "
        "the concept tree of one generation\n"
    )


def _notes(stage: SurfaceStage, tool: str) -> str:
    parts = f"{_catalog(stage)[tool].description}\n".split("\nNOTES\n")
    return parts[1] if len(parts) == 2 else ""


def test_the_tree_and_the_waiting_work_open_their_notes_with_the_examples(stage: SurfaceStage) -> None:
    """세대, 컨셉 트리, 밀린 일로 내려가는 부름."""
    generations, concepts = _generations_row('["generation"]'), _concept_tree_row('["concept"]')
    tree = _notes(stage, "get_subtree")
    assert tree.startswith(_EXAMPLES_HEAD + generations + concepts + _OF_GENERATION + "  BUDGET. char_max")
    assert _notes(stage, "get_waiting_work") == (
        _EXAMPLES_HEAD + generations + _OF_GENERATION
        + "    get_waiting_work(origin_no=CONCEPT_NO)   the waiting work at or under that concept only\n"
    )
    described = _catalog(stage)["get_subtree"].description
    assert f"keep only the rows of these stages; one of: {' · '.join(_PRODUCT_NAMES)}\n" in described
    assert "present only when you gave stage_names\n" in described


def test_the_examples_name_the_stages_of_the_store(injected_stage: SurfaceStage) -> None:
    tree = _notes(injected_stage, "get_subtree")
    assert tree.startswith(
        _EXAMPLES_HEAD + _generations_row('["시즌"]') + _concept_tree_row('["전개방향"]') + _OF_GENERATION
    )
    for tool in ("get_subtree", "get_waiting_work"):
        described = _catalog(injected_stage)[tool].description
        assert '["generation"]' not in described and '["concept"]' not in described
    assert " · ".join(_INJECTED_ORDER) in _catalog(injected_stage)["get_subtree"].description


def test_without_a_division_there_are_no_examples_and_without_a_decision_no_concept_tree(tmp_path: Path) -> None:
    order = ("project", "물음", "답", "결론")
    for kinds, tree_begins, waiting in (
        ({}, "  BUDGET. char_max", ""),
        (
            {"물음": "division"},
            _EXAMPLES_HEAD + _generations_row('["물음"]') + _OF_GENERATION + "  BUDGET. char_max",
            _EXAMPLES_HEAD + _generations_row('["물음"]') + _OF_GENERATION
            + "    get_waiting_work(origin_no=CONCEPT_NO)   the waiting work at or under that concept only\n",
        ),
    ):
        definition = definition_of(order, kinds=kinds)
        for built in _opened(tmp_path, f"kinds-{len(kinds)}", definition):
            assert _notes(built, "get_subtree").startswith(tree_begins)
            assert _notes(built, "get_waiting_work") == waiting


def test_the_stage_move_names_no_layer_that_does_not_exist(
    stage: SurfaceStage, injected_stage: SurfaceStage
) -> None:
    """새 태그 인자 옆의 어휘도 저장소의 것이다 — 없는 층을 예로 들지 않는다."""
    default = _catalog(stage)["move_leaf_to_other_stage"].description
    assert " · ".join(_PRODUCT_NAMES) in default

    injected = _catalog(injected_stage)["move_leaf_to_other_stage"].description
    assert " · ".join(_INJECTED_ORDER) in injected
    assert " · ".join(_PRODUCT_NAMES) not in injected
    assert "concept" not in injected
    # 문단의 뼈대는 그대로다 — 갈리는 것은 어휘 한 줄뿐이다.
    for both in (default, injected):
        assert "new_stage_name (str, required)" in both
        assert "new_parent_no (int, required)" in both


_EXTRA_BRANCH = "자료"


@pytest.fixture()
def superset_stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    """기본 사슬 + 기본 **밖**의 셋째 갈래(«자료» 자기 중첩)를 얹은 도메인."""
    extra, closing = stage_id(_EXTRA_BRANCH), stage_id(_EXTRA_BRANCH + "_reflection")
    root = PRODUCT_DEFINITION.root_id()
    transitions = dict(PRODUCT_DEFINITION.transitions)
    transitions[root] = (*transitions[root], extra)
    transitions[extra] = (extra, closing)
    transitions[closing] = ()
    yield from _opened(
        tmp_path,
        "superset",
        replace(
            PRODUCT_DEFINITION,
            stages=(
                *PRODUCT_DEFINITION.stages, StageRecord(extra, _EXTRA_BRANCH, recursive=True),
                StageRecord(closing, _EXTRA_BRANCH + "_reflection"),
            ),
            transitions=transitions,
        ),
    )


def test_a_superset_domain_keeps_the_prose_it_still_speaks_truly(
    superset_stage: SurfaceStage,
) -> None:
    """내장이 눈금이다 — 기본 사슬을 온전히 품은 도메인은 산문·매뉴얼을 잃지
    않고, 내장 밖 갈래를 위해 정본 안내가 **함께** 선다."""
    reserve = _catalog(superset_stage)["create_draft"].description
    assert (
        f"project → {{generation, idea, probe, noun, {_EXTRA_BRANCH}}}"
        in reserve
    )
    assert f"{_EXTRA_BRANCH} → {{{_EXTRA_BRANCH}, {_EXTRA_BRANCH}_reflection}}" in reserve
    # 산문은 기본 사슬 태그의 의미론이라 여기서도 참이다 — 잃지 않는다.
    assert _LAYER_PROSE_HEAD in reserve
    assert _MANUAL_PATH in reserve
    # 내장 밖 태그(자료)의 뜻은 설정이 정하므로 정본 안내도 함께 선다.
    assert _DOMAIN_CANON in reserve
    # 층 이동의 새 태그 어휘도 그 저장소의 표에서 온다.
    moved = _catalog(superset_stage)["move_leaf_to_other_stage"].description
    assert _EXTRA_BRANCH in moved


def test_the_door_set_does_not_grow_with_the_domain(
    stage: SurfaceStage, injected_stage: SurfaceStage
) -> None:
    """설명이 조립돼도 문은 안 는다 — 이름 집합이 두 도메인에서 같다."""
    names: List[Sequence[str]] = [
        sorted(_catalog(stage)),
        sorted(_catalog(injected_stage)),
    ]
    assert names[0] == names[1]
    assert len(names[0]) == _TOOL_COUNT


# ------------------------------------------------------------------ 부류 열


# 카탈로그에 **없어야 하는** 이름 — 은퇴한 옛 문이라 광고에도 문면에도 없고,
# 창에 남아 있는 옛 전사만이 이 이름을 나른다(설계 이전의 표면).
_RETIRED_NAMES = frozenset(
    {
        "reserve_item",
        "register_item",
        "register_reserved_item",
        "register_edited_item",
        "cancel_reservation",
        "relocate_item",
        "modify_item",
        "supersede_with_existing",
        "delete_item",
        "recall",
        "pinpoint",
        "history",
        "version",
        "hierarchy",
        "link_graph",
        "recent_activity",
        "export_backup",
        # 0.3 안에서 갈린 이름 둘 — 같은 판·이행 열을 번호로 자르는
        # 문과 시각으로 자르는 문이 대상어를 나눠 쓰면서 물러났다.
        "get_node_changelog",
        "get_latest_changes",
        # 0.3이 세웠다가 내린 두 문 — 창에 남은 옛 전사가 이 이름을
        # 나르므로 부류는 기본 표에 남는다.
        "amend_resolved_node",
        "delete_leaf",
    }
)


def test_부류_열이_창_패키지의_기본_표와_겹치지_않는다() -> None:
    """정본은 카탈로그의 부류 열이고, 창의 기본 표는 **옛 이름 전용**이다.

    두 표가 같은 이름을 말하면 무대마다 다른 것이 접힌다. 지금 열려 있는 문은
    카탈로그에서만 나오고, 은퇴한 이름은 기본 표에서만 나온다.
    """
    catalog = tool_classes()

    assert set(catalog) & set(DEFAULT_TOOL_CLASSES) == set()
    assert set(DEFAULT_TOOL_CLASSES) == _RETIRED_NAMES
    # 표 밖 규칙과 같은 답이라도 «옛 이름 전량»이 적혀 있어야 한다.
    assert DEFAULT_TOOL_CLASSES["export_backup"] == TOOL_GENERAL


def test_문의_이름_서른여섯이_고정이다() -> None:
    """이름은 계약이다 — 표면이 광고하는 전량을 여기서 못박는다."""
    assert sorted(tool_classes()) == sorted(
        (
            "commit_draft",
            "commit_draft_as_verdict",
            "create_draft",
            "discard_draft",
            "export_to_backup",
            "get_changelog_during_period",
            "get_changelog_of_node",
            "get_links_around_nodes",
            "get_node_revision",
            "get_nodes",
            "get_subtree",
            "get_unresolved_leaves",
            "mark_citation_as_reflection_followup",
            "modify_and_commit_draft",
            "modify_and_commit_draft_as_verdict",
            "move_concept_subtree",
            "move_leaf_to_other_stage",
            "move_subtree_if_none_resolved",
            "retrieve_nodes",
            "supersede_node_by_newer_leaf",
            # 과다하거나 섞인 node를 둘로 가르는 문.
            "split_node_by_chunks",
            # 복구 병합의 문 다섯.
            "plan_recovery_merge",
            "get_recovery_merge",
            "decide_recovery_bundle",
            "apply_recovery_merge",
            "rehearse_recovery_merge",
            "get_recovery_origin",
            # 호출자의 쓰기 집합.
            "declare_roles",
            # 일의 판단 원장을 쓰는 문 넷과 밀린 일 조회.
            "claim_parent_coverage",
            "set_node_priority",
            "defer_node_until",
            "cancel_node_deferral",
            "get_waiting_work",
            # 처분의 문 둘.
            "close_node_as_legacy",
            "mark_citation_as_takeover",
            # 명사·컨셉의 전용 문 넷.
            "create_noun_draft",
            "modify_and_commit_noun_draft",
            "create_concept_draft",
            "modify_and_commit_concept_draft",
            # 리뷰 참고 보고서.
            "get_upstream_report",
            # 함수에 넣는 chain.
            "get_work_chain_omitting_bodies_in_context",
            # 프로젝트 사이 메시지의 문 셋과 안 읽은 메시지.
            "send_project_message",
            "get_project_messages",
            "wait_for_project_message",
            "get_unread_project_messages",
        )
    )


def test_이력_두_문은_새_이름으로만_광고된다(stage: SurfaceStage) -> None:
    """대상어를 나눠 쓰는 두 이름만 서고, 옛 이름은 광고에 없다.

    옛 이름이 카탈로그에 함께 남으면 부르는 쪽은 같은 문을 두 이름으로 보고,
    그중 하나는 아무도 안 고치는 사본이 된다.
    """
    catalog = _catalog(stage)

    assert "get_changelog_of_node" in catalog
    assert "get_changelog_during_period" in catalog
    for retired in ("get_node_changelog", "get_latest_changes"):
        assert retired not in catalog
        for spec in catalog.values():
            assert retired not in spec.description, (spec.name, retired)
    # 부류 열도 새 이름으로 선다 — 창은 여기서 두 문의 부류를 읽는다.
    classes = tool_classes()
    assert classes["get_changelog_of_node"] == TOOL_SEARCH
    assert classes["get_changelog_during_period"] == TOOL_SEARCH


def test_이력_두_문의_옛_이름은_창의_유산_표에_남는다() -> None:
    """옛 전사에서 그 호출을 만나는 인식기가 부류를 잃지 않는다.

    카탈로그는 «지금 열려 있는 문»만 싣고, 창에 남은 옛 이름의 부류는 기본 표
    한 자리에서 나온다(선례: 앞선 개명의 옛 이름 열일곱).
    """
    for retired in ("get_node_changelog", "get_latest_changes"):
        assert DEFAULT_TOOL_CLASSES[retired] == TOOL_SEARCH
        assert classify_by_default_table(retired) == TOOL_SEARCH


def test_문의_부류는_설계가_정한_셋으로_갈린다() -> None:
    """접근점 열일곱 · 탐색 아홉 · 일반 여덟 — 번호를 지목한 의도가 접근점이다.

    복구의 문 넷은 원본의 번호를 나르므로 이 저장소의 접근점이 아니고, 출처
    역조회만 이 저장소의 번호 하나를 지목한다.
    """
    catalog = tool_classes()

    def named(tool_class: str) -> List[str]:
        return sorted(
            name for name, one in catalog.items() if one == tool_class
        )

    assert named(TOOL_ACCESS) == [
        "cancel_node_deferral",
        "claim_parent_coverage",
        "close_node_as_legacy",
        "commit_draft",
        "commit_draft_as_verdict",
        "defer_node_until",
        "get_nodes",
        "get_recovery_origin",
        "mark_citation_as_reflection_followup",
        "mark_citation_as_takeover",
        "modify_and_commit_concept_draft",
        "modify_and_commit_draft",
        "modify_and_commit_draft_as_verdict",
        "modify_and_commit_noun_draft",
        "move_concept_subtree",
        "move_leaf_to_other_stage",
        "move_subtree_if_none_resolved",
        "set_node_priority",
        "split_node_by_chunks",
        "supersede_node_by_newer_leaf",
    ]
    assert named(TOOL_SEARCH) == [
        "create_concept_draft",
        "create_draft",
        "create_noun_draft",
        "get_changelog_during_period",
        "get_changelog_of_node",
        "get_links_around_nodes",
        "get_node_revision",
        "get_subtree",
        "get_unresolved_leaves",
        "get_upstream_report",
        "get_waiting_work",
        "get_work_chain_omitting_bodies_in_context",
        "retrieve_nodes",
    ]
    assert named(TOOL_GENERAL) == [
        "apply_recovery_merge",
        "decide_recovery_bundle",
        "declare_roles",
        "discard_draft",
        "export_to_backup",
        "get_project_messages",
        "get_recovery_merge",
        "get_unread_project_messages",
        "plan_recovery_merge",
        "rehearse_recovery_merge",
        "send_project_message",
        "wait_for_project_message",
    ]


def test_부류는_광고에_안_실린다(stage: SurfaceStage) -> None:
    """부르는 쪽이 고르는 데 쓰는 사실이 아니다 — MCP 목록의 꼴은 그대로다."""
    spec = _catalog(stage)["get_nodes"]

    advertised = spec.advertised()

    assert spec.tool_class == TOOL_ACCESS
    assert sorted(advertised) == ["description", "inputSchema", "name"]


# ------------------------------------------------------------------ 인자 이름


# 각 문이 받는 인자 전량 — «타입 접미»의 규약이 여기서 굳는다.
_ARGUMENTS: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "create_draft": (
        ("summary_text", "body_text", "stage_name", "parent_no"),
        ("replaces_no", "adopted_child_nos", "author_text"),
    ),
    "commit_draft": (
        ("draft_no", "parent_no"),
        (
            "cited_nos",
            "sibling_complement_nos",
            "decision_fit_by_no",
            "followed_up_reflection_nos",
            "covers_parent_tag",
            "remaining_sibling_nos",
            "taken_over_nos",
            "supersedes_own_recent_no",
            "replacement_reason_no",
            "author_text",
            "decision_relevance_tag",
            "relevance_decision_no",
        ),
    ),
    "modify_and_commit_draft": (
        ("draft_no", "summary_text", "body_text", "stage_name", "parent_no"),
        (
            "cited_nos",
            "sibling_complement_nos",
            "decision_fit_by_no",
            "followed_up_reflection_nos",
            "covers_parent_tag",
            "remaining_sibling_nos",
            "taken_over_nos",
            "supersedes_own_recent_no",
            "replacement_reason_no",
            "author_text",
            "decision_relevance_tag",
            "relevance_decision_no",
        ),
    ),
    "commit_draft_as_verdict": (
        ("draft_no", "parent_no"),
        (
            "cited_nos",
            "sibling_complement_nos",
            "decision_fit_by_no",
            "followed_up_reflection_nos",
            "covers_parent_tag",
            "remaining_sibling_nos",
            "taken_over_nos",
            "supersedes_own_recent_no",
            "replacement_reason_no",
            "author_text",
        ),
    ),
    "modify_and_commit_draft_as_verdict": (
        (
            "draft_no",
            "summary_text",
            "body_text",
            "stage_name",
            "parent_no",
        ),
        (
            "cited_nos",
            "sibling_complement_nos",
            "decision_fit_by_no",
            "followed_up_reflection_nos",
            "covers_parent_tag",
            "remaining_sibling_nos",
            "taken_over_nos",
            "supersedes_own_recent_no",
            "replacement_reason_no",
            "author_text",
        ),
    ),
    "discard_draft": (("draft_no", "reason_text"), ("duplicate_of_no",)),
    "move_subtree_if_none_resolved": (
        ("node_no", "new_parent_no", "expected_body_text", "reason_text"),
        ("author_text",),
    ),
    "move_leaf_to_other_stage": (
        (
            "node_no",
            "new_parent_no",
            "expected_body_text",
            "reason_text",
            "new_stage_name",
        ),
        ("author_text",),
    ),
    "move_concept_subtree": (
        ("concept_no", "new_parent_no", "expected_body_text", "reason_text"),
        ("author_text",),
    ),
    "supersede_node_by_newer_leaf": (
        (
            "node_no",
            "leaf_no",
            "target_expected_body_text",
            "successor_expected_body_text",
            "reason_no",
        ),
        ("author_text",),
    ),
    "split_node_by_chunks": (
        (
            "node_no",
            "expected_body_text",
            "successor_summary_text",
            "successor_addition_text",
            "successor_chunk_texts",
            "sibling_summary_text",
            "sibling_addition_text",
            "sibling_chunk_texts",
        ),
        ("successor_child_nos", "sibling_child_nos", "author_text"),
    ),
    "mark_citation_as_reflection_followup": (
        (
            "reflection_no",
            "followup_no",
            "reflection_expected_body_text",
            "followup_expected_body_text",
        ),
        ("author_text",),
    ),
    "retrieve_nodes": (
        ("query_text",),
        ("stage_names", "ancestor_no", "after_time", "before_time", "candidate_cosine_floor", "project_text"),
    ),
    "get_nodes": (("node_nos",), ("project_text",)),
    "get_changelog_of_node": (("node_no",), ("project_text",)),
    "get_node_revision": (("node_no", "revision_ordinal"), ("project_text",)),
    "get_subtree": (
        (),
        (
            "subtree_root_no",
            "state_tags",
            "stage_names",
            "depth_max",
            "node_max",
            "char_max",
            "cursor_text",
            "project_text",
        ),
    ),
    "get_unresolved_leaves": (
        (),
        ("subtree_root_no", "depth_max", "node_max", "char_max", "project_text"),
    ),
    "get_links_around_nodes": (("seed_nos", "radius_max"), ("node_max", "project_text")),
    "get_changelog_during_period": (
        (),
        ("row_max", "after_time", "before_time", "project_text"),
    ),
    "export_to_backup": ((), ()),
    "plan_recovery_merge": (("source_name", "scope_root_nos"), ("policy_id", "stage_answer_by_source_name")),
    "get_recovery_merge": (
        ("recovery_id",),
        ("section_tag", "bundle_max", "cursor_no"),
    ),
    "decide_recovery_bundle": (
        ("recovery_id", "plan_version", "bundle_id", "decision_tag", "reason_text"),
        ("target_parent_no", "evidence_nos"),
    ),
    "apply_recovery_merge": (("recovery_id", "plan_digest"), ()),
    "rehearse_recovery_merge": (("recovery_id", "plan_digest"), ()),
    "get_recovery_origin": (("node_no",), ()),
    "declare_roles": (("role_names",), ()),
    # 일의 판단 원장을 쓰는 문 넷과 밀린 일 조회.
    "claim_parent_coverage": (
        ("node_no", "covers_parent_tag"),
        ("remaining_sibling_nos", "author_text"),
    ),
    # 명사·컨셉의 전용 문 넷.
    "create_noun_draft": (("parent_no", "term_text", "number_tag", "definition_text"),
                          ("singular_noun_no", "replaces_no", "author_text")),
    "modify_and_commit_noun_draft": (
        ("draft_no", "parent_no", "term_text", "number_tag", "definition_text"),
        ("singular_noun_no", "cited_nos", "sibling_complement_nos", "supersedes_own_recent_no",
         "replacement_reason_no", "author_text"),
    ),
    "create_concept_draft": (
        ("parent_no", "subject_noun_nos", "verb_text", "reason_text", "source_text"),
        ("object_noun_nos", "subject_qualifier_texts", "object_qualifier_texts", "verb_qualifier_texts",
         "reason_node_nos", "assumption_texts", "assumption_node_nos", "replaces_no",
         "adopted_child_nos", "author_text"),
    ),
    "modify_and_commit_concept_draft": (
        ("draft_no", "parent_no", "subject_noun_nos", "verb_text", "reason_text", "source_text"),
        ("object_noun_nos", "subject_qualifier_texts", "object_qualifier_texts", "verb_qualifier_texts",
         "reason_node_nos", "assumption_texts", "assumption_node_nos", "cited_nos",
         "sibling_complement_nos", "supersedes_own_recent_no", "replacement_reason_no", "author_text"),
    ),
    "set_node_priority": (("node_no", "priority_tag"), ()),
    "defer_node_until": (("node_no", "first_nos"), ()),
    "cancel_node_deferral": (("node_no", "first_nos"), ()),
    "get_waiting_work": ((), ("origin_no", "char_max", "project_text")),
    "close_node_as_legacy": (("node_no", "reason_text"), ()),
    "mark_citation_as_takeover": (("node_no", "cited_no"), ()),
    "get_upstream_report": ((), ("node_no", "char_max", "cursor_text", "project_text")),
    "get_work_chain_omitting_bodies_in_context": ((), ("node_nos", "char_max", "cursor_text")),
    # 프로젝트 사이 메시지의 문 둘.
    "send_project_message": (("project_text", "body_text"), ("thread_id", "author_text")),
    "get_project_messages": (("project_text",), ("thread_id",)),
    "wait_for_project_message": (("project_text", "thread_id", "seconds_max"), ()),
    "get_unread_project_messages": ((), ()),
}


def test_문마다_받는_인자의_이름이_고정이다(stage: SurfaceStage) -> None:
    """스키마와 검증이 한 선언에서 나오므로, 그 선언의 이름 전량을 못박는다."""
    catalog = _catalog(stage)

    assert sorted(catalog) == sorted(_ARGUMENTS)
    for name, (required, optional) in _ARGUMENTS.items():
        shape = catalog[name].shape
        assert shape.required_names() == required, name
        assert shape.optional_names() == optional, name
        schema = catalog[name].advertised()["inputSchema"]
        assert sorted(schema["properties"]) == sorted(required + optional), name
        assert schema["required"] == list(required), name
        assert schema["additionalProperties"] is False, name


def test_어느_확정_문에도_판정_값_칸이_없다(stage: SurfaceStage) -> None:
    """확정 넷의 스키마에 ``verdict_tag`` 는 **존재하지 않는다**.

    verdict의 값은 done 하나라 판정 문으로 commit하는 것 자체가 그 값이다. 없는
    것이 관례가 아니라 선언이라, 보내면 «선언 밖 키»로 그 자리에서 죽는다.
    """
    catalog = _catalog(stage)

    for door in (
        "commit_draft",
        "modify_and_commit_draft",
        "commit_draft_as_verdict",
        "modify_and_commit_draft_as_verdict",
    ):
        properties = catalog[door].advertised()["inputSchema"]["properties"]
        assert "verdict_tag" not in properties, door
        assert "verdict_tag" not in catalog[door].description, door


_SECTION_HEADS: Tuple[str, ...] = (
    "USE WHEN ",
    "ARGUMENTS\n",
    "REFUSED WHEN\n",
    "RETURNS\n",
)

_JARGON: Tuple[str, ...] = (
    "reservation",
    "reserve",
    "register",
    "recall",
    "pinpoint",
    "knot",
    "gist",
    "disposition",
    "confrontation",
    "door",
    "item",
    "ladder",
    "layer",
)

_ARGUMENT_LINE = re.compile(
    r"^  (?P<name>[a-z_]+) \((?P<kind>[a-z\[\]]+), "
    r"(?P<need>required|optional)\)"
)

_JSON_KIND = {
    ("string", None): "str",
    ("integer", None): "int",
    ("number", None): "number",
    ("boolean", None): "bool",
    ("array", "integer"): "int[]",
    ("array", "string"): "str[]",
    ("object", None): "object",
}


def _declared_arguments(spec: ToolSpec) -> Dict[str, Tuple[str, str, str]]:
    """선언된 인자 한 벌 — 광고되는 스키마 그대로 읽는다."""
    schema = spec.advertised()["inputSchema"]
    required = set(spec.shape.required_names())
    declared: Dict[str, Tuple[str, str, str]] = {}
    for name, described in schema["properties"].items():
        items = described.get("items", {}).get("type")
        kind = _JSON_KIND[(described["type"], items)]
        declared[name] = (
            name,
            kind,
            "required" if name in required else "optional",
        )
    return declared


def _argument_rows(description: str) -> List[Tuple[str, str, str]]:
    """설명의 ARGUMENTS 절을 (이름·꼴·필수 여부)로 판다."""
    body = description.split("ARGUMENTS\n", 1)[1]
    rows: List[Tuple[str, str, str]] = []
    for line in body.splitlines():
        if not line.strip():
            break
        found = _ARGUMENT_LINE.match(line)
        if found is None:
            continue
        rows.append(
            (found["name"], found["kind"], found["need"])
        )
    return rows


def test_설명_스물이_여섯_절을_차례로_갖는다(stage: SurfaceStage) -> None:
    """낯선 독자가 «무엇을 하고 무엇을 거절하는가»를 같은 자리에서 읽는다."""
    for name, spec in _catalog(stage).items():
        described = spec.description
        at = -1
        for head in _SECTION_HEADS:
            found = described.find(head)
            assert found > 0, (name, head)
            assert found > at, (name, head)
            at = found
        # 한 줄 정의가 먼저 선다 — 첫 절 앞에 문장이 있다.
        assert described.index("USE WHEN ") > 0, name
        # 효과 절은 쓰는 문과 읽는 문에서 이름이 갈린다.
        assert ("EFFECT\n" in described) != ("READS\n" in described), name


def test_설명의_인자_표가_스키마와_같다(stage: SurfaceStage) -> None:
    """ARGUMENTS 절은 RequestShape와 대조된다 — 설명과 스키마는 한 사실이다."""
    for name, spec in _catalog(stage).items():
        rows = {one[0]: one for one in _argument_rows(spec.description)}
        declared = _declared_arguments(spec)
        assert sorted(rows) == sorted(declared), name
        for argument, row in rows.items():
            assert row == declared[argument], (name, row)


def test_설명에_저장소_은어가_없다(stage: SurfaceStage) -> None:
    """설명은 낯선 독자가 읽는 자리다 — 안에서만 통하는 낱말을 쓰지 않는다."""
    for name, spec in _catalog(stage).items():
        for jargon in _JARGON:
            found = re.search(
                rf"\b{jargon}\b", spec.description, re.IGNORECASE
            )
            assert found is None, (name, jargon)


def test_초안_설명이_고를_문_넷을_말한다(stage: SurfaceStage) -> None:
    """응답의 ``registration_doors`` 가 무엇을 고르는지가 문면에 있다."""
    described = _catalog(stage)["create_draft"].description

    for door in (
        "commit_draft",
        "modify_and_commit_draft",
        "commit_draft_as_verdict",
        "modify_and_commit_draft_as_verdict",
    ):
        assert f"`{door}`" in described or door in described
    assert "commit_calls" in described
    # 은어는 걷혔다 — 낯선 독자가 읽는 자리다.
    for jargon in ("reservation", "reserve_item", "knot", "gist", "pinpoint"):
        assert re.search(rf"\b{jargon}\b", described) is None, jargon


def test_모든_설명에서_옛_이름이_사라졌다(stage: SurfaceStage) -> None:
    """설명은 «지금 열려 있는 문»만 가리킨다 — 은퇴한 이름도 걷힌 인자도 없다.

    ``root_flag`` 가 함께 서는 이유: 뿌리 특례가 걷혀 ``parent_no``
    가 모든 문에서 필수이고, 설명이 그 이름을 계속 부르면 부르는 쪽이 선언에 없는
    키를 보내 «선언 밖 키»로 거절당한다.
    """
    for spec in _catalog(stage).values():
        for retired in _RETIRED_NAMES - {"version", "history", "recall"}:
            assert retired not in spec.description, (spec.name, retired)
        assert "root_flag" not in spec.description, spec.name


# ------------------------------------------------------- REFUSED WHEN 절


_REFUSAL_LINE = re.compile(r"^\s{2,}([A-Z][A-Z_]+) — ", re.M)


def _refused_codes(description: str) -> frozenset[str]:
    """REFUSED WHEN 절이 문서화한 코드 집합 — 절이 끝나는 자리까지만 읽는다."""
    body = description.split("REFUSED WHEN\n", 1)[1]
    for head in ("EFFECT\n", "READS\n"):
        if head in body:
            body = body.split(head, 1)[0]
    return frozenset(_REFUSAL_LINE.findall(body))


def test_설명이_문서화한_거절_코드가_그_문이_낼_수_있는_전량이다(
    stage: SurfaceStage,
) -> None:
    """★거절이 값이 된 뒤 **조건의 산문은 이 절 하나**에 산다.

    그래서 이 절과 실물이 갈리면 부르는 쪽은 받은 코드의 뜻을 어디에서도 못
    읽는다. 표(:data:`~lncontext.interface_text.TOOL_REFUSAL_CODES`)는
    :mod:`tests.surface.test_refusal_remedies` 가 «실제로 만난 코드가 그 안인가»로
    함께 문다 — 두 시험이 한 표를 읽으므로 설명과 코드가 따로 낡을 자리가 없다.
    """
    catalog = _catalog(stage)
    assert sorted(catalog) == sorted(TOOL_REFUSAL_CODES)
    for name, spec in catalog.items():
        assert _refused_codes(spec.description) == TOOL_REFUSAL_CODES[name], (
            name,
            sorted(_refused_codes(spec.description)),
            sorted(TOOL_REFUSAL_CODES[name]),
        )


def test_거절의_공통_꼴은_초안_설명_한_편에만_선다(
    stage: SurfaceStage,
) -> None:
    """봉투의 꼴과 코드 일곱의 뜻은 수명에 한 번만 말한다.

    열여덟 편에 흩으면 같은 문단의 사본이 열여덟이 되고 그중 하나가 낡는다.
    """
    catalog = _catalog(stage)
    described = [
        name
        for name, spec in catalog.items()
        if '"faults"' in spec.description or "faults:" in spec.description
    ]
    assert described == ["create_draft"], described


# ------------------------------------------------ 신뢰 수준


def test_the_transition_table_annotates_each_declared_level(
    stage: SurfaceStage, injected_stage: SurfaceStage
) -> None:
    """전이 표 렌더가 stage별 수준을 주석으로 싣고, 선언이 없으면 싣지 않는다."""
    reserve = _catalog(stage)["create_draft"].description
    table = reserve.rsplit("\nSTAGES\n", 1)[1]
    idea_block = table.split("  idea → {idea", 1)[1].split("  probe →", 1)[0]
    probe_block = table.split("  probe → {probe", 1)[1].split("  potential_problem →", 1)[0]
    assert "reliability_level_tag is unconfirmed" in idea_block
    assert "the stage concept" in idea_block
    assert "adopted_by_nos" in idea_block
    assert "reliability_level_tag is observed" in probe_block
    concept_block = table.split("  concept →", 1)[1].split("  structure →", 1)[0]
    assert "reliability_level_tag" not in concept_block

    injected = _catalog(injected_stage)["create_draft"].description
    injected_table = injected.rsplit("\nSTAGES\n", 1)[1]
    assert "reliability_level_tag is" not in injected_table


def test_the_search_and_lookup_returns_name_the_new_fields(
    stage: SurfaceStage,
) -> None:
    catalog = _catalog(stage)
    for name in ("retrieve_nodes", "create_draft"):
        described = catalog[name].description
        returns = described.split("RETURNS\n", 1)[1]
        assert "unconfirmed_nodes" in returns, name
        assert "reliability_level_tag" in returns, name
        assert "adopted_by_nos" in returns, name
    returns = catalog["get_nodes"].description.split("RETURNS\n", 1)[1]
    assert "reliability_level_tag" in returns
    assert "adopted_by_nos" in returns
