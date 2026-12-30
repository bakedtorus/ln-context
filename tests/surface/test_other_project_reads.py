"""읽기 문 열 개의 project_text 갈래 — 실 조립 둘 사이의 왕복, direct 대상의 뜻 검색."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path
from typing import Dict, Iterator, Tuple

import pytest

from lncontextservice.access.store_label_door import store_label_door
from lncontextservice.installer.project_registry_step import project_registry_step
from lncontextservice.installer.store_label_step import store_label_step
from lncontext.interface_text import STAGE_CONCEPT
from lncontext.body.revision_text_port import REVISION_TEXT_TABLE_NAME
from lncontextservice.surface.other_project_reads import (
    OTHER_PROJECT_INDEX_ABSENT,
    OTHER_PROJECT_SEALED,
    PROJECT_COORDINATE,
)
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.surface.tool_catalog import ToolSpec, build_catalog
from surface_stage import REFLECTION, STRUCTURE, SurfaceStage


def _store(root: Path) -> str:
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    return str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME)


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tuple[SurfaceStage, SurfaceStage, int]]:
    """자기 조립 alpha 와, 등록부에 오른 다른 조립 beta 하나 — beta 에 concept 하나를 심는다."""
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    alpha = SurfaceStage(_store(tmp_path / "alpha"))
    beta = SurfaceStage(_store(tmp_path / "beta"))
    try:
        planted = beta.plant("beta의 결정", STAGE_CONCEPT)
        assert planted["ok"], planted
        store_label_step(tmp_path / "beta")
        project_registry_step(tmp_path / "beta", home)
        project_registry_step(tmp_path / "alpha", home)
        yield alpha, beta, int(planted["result"]["node_no"])
    finally:
        alpha.close()
        beta.close()


def _tools(stage: SurfaceStage) -> Dict[str, ToolSpec]:
    return {tool.name: tool for tool in build_catalog(stage.assembly)}


def test_get_nodes_reads_another_project_and_names_it(two: Tuple[SurfaceStage, SurfaceStage, int]) -> None:
    alpha, _, node_no = two

    answer = _tools(alpha)["get_nodes"].call({"node_nos": [node_no], "project_text": "beta"})

    assert answer["ok"], answer
    assert answer["result"][PROJECT_COORDINATE]["name"] == "beta"
    (entry,) = answer["result"]["entries"]
    assert entry["kind_tag"] == "current" and entry["item"]["summary_text"] == "beta의 결정"


def test_a_renamed_direct_project_is_named_so_in_the_next_read(two: Tuple[SurfaceStage, SurfaceStage, int],
                                                               tmp_path: Path) -> None:
    """The end condition of the design for a direct store: the next read's coordinate carries the new
    name, the new name finds the project, and the old one no longer does."""
    alpha, _, node_no = two
    ask = _tools(alpha)["get_nodes"].call
    before = ask({"node_nos": [node_no], "project_text": "beta"})["result"][PROJECT_COORDINATE]

    renamed = store_label_door(tmp_path / "beta", "rename", name="새 이름", environment=dict(os.environ), home=Path.home())

    assert renamed.sync_faults == ()
    for text in (before["store_id"][:8], "새 이름"):
        after = ask({"node_nos": [node_no], "project_text": text})["result"][PROJECT_COORDINATE]
        assert (after["name"], after["store_id"]) == ("새 이름", before["store_id"])
    assert ask({"node_nos": [node_no], "project_text": "beta"})["ok"] is False


def test_without_project_text_the_door_reads_its_own_store(two: Tuple[SurfaceStage, SurfaceStage, int]) -> None:
    alpha, _, node_no = two

    answer = _tools(alpha)["get_nodes"].call({"node_nos": [node_no]})

    assert answer["ok"], answer
    assert PROJECT_COORDINATE not in answer["result"]


def test_reading_another_project_leaves_its_file_unchanged(
    two: Tuple[SurfaceStage, SurfaceStage, int], tmp_path: Path
) -> None:
    alpha, _, node_no = two
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    before = hashlib.sha256(database.read_bytes()).hexdigest()

    tools = _tools(alpha)
    tools["get_subtree"].call({"project_text": "beta"})
    tools["get_unresolved_leaves"].call({"project_text": "beta"})
    tools["get_changelog_of_node"].call({"node_no": node_no, "project_text": "beta"})

    assert hashlib.sha256(database.read_bytes()).hexdigest() == before


def test_the_own_project_and_an_unknown_name_are_refused(two: Tuple[SurfaceStage, SurfaceStage, int]) -> None:
    alpha, _, node_no = two
    tools = _tools(alpha)

    own = tools["get_nodes"].call({"node_nos": [node_no], "project_text": "alpha"})
    unknown = tools["get_nodes"].call({"node_nos": [node_no], "project_text": "nowhere"})

    assert own["rejection"]["faults"][0]["reason_tag"] == "project_is_self"
    assert unknown["rejection"]["faults"][0]["reason_tag"] == "project_unregistered"


def test_searching_another_project_finds_its_node_by_meaning(two: Tuple[SurfaceStage, SurfaceStage, int]) -> None:
    alpha, _, beta_no = two

    answer = _tools(alpha)["retrieve_nodes"].call({"query_text": "beta의 결정", "project_text": "beta"})

    assert answer["ok"], answer
    result = answer["result"]
    assert result[PROJECT_COORDINATE]["name"] == "beta"
    assert beta_no in result["node_nos"]
    assert result["index_reach_no"] == beta_no


def _files(directory: Path) -> Dict[str, str]:
    """Every file under *directory* by name, with its bytes — a WAL ``-shm`` by name only.

    The ``-shm`` file is SQLite's shared-memory index of a WAL database: every reader, the owner's own included,
    records its read mark there, so a read-only reader changes it without writing any record.
    """
    return {str(path.relative_to(directory)): ("shm" if path.name.endswith("-shm")
                                               else hashlib.sha256(path.read_bytes()).hexdigest())
            for path in sorted(directory.rglob("*")) if path.is_file()}


def test_searching_another_project_writes_nothing_under_its_store(
    two: Tuple[SurfaceStage, SurfaceStage, int], tmp_path: Path
) -> None:
    alpha, _, _ = two
    beta_store = tmp_path / "beta" / STORE_DIRECTORY_NAME
    before = _files(beta_store)

    answer = _tools(alpha)["retrieve_nodes"].call({"query_text": "결정", "project_text": "beta"})

    assert answer["ok"], answer
    assert _files(beta_store) == before


def _strict_files(directory: Path) -> Dict[str, str]:
    return {str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(directory.rglob("*")) if path.is_file()}


@pytest.fixture
def closed_beta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tuple[SurfaceStage, Path, int]]:
    """beta's own server is down: its assembly closed after planting one node."""
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    beta = SurfaceStage(_store(tmp_path / "beta"))
    planted = beta.plant("닫힌 beta의 결정", STAGE_CONCEPT)
    store_label_step(tmp_path / "beta")
    project_registry_step(tmp_path / "beta", home)
    beta.close()
    alpha = SurfaceStage(_store(tmp_path / "alpha"))
    try:
        project_registry_step(tmp_path / "alpha", home)
        yield alpha, tmp_path / "beta" / STORE_DIRECTORY_NAME, int(planted["result"]["node_no"])
    finally:
        alpha.close()


