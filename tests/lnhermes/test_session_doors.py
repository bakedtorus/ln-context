"""Hermes direct 의 세션별 문 — 조립 하나 위에 세션마다 장부 한 벌.

hermes 는 호출 전에 session_id 를 주므로 문을 세우는 자리에서 곧 결속한다. 같은
저장소의 두 세션은 조립을 나눠 쓰되 «이미 보여 줬다»는 각자의 것이고, 한 세션의
compact(어댑터의 epoch 알림)는 그 세션의 장부만 비운다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from concept_sentence import concept_verb_parts
from host_stage import agent_stub
from surface_stage import FakeEmbedder, index_nos, stage_settings

from lncontext.body import product_stage_ids as ids
from lncontext.interface_text import (
    NOTICE_BODIES_SENT_IN_FULL,
    ROOT_NODE_NO,
)
from lncontextservice.confrontation_policy import POLICY_FILE_NAME as CONFRONTATION_POLICY_FILE_NAME
from lncontextservice.surface.context_stamp import client_context_of
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontextservice.surface.session_state import SessionKey, SessionStateFile
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, STORE_FILE_NAME
from lnhermes.session_store import SessionStore
from lnhermes.surface_doors import SurfaceDoors
from lnhermes.surface_registry import REGISTRY
from lncontextservice.caller_names import HERMES_NAMESPACE
from lnhermes.window_context_engine import WindowContextEngine

GENERATION = "generation"
CONCEPT = "concept"


def _project(root: Path, name: str) -> Path:
    directory = root / name
    (directory / STORE_DIRECTORY_NAME).mkdir(parents=True)
    (directory / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()  # 디렉터리만으로는 껍데기다
    return directory


def _session(session_id: str, cwd: Path) -> WindowContextEngine:
    agent_stub().cwd = str(cwd)
    engine = WindowContextEngine()
    engine.on_session_start(session_id, model="시험모델")
    return engine


def _build(store: SessionStore) -> ServiceAssembly:
    database_path, cache_path = store.paths()
    # 시험 임베더의 코사인은 측정된 모델의 것이 아니라 대면 문턱(제품 기본 0.7)을 연다 — 표면 무대와 같은 꼴.
    policy_file = Path(database_path).parent / CONFRONTATION_POLICY_FILE_NAME
    if not policy_file.exists():
        policy_file.write_text(json.dumps({"similarity_floor": -1.0}), encoding="utf-8")
    return ServiceAssembly.open(
        database_path=database_path, cache_path=cache_path,
        settings=stage_settings(), embedder=FakeEmbedder(), background_fill=False,
    )


@pytest.fixture(autouse=True)
def _registry() -> Any:
    REGISTRY.install(_build)
    yield
    REGISTRY.reset()


def _answered(doors: SurfaceDoors, name: str, arguments: Any, session_id: str | None) -> Dict[str, Any]:
    text = doors.answer(name, arguments, session_id)
    assert isinstance(text, str)
    return json.loads(text)



def _declare(doors: SurfaceDoors, session_id: str) -> None:
    declared = _answered(doors, "declare_roles", {"role_names": ["designer"]}, session_id)
    assert declared["ok"], declared


def _generation(doors: SurfaceDoors, session_id: str) -> int:
    listed = _answered(doors, "get_subtree", {}, session_id)
    for row in listed["result"].get("rows", ()):
        if row.get("stage_tag") == GENERATION:
            return int(row["node_no"])
    _declare(doors, session_id)
    opened = _answered(doors, "create_draft", {
        "summary_text": "세대", "body_text": "세대의 본문", "stage_name": GENERATION,
        "parent_no": ROOT_NODE_NO, "author_text": "시험",
    }, session_id)
    committed = _answered(doors, "commit_draft", {
        "draft_no": opened["result"]["draft_no"], "parent_no": ROOT_NODE_NO,
    }, session_id)
    return int(committed["result"]["node_no"])


def _subject(doors: SurfaceDoors, session_id: str) -> int:
    """concept 초안의 주어 명사 — 서 있으면 그것, 없으면 그 세션이 명사 문으로 세운다."""
    listed = _answered(doors, "get_subtree", {}, session_id)
    for row in listed["result"].get("rows", ()):
        if row.get("stage_tag") == "noun":
            return int(row["node_no"])
    _declare(doors, session_id)
    opened = _answered(doors, "create_noun_draft", {
        "parent_no": ROOT_NODE_NO, "term_text": "시험 주어", "number_tag": "singular", "definition_text": "주어",
    }, session_id)
    committed = _answered(doors, "commit_draft", opened["result"]["commit_calls"]["commit_draft"]["arguments"],
                          session_id)
    return int(committed["result"]["node_no"])


def _draft(doors: SurfaceDoors, session_id: str, summary: str, parent: int) -> Dict[str, Any]:
    subject = _subject(doors, session_id)
    _declare(doors, session_id)
    # concept 의 초안은 그 전용 문으로 연다.
    answer = _answered(doors, "create_concept_draft", {
        "subject_noun_nos": [subject], **concept_verb_parts(summary),
        "source_text": "시험 결정", "reason_text": f"{summary}의 본문",
        "parent_no": parent, "author_text": "시험",
    }, session_id)
    assert answer["ok"], answer
    return answer


def _already(answer: Dict[str, Any]) -> List[int]:
    return index_nos(answer["result"]["similarity_report"].get("already_shown_nos", []))


def _second_generation(doors: SurfaceDoors, session_id: str) -> int:
    """초안을 여는 둘째 세대 — 같은 세대의 concept 초안이면 심은 concept이 형제 칸으로 가고
    유사도 히트가 되지 않는다. 심기 전에 세운다."""
    _declare(doors, session_id)
    opened = _answered(doors, "create_draft", {
        "summary_text": "초안을 여는 세대", "body_text": "초안을 여는 세대의 본문",
        "stage_name": GENERATION, "parent_no": ROOT_NODE_NO, "author_text": "시험",
    }, session_id)
    committed = _answered(doors, "commit_draft", {
        "draft_no": opened["result"]["draft_no"], "parent_no": ROOT_NODE_NO,
    }, session_id)
    assert committed["ok"], committed
    return int(committed["result"]["node_no"])


def _plant(doors: SurfaceDoors, session_id: str, summary: str, parent: int) -> int:
    opened = _draft(doors, session_id, summary, parent)
    committed = _answered(doors, "commit_draft", {
        "draft_no": opened["result"]["draft_no"], "parent_no": parent,
    }, session_id)
    assert committed["ok"], committed
    return int(committed["result"]["node_no"])


def test_two_sessions_share_one_assembly_but_not_one_ledger(tmp_path: Path) -> None:
    project = _project(tmp_path, "one")
    _session("A", project)
    _session("B", project)
    _session("P", project)
    doors = SurfaceDoors()
    generation = _generation(doors, "P")
    elsewhere = _second_generation(doors, "P")
    # A third session plants the node: a writer has already seen what it wrote, so A and B meet it fresh.
    sibling = _plant(doors, "P", "자리를 지키는 컨셉", generation)
    assert sibling in _already(_draft(doors, "P", "P 의 물음", elsewhere))

    assert len(REGISTRY.opened()) == 1
    assert sibling not in _already(_draft(doors, "A", "A 첫 물음", elsewhere))
    assert sibling in _already(_draft(doors, "A", "A 둘째 물음", elsewhere))
    assert sibling not in _already(_draft(doors, "B", "B 첫 물음", elsewhere))
    assert sibling in _already(_draft(doors, "B", "B 둘째 물음", elsewhere))
    assert len(REGISTRY.opened()) == 1

    # 문을 세운 자리에서 곧 결속했다 — 문맥 = 세션 키.
    state = SessionStateFile.beside(str(project / STORE_DIRECTORY_NAME / "store.sqlite3"))
    assert state is not None
    assert state.bound_session_of("hermes:A") == "hermes:A"
    assert state.bound_session_of("hermes:B") == "hermes:B"
    answer = _draft(doors, "A", "식별자 확인", elsewhere)
    assert client_context_of(answer) == "hermes:A"


def test_a_compact_of_one_session_resupplies_only_that_session(tmp_path: Path) -> None:
    project = _project(tmp_path, "one")
    engine_a = _session("A", project)
    _session("B", project)
    doors = SurfaceDoors()
    generation = _generation(doors, "A")
    elsewhere = _second_generation(doors, "A")
    sibling = _plant(doors, "A", "자리를 지키는 컨셉", generation)
    _draft(doors, "A", "A 첫 물음", elsewhere)
    _draft(doors, "B", "B 첫 물음", elsewhere)
    assert sibling in _already(_draft(doors, "A", "A 둘째 물음", elsewhere))
    assert sibling in _already(_draft(doors, "B", "B 둘째 물음", elsewhere))

    # 어댑터의 compact 경계 — 공급 소비점에서 그 세션의 epoch 를 알린다.
    engine_a.on_session_start("A", model="시험모델", boundary_reason="compression")
    assert engine_a.supply_for_turn("A", is_first_turn=False) is not None

    assert sibling not in _already(_draft(doors, "A", "A compact 뒤 물음", elsewhere))
    assert sibling in _already(_draft(doors, "B", "B 는 그대로", elsewhere))


def test_a_call_without_a_session_id_suspends_elision_and_is_not_cached(tmp_path: Path) -> None:
    """빈 ID 를 공용 세션에 모으지 않는다."""
    project = _project(tmp_path, "one")
    _session("A", project)
    doors = SurfaceDoors()
    generation = _generation(doors, "A")
    elsewhere = _second_generation(doors, "A")
    sibling = _plant(doors, "A", "자리를 지키는 컨셉", generation)
    _draft(doors, "A", "A 첫 물음", elsewhere)
    assert sibling in _already(_draft(doors, "A", "A 둘째 물음", elsewhere))

    def anonymous() -> Dict[str, Any]:
        return _answered(doors, "retrieve_nodes", {"query_text": "자리를 지키는 컨셉"}, None)

    first = anonymous()
    assert first["ok"], first
    kinds = {one["kind_tag"] for one in first.get("notices", ())}
    assert NOTICE_BODIES_SENT_IN_FULL in kinds
    for answer in (first, anonymous()):  # 세션 간 생략이 없다
        assert sibling in [one["node_no"] for one in answer["result"]["similar_nodes"]]
    assert client_context_of(first) == ""


def test_the_session_key_carries_the_hermes_namespace() -> None:
    assert SessionKey(HERMES_NAMESPACE, "S").text() == "hermes:S"


def test_each_hermes_session_keeps_its_written_list_in_memory(tmp_path: Path) -> None:
    """Hermes 로컬의 written_nos 는 세션 문의 메모리에 산다.

    운용 파일에는 적지 않고, 기점 없는 지도는 부른 세션의 목록에서 선다.
    """
    project = _project(tmp_path, "one")
    _session("A", project)
    _session("B", project)
    doors = SurfaceDoors()
    generation = _generation(doors, "A")
    mine = _plant(doors, "A", "A 가 쓴 컨셉", generation)
    theirs = _plant(doors, "B", "B 가 쓴 컨셉", generation)

    a_map = _answered(doors, "get_unresolved_leaves", {}, "A")["result"]
    assert a_map["map_basis"] == "session_writes"
    assert [row["node_no"] for row in a_map["entries"]] == [mine]
    b_map = _answered(doors, "get_unresolved_leaves", {}, "B")["result"]
    assert [row["node_no"] for row in b_map["entries"]] == [theirs]

    state = SessionStateFile.beside(str(project / STORE_DIRECTORY_NAME / "store.sqlite3"))
    assert state is not None
    assert state.written_nos(SessionKey(HERMES_NAMESPACE, "A")) == ()


def _caller_of(doors: SurfaceDoors, session_id: str, node_no: int, ordinal: int) -> Any:
    answered = _answered(doors, "get_node_revision", {
        "node_no": node_no, "revision_ordinal": ordinal,
    }, session_id)
    assert answered["ok"], answered
    return answered["result"]["caller_key"]


def _retag(doors: SurfaceDoors, session_id: str, node_no: int, summary: str, parent: int) -> int:
    # concept 의 본문은 그 명세가 렌더한 글이다 — 읽은 그대로를 싣는다.
    read = _answered(doors, "get_nodes", {"node_nos": [node_no]}, session_id)
    moved = _answered(doors, "move_leaf_to_other_stage", {
        "node_no": node_no, "new_parent_no": parent,
        "expected_body_text": read["result"]["entries"][0]["item"]["body_text"], "new_stage_name": "structure",
        "reason_text": "구조설계였다", "author_text": "시험",
    }, session_id)
    assert moved["ok"], moved
    ordinal = moved["result"]["retag_ordinal"]
    assert isinstance(ordinal, int)
    return ordinal


def test_a_hermes_session_door_is_the_caller_of_its_revisions(tmp_path: Path) -> None:
    """세션마다 선 문이 호출자다 — 판의 호출자 칸이 그 세션 key 다.

    Hermes 자식 에이전트는 제 session_id 의 문을 열므로 제 key 를 남긴다.
    """
    project = _project(tmp_path, "one")
    _session("A", project)
    _session("A-child", project)
    doors = SurfaceDoors()
    generation = _generation(doors, "A")
    anchor = _plant(doors, "A", "구조의 자리", generation)

    mine = _plant(doors, "A", "부모 세션의 컨셉", generation)
    mine_retag = _retag(doors, "A", mine, "부모 세션의 컨셉", anchor)
    theirs = _plant(doors, "A-child", "자식 세션의 컨셉", generation)
    theirs_retag = _retag(doors, "A-child", theirs, "자식 세션의 컨셉", anchor)

    assert _caller_of(doors, "A", mine, 1) == "hermes:A"
    assert _caller_of(doors, "A", mine, mine_retag) == "hermes:A"
    assert _caller_of(doors, "A-child", theirs, 1) == "hermes:A-child"
    assert _caller_of(doors, "A-child", theirs, theirs_retag) == "hermes:A-child"


def test_a_call_without_a_session_id_holds_no_role_and_says_so(tmp_path: Path) -> None:
    """세션을 모르는 문에는 역할을 적을 칸이 없다 — 선언은 성공이라 답하지 않고, 쓰기는 무변경으로 거절된다."""
    project = _project(tmp_path, "one")
    _session("A", project)
    doors = SurfaceDoors()
    generation = _generation(doors, "A")
    before = _answered(doors, "get_subtree", {}, "A")["result"]["rows"]
    [fault] = _answered(doors, "declare_roles", {"role_names": ["designer"]}, None)["rejection"]["faults"]
    assert (fault["code"], fault["reason_tag"]) == ("NOT_RECOVERABLE", "role_needs_session")
    assert "without a session id" in fault["manual_text"]
    refused = _answered(doors, "create_draft", {
        "summary_text": "세션 없는 컨셉", "body_text": "세션 없는 컨셉의 본문",
        "stage_name": CONCEPT, "parent_no": generation, "author_text": "시험",
    }, None)
    assert refused["rejection"]["faults"][0]["next_tool"] == "declare_roles"
    assert _answered(doors, "get_subtree", {}, "A")["result"]["rows"] == before


def test_hermes_attribution_keeps_the_session_roles_in_its_session_slot(tmp_path: Path) -> None:
    """귀속이 Hermes 의 역할을 옮기지 않는다 — 세션 문 하나의 칸이고 세션끼리 갈린다."""
    project = _project(tmp_path, "one")
    _session("A", project)
    _session("B", project)
    doors = SurfaceDoors()
    set_a = _answered(doors, "declare_roles", {"role_names": ["designer"]}, "A")
    guides = set_a["result"].pop("stage_guides")
    # Hermes 의 조립은 전역 층이 없어 코드 기본과 저장소 옆 파일뿐이다.
    asking = set_a["result"].pop("designer_asking_policy")
    assert (asking["ask_when"], asking["approval_when"]) == ("together_at_end", "explicit_only")
    assert any(one["text"].startswith("**Designer**") for one in guides)
    assert {key: value for key, value in set_a["result"].items() if not key.endswith("_stage_names")} == {
        "role_names": ["designer"], "changed_flag": True, "role_policy": "warn",
    }
    again = _answered(doors, "declare_roles", {"role_names": ["designer"]}, "A")
    assert again["result"]["changed_flag"] is False and "stage_guides" not in again["result"]
    set_b = _answered(doors, "declare_roles", {"role_names": ["designer"]}, "B")
    assert set_b["result"]["changed_flag"] is True and set_b["result"]["stage_guides"] == guides

    # 칸은 운용 파일의 그 세션 칸에 산다 — 세션끼리 갈리고, 플러그인이 다시 떠도 남는다.
    state = SessionStateFile.beside(str(project / STORE_DIRECTORY_NAME / "store.sqlite3"))
    assert state is not None
    assert state.role_ids_for("hermes:A") == (ids.DESIGNER_ID,)
    assert state.role_ids_for("hermes:B") == (ids.DESIGNER_ID,)


def test_the_body_spells_the_hermes_namespace_like_the_plugin() -> None:
    from lncontextservice.caller_names import HERMES_NAMESPACE as BODY_NAMESPACE

    assert BODY_NAMESPACE == HERMES_NAMESPACE


def test_a_hermes_direct_role_refusal_names_no_announced_policy(tmp_path: Path) -> None:
    """Hermes 의 등록 설명은 기본 카탈로그(unknown)다 — 세션 문은 안내 값을 견주지 않는다.

    세션 문은 ``tools/list`` 를 받지 않는다. 정책이 바뀐 뒤의 거절은 사유와 처방만 싣고,
    모델이 본 적 없는 안내 값(``announced_role_policy``)을 싣지 않는다.
    """
    project = _project(tmp_path, "one")
    _session("A", project)
    doors = SurfaceDoors()
    _generation(doors, "A")
    set_a = _answered(doors, "declare_roles", {"role_names": ["designer"]}, "A")
    assert set_a["result"]["role_policy"] == "warn"
    (project / STORE_DIRECTORY_NAME / "role_policy.json").write_text(
        json.dumps({"boundary": "refuse"}), encoding="utf-8",
    )
    refused = json.loads(
        doors.answer("declare_roles", {"role_names": ["implementer"]}, "A")
    )
    assert refused["ok"] is False
    fault = dict(refused["rejection"]["faults"][0])
    fault.pop("manual_text")
    assert fault == {
        "code": "NOT_RECOVERABLE",
        "reason_tag": "role_change_needs_clear",
        "remedy_command": "/clear",
        "previous_role_names": ["designer"],
    }


def test_a_compression_supplies_the_previous_role_and_the_role_is_declared_again(tmp_path: Path) -> None:
    """Hermes 의 압축 뒤 공급도 앞 역할과 다시 선언하라는 줄을 싣고, 첫 쓰기는 역할 없음으로 거절된다."""
    from lncontextservice.hooks.warm_supply import role_line

    project = _project(tmp_path, "one")
    engine = _session("A", project)
    doors = SurfaceDoors()
    assert _answered(doors, "declare_roles", {"role_names": ["designer"]}, "A")["ok"]
    generation = _generation(doors, "A")
    assert engine.supply_for_turn("A", is_first_turn=True) is not None

    engine.on_session_start("A", model="시험모델", context_length=8000, boundary_reason="compression",
                            old_session_id="A")
    supplied = engine.supply_for_turn("A", is_first_turn=False)
    assert supplied is not None
    assert supplied.endswith(role_line(("designer",)))
    assert "(they were designer)" in supplied

    opened = _answered(doors, "create_draft", {
        "summary_text": "압축 뒤의 결정", "body_text": "압축 뒤에 쓰는 결정의 본문", "stage_name": CONCEPT,
        "parent_no": generation,
    }, "A")
    fault = opened["rejection"]["faults"][0]
    assert fault["expected"] == ["designer"] and "declare_roles" in fault["manual_text"]


DESIGNER = ["designer"]
IMPLEMENTER = ["implementer"]


def _refuse(project: Path) -> None:
    (project / STORE_DIRECTORY_NAME / "role_policy.json").write_text(json.dumps({"boundary": "refuse"}), encoding="utf-8")


def test_a_restarted_plugin_still_holds_the_sessions_role(tmp_path: Path) -> None:
    """Hermes 세션의 역할은 운용 파일에 살아 플러그인이 다시 떠도 남는다."""
    project = _project(tmp_path, "one")
    _session("A", project)
    doors = SurfaceDoors()
    assert _answered(doors, "declare_roles", {"role_names": DESIGNER}, "A")["ok"]
    generation = _generation(doors, "A")
    REGISTRY.reset()
    REGISTRY.install(_build)
    again = SurfaceDoors()
    drafted = _answered(again, "create_concept_draft", {
        "subject_noun_nos": [_subject(again, "A")], **concept_verb_parts("다시 뜬 결정"),
        "source_text": "시험 결정", "reason_text": "다시 뜬 뒤에 쓰는 결정", "parent_no": generation,
    }, "A")
    assert drafted["ok"], drafted


def test_a_rotating_compression_carries_the_role_and_refuse_takes_only_that_role(tmp_path: Path) -> None:
    """압축이 새 session id 를 주면 계보가 앞 역할을 옮긴다 — 공급이 그 역할을 알리고, 새 문맥은 다시
    선언해야 쓰며, refuse 에서는 그 역할만 선언할 수 있다."""
    project = _project(tmp_path, "one")
    engine = _session("A", project)
    doors = SurfaceDoors()
    assert _answered(doors, "declare_roles", {"role_names": IMPLEMENTER}, "A")["ok"]
    assert engine.supply_for_turn("A", is_first_turn=True) is not None
    _refuse(project)

    engine.on_session_start("B", model="시험모델", context_length=8000, boundary_reason="compression",
                            old_session_id="A")
    supplied = engine.supply_for_turn("B", is_first_turn=False)
    assert supplied is not None and "(they were implementer)" in supplied
    state = SessionStateFile.beside(str(project / STORE_DIRECTORY_NAME / "store.sqlite3"))
    assert state is not None
    assert state.role_ids_for("hermes:B") == ()
    assert state.recorded_role_ids_for("hermes:B") == (ids.IMPLEMENTER_ID,)

    other = _answered(doors, "declare_roles", {"role_names": ["reviewer"]}, "B")
    assert other["ok"] is False
    assert other["rejection"]["faults"][0]["previous_role_names"] == IMPLEMENTER
    same = _answered(doors, "declare_roles", {"role_names": IMPLEMENTER}, "B")
    assert same["ok"] and same["result"]["changed_flag"] is True, same


def test_a_new_session_carries_no_role(tmp_path: Path) -> None:
    """새 세션 경계(압축이 아닌 것)는 앞 역할을 옮기지 않는다 — refuse 에서도 아무 역할이나 선언한다."""
    project = _project(tmp_path, "one")
    _session("A", project)
    doors = SurfaceDoors()
    assert _answered(doors, "declare_roles", {"role_names": IMPLEMENTER}, "A")["ok"]
    _refuse(project)
    _session("C", project)
    fresh = _answered(doors, "declare_roles", {"role_names": ["reviewer"]}, "C")
    assert fresh["ok"] and fresh["result"]["role_names"] == ["reviewer"], fresh
