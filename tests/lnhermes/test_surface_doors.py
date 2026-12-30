"""셋째 배선 — **세션마다 그 프로젝트의 저장소로** 표면의 문이 열린다.

과녁 열하나: **다른 프로젝트에서 시작한 두 세션은 서로의 저장소를 못 본다**(교차
없음) · **같은 저장소는 한 번만 조립된다**(캐시) · **저장소가 없는 세션의 도구
호출은 예외가 아니라 «저장소 없음» 거절이다** · **부재는 캐시하지 않는다**(세션
도중에 선 저장소를 그 세션이 바로 본다 · 여전히 없으면 계속 거절 · 찾은 것은
재해석 없음 · 재해석은 이 세션의 실행위치로만) · **예약→등록→recall 왕복이 도구의
문으로 완주한다** · **임베딩 접속처가 없으면 첫 조립이 오류 문면으로 답하고 턴은
산다** · **deepcopy 뒤에도 라우팅과 캐시가 산다**(캐시는 프로세스 전역 하나) ·
**핸들러 안의 사고는 턴을 안 죽인다**.

★**네트워크는 0이다**: 실 조립·실 sqlite·실 색인 위에 임베더만 결정적 대역
(``tests/surface`` 의 무대를 그대로 쓴다). 유일하게 실 손(:func:`~lnhermes.
surface_registry.open_surface`)이 도는 시험은 접속처 부재 시험 하나인데, 그것은
조립에 닿기 **전에** 죽는 자리라 네트워크가 없다.
"""

from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from host_stage import PLUGIN_KEY, STAGE_EMBED_HOST, agent_stub
from surface_stage import FakeEmbedder, changelog_rows, stage_settings

from lncontext.interface_text import (
    REASON_STORE_ABSENT,
    REFUSAL_NOT_RECOVERABLE,
    REFUSAL_USE_OTHER_TOOL,
    ROOT_NODE_NO,
)
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, STORE_FILE_NAME
from lnhermes.session_store import SessionStore
from lnhermes.surface_doors import SessionNotRouted, SurfaceDoors, session_store_of
from lnhermes import window_context_engine
from lnhermes.surface_registry import REGISTRY, SurfaceRegistry, embed_host
from lnhermes.window_context_engine import WindowContextEngine

GENERATION = "generation"


# ------------------------------------------------------------------ 무대 잔손