def test_reading_a_project_whose_server_is_down_makes_no_file_there(
    closed_beta: Tuple[SurfaceStage, Path, int]
) -> None:
    alpha, beta_store, beta_no = closed_beta
    before = _strict_files(beta_store)

    tools = _tools(alpha)
    read = tools["get_nodes"].call({"node_nos": [beta_no], "project_text": "beta"})
    found = tools["retrieve_nodes"].call({"query_text": "닫힌 beta의 결정", "project_text": "beta"})

    assert read["ok"] and found["ok"], (read, found)
    assert beta_no in found["result"]["node_nos"]
    assert _strict_files(beta_store) == before  # no -wal or -shm, and every byte as it was


def test_a_write_by_the_owner_during_the_read_throws_the_answer_away_and_the_next_call_stands(
    closed_beta: Tuple[SurfaceStage, Path, int], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The guard's situation, made here: the owner writes while the snapshot read is open."""
    from lncontextservice.surface.read_surface import ReadSurface

    alpha, beta_store, beta_no = closed_beta
    original = ReadSurface.get_nodes
    writes: list = []

    def owner_writes_meanwhile(self: ReadSurface, payload: Dict[str, object]) -> Dict[str, object]:
        if not writes:
            owner = sqlite3.connect(str(beta_store / STORE_FILE_NAME))
            owner.execute("CREATE TABLE IF NOT EXISTS owner_wrote (x)")
            owner.commit()
            owner.close()
            writes.append(True)
        return original(self, payload)

    monkeypatch.setattr(ReadSurface, "get_nodes", owner_writes_meanwhile)
    tools = _tools(alpha)

    thrown = tools["get_nodes"].call({"node_nos": [beta_no], "project_text": "beta"})
    again = tools["get_nodes"].call({"node_nos": [beta_no], "project_text": "beta"})

    fault = thrown["rejection"]["faults"][0]
    assert thrown["ok"] is False and fault["code"] == "NOT_RECOVERABLE"
    assert fault["reason_tag"] == "other_project_unreadable" and "call again" in fault["detail"]
    assert any("why=changed_while_read" in record.getMessage() for record in caplog.records)
    assert again["ok"], again


def test_a_node_written_past_the_index_reach_is_found_only_verbatim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    beta_database = _store(tmp_path / "beta")
    beta = SurfaceStage(beta_database)
    indexed = beta.plant("색인된 결정", STAGE_CONCEPT)
    beta.close()
    # 다른 세대의 조립이 쓴 node 는 이 세대의 색인에 들지 않는다 — 색인 뒤에 쓴 node 가 된다.
    later = SurfaceStage(beta_database, embed_generation="another-generation")
    unindexed = later.plant("뒤늦은 낱말", STAGE_CONCEPT)
    later.close()
    store_label_step(tmp_path / "beta")
    project_registry_step(tmp_path / "beta", home)
    alpha = SurfaceStage(_store(tmp_path / "alpha"))
    try:
        project_registry_step(tmp_path / "alpha", home)
        answer = _tools(alpha)["retrieve_nodes"].call({"query_text": "뒤늦은 낱말", "project_text": "beta"})
    finally:
        alpha.close()

    assert answer["ok"], answer
    assert answer["result"]["index_reach_no"] == int(indexed["result"]["node_no"])
    assert int(unindexed["result"]["node_no"]) in answer["result"]["node_nos"]


def test_a_project_without_an_index_of_this_embedder_is_refused_loudly(
    two: Tuple[SurfaceStage, SurfaceStage, int], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture
) -> None:
    _, _, _ = two
    gamma = SurfaceStage(_store(tmp_path / "gamma"), embed_generation="gamma-only-generation")
    try:
        project_registry_step(tmp_path / "gamma", tmp_path / "runtime")
        beta_store = tmp_path / "beta" / STORE_DIRECTORY_NAME
        before = _files(beta_store)
        answer = _tools(gamma)["retrieve_nodes"].call({"query_text": "결정", "project_text": "beta"})
    finally:
        gamma.close()

    assert answer["ok"] is False
    fault = answer["rejection"]["faults"][0]
    assert fault["code"] == "NOT_RECOVERABLE" and fault["reason_tag"] == OTHER_PROJECT_INDEX_ABSENT
    assert "gamma-only-generation" in fault["detail"]
    assert _files(beta_store) == before  # the refusal created no directory there
    assert any(OTHER_PROJECT_INDEX_ABSENT in record.getMessage() for record in caplog.records)


def test_without_project_text_the_seam_hands_the_same_arguments_and_answer_through() -> None:
    from lncontextservice.surface.other_project_reads import OTHER_PROJECT_DOORS, route_other_project

    for door in OTHER_PROJECT_DOORS:
        seen: list = []
        answer: Dict[str, object] = {"ok": True, "result": {"door": door}}

        def call(arguments: object, _seen: list = seen, _answer: Dict[str, object] = answer) -> Dict[str, object]:
            _seen.append(arguments)
            return _answer

        def never() -> object:
            raise AssertionError("project_text 없는 호출이 다른 프로젝트 갈래를 열었다")

        arguments = {"node_nos": [1]}
        routed = route_other_project(door, call, never)  # type: ignore[arg-type]

        assert routed(arguments) is answer
        assert seen == [arguments] and seen[0] is arguments


def test_reading_another_project_does_not_fold_the_own_retrieve(two: Tuple[SurfaceStage, SurfaceStage, int]) -> None:
    alpha, _, beta_no = two
    planted = alpha.plant("alpha의 결정", STAGE_CONCEPT)
    alpha.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다
    assert planted["ok"], planted
    alpha_no = int(planted["result"]["node_no"])
    assert alpha_no == beta_no  # 같은 번호라야 장부가 섞였을 때 접기로 드러난다
    tools = _tools(alpha)
    for door, arguments in (
        ("get_nodes", {"node_nos": [beta_no]}),
        ("get_subtree", {}),
        ("get_unresolved_leaves", {}),
        ("get_waiting_work", {}),
        ("get_links_around_nodes", {"node_nos": [beta_no]}),
        ("get_changelog_of_node", {"node_no": beta_no}),
        ("get_node_revision", {"node_no": beta_no, "revision_ordinal": 1}),
        ("get_changelog_during_period", {}),
        ("get_upstream_report", {"node_no": beta_no}),
    ):
        tools[door].call({**arguments, "project_text": "beta"})

    own = tools["retrieve_nodes"].call({"query_text": "alpha의 결정"})

    assert own["ok"], own
    assert "already_shown_nos" not in own["result"]
    assert {entry["node_no"]: entry["body_state"] for entry in own["result"]["similar_nodes"]}[alpha_no] == "whole"


def test_a_sealed_project_is_refused_and_the_next_read_stands(
    two: Tuple[SurfaceStage, SurfaceStage, int], tmp_path: Path
) -> None:
    """The defence: a store that keeps its text sealed is refused with the reason, stays as it is, and the next read
    of this store works."""
    alpha, _, node_no = two
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    sealer = sqlite3.connect(str(database))
    try:
        sealer.execute(f"CREATE TABLE {REVISION_TEXT_TABLE_NAME} (row_no INTEGER PRIMARY KEY)")
        sealer.commit()
    finally:
        sealer.close()
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    tools = _tools(alpha)

    sealed = tools["get_nodes"].call({"node_nos": [node_no], "project_text": "beta"})

    (fault,) = sealed["rejection"]["faults"]
    assert fault["code"] == "FIX_ARGUMENT" and fault["reason_tag"] == OTHER_PROJECT_SEALED
    assert "keeps its text sealed" in fault["detail"]
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
    again = tools["get_subtree"].call({})
    assert again["ok"], again


def test_a_reflection_of_another_project_comes_with_its_axis_every_time(two: Tuple[SurfaceStage, SurfaceStage, int]) -> None:
    """대상 저장소의 번호는 이 문맥의 장부와 남남이다 — 축을 늘 싣고, 검색은 요지로 찾는다."""
    alpha, beta, concept = two
    structure = beta.number_of("beta의 구조", STRUCTURE, concept)
    reflection = beta.number_of("beta의 반성", REFLECTION, beta.ladder(structure, prefix="beta")[-1], body="beta 반성의 본문")
    # alpha 에도 같은 번호들이 서고 그 본문이 이 문맥에 나갔어도, 그 기억이 beta 의 축을 접지 않는다.
    own = alpha.number_of("alpha의 결정", STAGE_CONCEPT)
    assert own == concept
    assert alpha.number_of("alpha의 구조", STRUCTURE, own) == structure
    tools = _tools(alpha)
    for _ in range(2):
        answer = tools["get_nodes"].call({"node_nos": [reflection], "project_text": "beta"})["result"]
        numbers = [row["node_no"] for row in answer["axis_nodes"]]
        assert numbers[:2] == [concept, structure] and len(numbers) == 3
        assert answer["entries"][0]["item"]["body_text"] == "beta 반성의 본문"
    found = tools["retrieve_nodes"].call({"query_text": "beta 반성의 본문", "project_text": "beta"})["result"]
    [hit] = [one for one in found["similar_nodes"] if one["node_no"] == reflection]
    assert hit["body_state"] == "axis_first" and "body_text" not in hit