def _project(root: Path, name: str) -> Path:
    """저장소 자리 하나 — 발견이 고르는 것은 DB 가 선 ``.ln_context/`` 디렉토리다."""
    directory = root / name
    (directory / STORE_DIRECTORY_NAME).mkdir(parents=True)
    (directory / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()  # 디렉터리만으로는 껍데기다
    return directory


def _session(session_id: str, cwd: Path) -> WindowContextEngine:
    """그 실행위치에서 시작한 세션 하나 — 살아 있는 사본을 돌려준다."""
    agent_stub().cwd = str(cwd)
    engine = WindowContextEngine()
    engine.on_session_start(session_id, model="시험모델")
    return engine


def _fake_surface(built: List[str]) -> Any:
    """조립을 짓는 손 — 결정적 임베더·동기 채움·지은 자리를 센다."""

    def build(store: SessionStore) -> ServiceAssembly:
        database_path, cache_path = store.paths()
        built.append(database_path)
        return ServiceAssembly.open(
            database_path=database_path,
            cache_path=cache_path,
            settings=stage_settings(),
            embedder=FakeEmbedder(),
            background_fill=False,
        )

    return build


@pytest.fixture()
def built() -> List[str]:
    """이 시험에서 실제로 조립된 저장소 열 — 캐시의 «1회»가 여기서 읽힌다."""
    record: List[str] = []
    REGISTRY.install(_fake_surface(record))
    return record


def _answered(
    doors: SurfaceDoors, name: str, arguments: Any, session_id: Optional[str]
) -> Dict[str, Any]:
    """도구 하나를 부르고 그 JSON 한 줄을 푼다 — 반환은 언제나 문자열이다."""
    text = doors.answer(name, arguments, session_id)
    assert isinstance(text, str)
    parsed = json.loads(text)
    assert isinstance(parsed, dict)
    return parsed


def _rejected(answer: Dict[str, Any]) -> Dict[str, Any]:
    """거절 응답의 첫 결함 — 꼴은 표면의 것이다(형식층 거절의 ``faults`` 열)."""
    faults = answer["rejection"]["faults"]
    assert faults, answer
    first = faults[0]
    assert isinstance(first, dict)
    return first



def _planted(
    doors: SurfaceDoors, session_id: str, gist: str, body: str
) -> int:
    """예약→등록 왕복 하나 — **도구의 문으로만** 지난다."""
    declared = _answered(doors, "declare_roles", {"role_names": ["designer"]}, session_id)
    assert declared["ok"], declared
    opened = _answered(
        doors,
        "create_draft",
        {
            "summary_text": gist,
            "body_text": body,
            "stage_name": GENERATION,
            "parent_no": ROOT_NODE_NO,
            "author_text": "시험",
        },
        session_id,
    )
    assert opened["ok"], opened
    registered = _answered(
        doors,
        "modify_and_commit_draft",
        {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": gist,
            "body_text": body,
            "stage_name": GENERATION,
            "parent_no": ROOT_NODE_NO,
            "author_text": "시험",
        },
        session_id,
    )
    assert registered["ok"], registered
    item_no = registered["result"]["node_no"]
    assert isinstance(item_no, int)
    return item_no


# ------------------------------------------------------------------ 라우팅


def test_다른_프로젝트의_두_세션은_서로의_저장소를_못_본다(
    tmp_path: Path, built: List[str]
) -> None:
    """세션 하나가 눕힌 항목이 다른 세션의 저장소에 나타나면 안 된다."""
    alpha = _project(tmp_path, "alpha")
    beta = _project(tmp_path, "beta")
    _session("A", alpha)
    _session("B", beta)
    doors = SurfaceDoors()

    _planted(doors, "A", "알파의 결정", "알파 프로젝트에서 눕힌 본문이다")
    _planted(doors, "B", "베타의 결정", "베타 프로젝트에서 눕힌 본문이다")

    in_beta = _answered(doors, "get_changelog_during_period", {}, "B")
    assert in_beta["ok"], in_beta
    gists = [row["summary_text"] for row in changelog_rows(in_beta["result"])]
    assert "베타의 결정" in gists
    assert "알파의 결정" not in gists

    assert sorted(built) == sorted(REGISTRY.opened())
    assert len(built) == 2
    assert any(str(alpha) in path for path in built)
    assert any(str(beta) in path for path in built)


def test_세션의_저장소는_정확_일치로만_라우팅된다(
    tmp_path: Path, built: List[str]
) -> None:
    """모르는 세션이 «가장 최근 사본»의 저장소를 빌리면 남의 프로젝트에 쓴다."""
    del built
    alpha = _project(tmp_path, "alpha")
    _session("A", alpha)

    # 호스트의 지금 자리가 알파를 가리켜도 모르는 세션은 그 자리를 빌리지 않는다
    # 미제공을 올린다.
    agent_stub().cwd = str(alpha)
    with pytest.raises(SessionNotRouted):
        session_store_of("모르는-세션")

    assert session_store_of("A").database_path is not None


def test_같은_저장소는_한_번만_조립된다(
    tmp_path: Path, built: List[str]
) -> None:
    """같은 프로젝트의 세션 열이 조립을 열 벌 세우면 연결과 색인이 불어난다."""
    project = _project(tmp_path, "one")
    _session("A", project)
    _session("B", project)
    doors = SurfaceDoors()

    _answered(doors, "get_changelog_during_period", {}, "A")
    _answered(doors, "get_changelog_during_period", {}, "B")
    _answered(doors, "get_subtree", {}, "A")

    assert len(built) == 1
    assert len(REGISTRY.opened()) == 1


def test_같은_저장소를_다른_워커_스레드에서도_계속_부를_수_있다(
    tmp_path: Path, built: List[str]
) -> None:
    """게이트웨이는 호출마다 다른 워커에서 캐시된 표면을 다시 부른다.

    조립 스레드에 sqlite 연결이 묶이면 첫 왕복은 살고 다음 워커의 예약·색인
    따라잡기는 ``ProgrammingError`` 로 죽는다. 같은 조립을 재사용하되 호출
    스레드가 바뀌는 실 배포 꼴을 그대로 고정한다.
    """
    project = _project(tmp_path, "worker-handoff")
    _session("A", project)
    doors = SurfaceDoors()

    first = _planted(doors, "A", "첫 워커", "조립을 세운 호출의 본문")

    def call_from_another_worker() -> tuple[int, Dict[str, Any]]:
        second = _planted(
            doors, "A", "다음 워커", "다른 스레드에서 이어진 호출의 본문"
        )
        recent = _answered(doors, "get_changelog_during_period", {}, "A")
        return second, recent

    with ThreadPoolExecutor(max_workers=1) as workers:
        second, recent = workers.submit(call_from_another_worker).result(
            timeout=10
        )

    assert recent["ok"], recent
    assert {row["node_no"] for row in changelog_rows(recent["result"])} >= {
        first,
        second,
    }
    assert built == [str(project / STORE_DIRECTORY_NAME / "store.sqlite3")]


# ------------------------------------------------------------------ 부재


def test_저장소가_없는_세션은_예외가_아니라_거절로_답한다(
    tmp_path: Path, built: List[str]
) -> None:
    """ln_context 를 안 쓰는 프로젝트에서 hermes 가 도는 것은 정상이다."""
    bare = tmp_path / "저장소없음"
    bare.mkdir()
    _session("A", bare)
    doors = SurfaceDoors()

    refused = _answered(doors, "retrieve_nodes", {"query_text": "무엇이든"}, "A")

    assert refused["ok"] is False
    fault = _rejected(refused)
    # 부르는 쪽이 이 요청으로 못 고치는 자리다 — 값이 나르는 것은 «무엇을
    # 실행하면 열리는가» 하나이고, 걸어 본 범위의 서술은 로그의 몫이다.
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_STORE_ABSENT
    assert fault["remedy_command"]
    assert built == []


def test_실행위치를_못_물으면_getcwd_로_강등하지_않는다(
    built: List[str],
) -> None:
    """게이트웨이의 cwd 는 그 세션의 프로젝트가 아니다 — 남의 저장소를 연다."""
    agent_stub().cwd = None
    engine = WindowContextEngine()
    engine.on_session_start("A", model="시험모델")
    doors = SurfaceDoors()

    refused = _answered(doors, "get_changelog_during_period", {}, "A")

    assert refused["ok"] is False
    assert _rejected(refused)["reason_tag"] == REASON_STORE_ABSENT
    assert built == []


def test_세션_도중에_선_저장소를_그_세션이_바로_본다(
    tmp_path: Path, built: List[str]
) -> None:
    """부재 고지의 목적이 «세션 중에 세우기»다 — 세운 것을 못 보면 그 고지가 헛것이다.

    세워짐이라는 사건은 이 세션 **밖에서** 온다(에이전트가 사용자와 합의하고 셸에서
    설치기를 돌린다). 세션 시작에 박아 둔 부재를 그대로 읽으면 방금 세운 저장소를
    두고 다음 세션까지 «없다»로 답한다.
    """
    bare = tmp_path / "나중에세움"
    bare.mkdir()
    engine = _session("A", bare)
    doors = SurfaceDoors()
    assert _answered(doors, "get_changelog_during_period", {}, "A")["ok"] is False

    (bare / STORE_DIRECTORY_NAME).mkdir()  # 합의 뒤 설치기가 도는 자리
    (bare / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()

    # 세션 시작이 박아 둔 값은 여전히 부재다 — 그것을 그대로 읽으면 못 본다.
    assert not engine.store().found()

    answered = _answered(doors, "get_changelog_during_period", {}, "A")

    assert answered["ok"] is True, answered
    assert built == [str(bare / STORE_DIRECTORY_NAME / "store.sqlite3")]
    assert session_store_of("A").database_path == built[0]


def test_여전히_없으면_계속_거절한다(
    tmp_path: Path, built: List[str]
) -> None:
    """재해석은 사실을 바꾸지 않는다 — 없으면 없다고 계속 답한다."""
    bare = tmp_path / "끝까지없음"
    bare.mkdir()
    _session("A", bare)
    doors = SurfaceDoors()

    for _ in range(3):
        refused = _answered(doors, "get_changelog_during_period", {}, "A")
        assert refused["ok"] is False
        assert _rejected(refused)["reason_tag"] == REASON_STORE_ABSENT
    assert built == []


def test_찾은_저장소는_재해석하지_않는다(
    tmp_path: Path, built: List[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """있음은 캐시 그대로다 — 두 방향을 다 열면 정상 상태에 파일시스템 걷기가 붙는다.

    있던 저장소가 사라지는 것은 이 재해석이 다룰 사건이 아니다(그 자리는 조립이
    크게 실패한다).
    """
    project = _project(tmp_path, "이미있음")
    _session("A", project)
    doors = SurfaceDoors()
    resolved: List[str] = []
    inner = window_context_engine.resolve_session_store

    def counted(cwd: str) -> SessionStore:
        resolved.append(cwd)
        return inner(cwd)

    monkeypatch.setattr(
        window_context_engine, "resolve_session_store", counted
    )

    for _ in range(3):
        assert _answered(doors, "get_changelog_during_period", {}, "A")["ok"] is True

    assert resolved == []  # 세션 시작이 정한 값을 그대로 읽는다
    assert len(built) == 1


def test_부재_재해석은_이_세션의_실행위치로만_한다(
    tmp_path: Path, built: List[str]
) -> None:
    """호스트의 «지금 어디냐»는 게이트웨이 전역이라 다른 세션의 답이 올 수 있다.

    강등을 거부하는 것과 같은 규율이다 — 남의 자리로 재해석하면 이 세션의 쓰기가
    남의 저장소에 눕는다.
    """
    del built
    bare = tmp_path / "부재세션"
    bare.mkdir()
    _session("A", bare)
    남의_프로젝트 = _project(tmp_path, "남의것")
    agent_stub().cwd = str(남의_프로젝트)  # 호스트의 «지금»이 옮겨 갔다

    assert session_store_of("A").database_path is None
    assert STORE_DIRECTORY_NAME in session_store_of("A").statement()


# ------------------------------------------------------------------ 왕복


def test_예약_등록_recall_왕복이_도구의_문으로_완주한다(
    tmp_path: Path, built: List[str]
) -> None:
    """이 배선의 존재 이유 — 표면 전수가 hermes 세션에서 실제로 돈다."""
    del built
    project = _project(tmp_path, "왕복")
    _session("A", project)
    doors = SurfaceDoors()

    item_no = _planted(
        doors, "A", "창 압축의 방향", "창을 접는 판정은 전부 계산이다"
    )

    found = _answered(doors, "retrieve_nodes", {"query_text": "창 압축의 방향"}, "A")
    assert found["ok"], found
    assert item_no in found["result"]["node_nos"]

    opened = _answered(doors, "get_nodes", {"node_nos": [item_no]}, "A")
    assert opened["ok"], opened


def test_없는_이름은_표면_전수_밖이라는_거절로_답한다(
    tmp_path: Path, built: List[str]
) -> None:
    """이름 판정도 MCP 무대의 그 코드가 한다(두 벌 금지)."""
    del built
    project = _project(tmp_path, "이름")
    _session("A", project)
    doors = SurfaceDoors()

    refused = _answered(doors, "ln_recall", {"query_text": "옛 이름"}, "A")

    assert refused["ok"] is False
    fault = _rejected(refused)
    # 이름이 계약 밖이라 «어느 문인가»의 답이 없다 — 값이 나르는 것은 고를 수
    # 있는 이름 전량이다.
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL
    assert fault["tool"] is None
    assert "retrieve_nodes" in fault["expected"]


# ------------------------------------------------------------------ 접속처


def test_임베딩_접속처가_없으면_첫_조립이_오류_문면으로_답한다(tmp_path: Path) -> None:
    """조용한 기본 주소를 지어내지 않는다 — 그러나 턴은 산다. 문면은 플러그인 항목의 자리를 말한다."""
    agent_stub().config = {"plugins": {"entries": {PLUGIN_KEY: {}}}}
    project = _project(tmp_path, "접속처없음")
    _session("A", project)
    doors = SurfaceDoors()  # 기본 손(실 조립)이 서는 유일한 자리.

    answered = _answered(doors, "get_changelog_during_period", {}, "A")

    assert answered["ok"] is False
    fault = answered["fault"]["faults"][0]
    assert f"plugins.entries.{PLUGIN_KEY}.embed_host in {agent_stub().config_path}" in fault["detail"], fault
    assert REGISTRY.opened() == ()


def test_접속처는_부를_때마다_플러그인_항목에서_읽힌다() -> None:
    """config.yaml을 고치면 다음 호출이 새 값을 쓴다 — 프로세스를 다시 띄우지 않는다."""
    assert embed_host() == STAGE_EMBED_HOST
    agent_stub().config = {"plugins": {"entries": {PLUGIN_KEY: {"embed_host": "http://machine:11434"}}}}
    assert embed_host() == "http://machine:11434"
    agent_stub().config = {"plugins": {"entries": {}}}
    with pytest.raises(ValueError) as refused:
        embed_host()
    assert f"plugins.entries.{PLUGIN_KEY}.embed_host in {agent_stub().config_path}" in str(refused.value)


# ------------------------------------------------------------------ 사본·사고


def test_deepcopy_한_사본도_같은_캐시로_라우팅된다(
    tmp_path: Path, built: List[str]
) -> None:
    """호스트는 에이전트마다 엔진을 복제한다 — 캐시는 프로세스 전역 하나다."""
    project = _project(tmp_path, "사본")
    parent = _session("A", project)

    twin = copy.deepcopy(parent)
    # 사본은 부모의 자리를 물려받는다(같은 프로젝트) — 제 세션이 열리면 다시 센다.
    assert twin.store() == parent.store()
    twin.on_session_start("A-자식", model="시험모델")
    doors = SurfaceDoors()

    _planted(doors, "A", "부모가 눕힌 것", "부모 세션의 본문이다")
    seen = _answered(doors, "get_changelog_during_period", {}, "A-자식")

    assert seen["ok"], seen
    assert "부모가 눕힌 것" in [row["summary_text"] for row in changelog_rows(seen["result"])]
    assert len(built) == 1


def test_핸들러_안의_사고는_턴을_안_죽인다(tmp_path: Path) -> None:
    """조립이 터져도 호스트의 턴에는 오류 «문면»이 간다(예외가 아니라)."""
    del tmp_path

    def explode(store: SessionStore) -> ServiceAssembly:
        del store
        raise RuntimeError("조립이 터졌다")

    registry = SurfaceRegistry(builder=explode)
    doors = SurfaceDoors(
        registry=registry,
        sessions=lambda session_id: SessionStore(
            database_path="/없는/자리/store.sqlite3",
            cache_path="/없는/자리/embed_cache.sqlite3",
            absence="",
        ),
    )

    answered = _answered(doors, "get_subtree", {}, "A")

    assert answered["ok"] is False
    assert "조립이 터졌다" in answered["fault"]["faults"][0]["detail"]


def test_세션_해석이_터져도_턴은_산다() -> None:
    """라우팅 바깥의 사고까지 호스트의 턴에 튀면 안 된다."""

    def broken(session_id: Optional[str]) -> SessionStore:
        del session_id
        raise RuntimeError("세션 해석이 터졌다")

    doors = SurfaceDoors(registry=SurfaceRegistry(), sessions=broken)

    answered = _answered(doors, "retrieve_nodes", {"query_text": "무엇"}, "A")

    assert answered["ok"] is False
    assert "세션 해석이 터졌다" in answered["fault"]["faults"][0]["detail"]
