"""git 배치마다의 발견 — 부모·서브모듈·워크트리가 각자 제 본 체크아웃을 문다.

발단은 오귀속이다: 초기화하지 않은 자리가 조상의 저장소(작업공간·홈)를 제 것으로
열었다. 새 규칙은 조상을 걷지 않고 git 에게 본 체크아웃을 묻는다.
여기의 무대는 손으로 지은 표식이 아니라 **실제 git 이 만든**
배치다 — 부모 저장소 · 그 안의 서브모듈 · 각각의 linked worktree — 그리고 그
위에서 발견·훅 자리·설치기가 같은 답을 내며 쓰기가 옳은 저장소만
바꾸는지 본다.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest
from git_layouts import (
    chosen,
    repository,
    stand_store,
    submodule_in,
    worktree_of,
)

from lncontextservice.hooks.hook_site import HookSite, site_from_payload_cwd
from lninstaller.cli import main as installer_main
from lninstallbase.installer_names import USE_MAIN_STORE
from lncontext.store.store_discovery import (
    ABSENT_GIT_UNASKED,
    ABSENT_HERE_AND_MAIN,
    ORIGIN_HERE,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)


def _nested(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """작업공간 → 부모 저장소 → 서브모듈, 그리고 둘의 워크트리 하나씩.

    (부모, 서브모듈의 작업 폴더, 부모의 워크트리, 서브모듈의 워크트리).
    작업공간에는 경쟁하는 저장소가 선다 — 어느 자리도 그것을 열면 안 된다.
    """
    workspace = tmp_path / "workspace"
    stand_store(workspace)
    source = repository(tmp_path / "source")
    parent = repository(workspace / "parent")
    submodule = submodule_in(parent, source)
    parent_side = worktree_of(parent, workspace / "parent-side")
    submodule_side = worktree_of(submodule, workspace / "sub-side", branch="subside")
    return parent, submodule, parent_side, submodule_side


# ------------------------------------------------------------------ 발견


def test_each_layout_takes_its_own_main_checkout(tmp_path: Path) -> None:
    """서브모듈은 부모의 저장소가 아니라 제 체크아웃의 저장소를 문다."""
    parent, submodule, parent_side, submodule_side = _nested(tmp_path)
    stand_store(parent)
    stand_store(submodule)

    (parent / "src").mkdir()
    (submodule / "deep").mkdir()

    assert chosen(parent) == parent.resolve()
    assert chosen(parent / "src") == parent.resolve()
    assert chosen(submodule) == submodule.resolve()
    assert chosen(submodule / "deep") == submodule.resolve()
    assert chosen(parent_side) == parent.resolve()
    assert chosen(submodule_side) == submodule.resolve()


def test_a_submodule_without_a_store_does_not_fall_back_to_the_parent(
    tmp_path: Path,
) -> None:
    """서브모듈의 본 체크아웃은 서브모듈 자신이다 — 부모의 기록을 상속하지 않는다."""
    parent, submodule, _parent_side, submodule_side = _nested(tmp_path)
    stand_store(parent)

    for site in (submodule, submodule_side):
        resolution = discover_store(site)
        assert not resolution.found(), site
        assert resolution.absence_reason == ABSENT_HERE_AND_MAIN
        assert resolution.main_checkout == str(submodule.resolve())


def test_a_store_in_the_workspace_never_wins_anywhere(tmp_path: Path) -> None:
    """오귀속의 재현 — 작업공간의 저장소는 그 아래 어느 자리의 답도 아니다."""
    parent, submodule, parent_side, submodule_side = _nested(tmp_path)

    for site in (parent, submodule, parent_side, submodule_side):
        assert chosen(site) is None, site


def test_the_submodules_own_store_is_taken_where_it_stands(tmp_path: Path) -> None:
    _parent, submodule, _parent_side, submodule_side = _nested(tmp_path)
    own = stand_store(submodule_side)

    resolution = discover_store(submodule_side)

    assert resolution.origin == ORIGIN_HERE
    assert resolution.directory == str(own.resolve())
    assert discover_store(submodule).main_checkout == str(submodule.resolve())


# ------------------------------------------------------------ 접속·훅·설치기


def test_the_hook_site_stands_on_the_main_store_not_the_outer_one(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    stand_store(workspace)
    parent = repository(workspace / "parent")
    store = stand_store(parent)
    side = worktree_of(parent, workspace / "side")

    site = site_from_payload_cwd(str(side), "S", namespace="claude")

    assert isinstance(site, HookSite)
    assert Path(site.database_path()).parent == store.resolve()
    beneath = HookSite.beneath(str(side))
    assert beneath is not None and beneath.database_path() == site.database_path()


def test_the_installer_reports_the_main_store_only_when_discovery_agrees(
    tmp_path: Path,
) -> None:
    """--use-main-store 의 성공은 발견이 실제로 본 저장소를 고를 때만이다."""
    workspace = tmp_path / "workspace"
    stand_store(workspace)  # 경쟁하는 상위 저장소
    parent = repository(workspace / "parent")
    side = worktree_of(parent, workspace / "side")

    def run(cwd: Path, *arguments: str) -> tuple[int, str]:
        sink = io.StringIO()
        code = installer_main(
            ["project", *arguments], sink=sink, cwd=cwd, home=tmp_path / "ihome"
        )
        return code, sink.getvalue()

    assert run(parent)[0] == 0
    code, text = run(side, USE_MAIN_STORE)

    assert code == 0 and str(parent / STORE_DIRECTORY_NAME) in text
    assert chosen(side) == parent.resolve()


def test_the_installer_asks_in_a_submodule_and_answers_its_own_checkout(
    tmp_path: Path,
) -> None:
    """서브모듈도 본 체크아웃이 따로 있는 자리다 — 묻고, 공유는 제 체크아웃과 한다."""
    parent, submodule, _side, _sub_side = _nested(tmp_path)

    def run(cwd: Path, *arguments: str) -> tuple[int, str]:
        sink = io.StringIO()
        code = installer_main(
            ["project", *arguments], sink=sink, cwd=cwd, home=tmp_path / "ihome"
        )
        return code, sink.getvalue()

    assert run(parent)[0] == 0
    assert run(submodule)[0] == 0  # 서브모듈 자신이 제 본 체크아웃이라 묻지 않는다
    deep = submodule / "deep"
    deep.mkdir()

    code, text = run(deep)

    assert code == 2  # 본 체크아웃이 따로 있는 자리 — 말하지 않으면 세우지 않는다
    assert str(submodule) in text
    assert not (deep / STORE_DIRECTORY_NAME).exists()
    assert chosen(deep) == submodule.resolve()


# ------------------------------------------------------------------ 쓰기


def test_writing_from_the_worktree_changes_only_the_main_store(
    tmp_path: Path,
) -> None:
    """합성 저장소 둘 — 워크트리의 등록은 본 저장소만 늘리고 위의 저장소는 그대로다."""
    from surface_stage import CONCEPT, SurfaceStage, changelog_rows

    workspace = tmp_path / "workspace"
    outer_store = stand_store(workspace)
    parent = repository(workspace / "parent")
    main_store = stand_store(parent)
    side = worktree_of(parent, workspace / "side")

    outer = SurfaceStage(str(outer_store / STORE_FILE_NAME))
    main = SurfaceStage(str(main_store / STORE_FILE_NAME))
    try:
        outer.plant("작업공간의 기록", CONCEPT)
        main.plant("본 체크아웃의 기록", CONCEPT)
        outer_before = json.dumps(
            changelog_rows(outer.read.get_changelog_during_period({})["result"]),
            sort_keys=True,
        )

        database, _cache = discover_store(side).opened()
        assert Path(database) == main_store.resolve() / STORE_FILE_NAME
        # The worktree's session reaches the same store, which one assembly owns at a time: the main
        # checkout's assembly ends before the worktree's opens, and opens again to read what it laid.
        main.close()
        through_worktree = SurfaceStage(database)
        try:
            through_worktree.plant("워크트리에서 눕힌 기록", CONCEPT)
        finally:
            through_worktree.close()
        main = SurfaceStage(str(main_store / STORE_FILE_NAME))

        gists = [
            row["summary_text"]
            for row in changelog_rows(main.read.get_changelog_during_period({})["result"])
        ]
        assert "워크트리에서 눕힌 기록" in gists
        outer_after = json.dumps(
            changelog_rows(outer.read.get_changelog_during_period({})["result"]),
            sort_keys=True,
        )
        assert outer_after == outer_before
    finally:
        outer.close()
        main.close()


# --------------------------------------- git 을 못 물은 자리의 응대


@pytest.fixture()
def _no_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """git 이 PATH 에 없는 자리 하나 — 위에는 경쟁하는 저장소가 선다."""
    workspace = tmp_path / "workspace"
    stand_store(workspace)
    site = workspace / "project"
    site.mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "no-tools"))
    return site


def test_the_mcp_absence_refusal_carries_no_install_command_when_git_is_mute(
    _no_git: Path,
) -> None:
    from surface_stage import stage_settings

    from lncontextservice.surface.fault_log import FaultLog
    from lncontextservice.surface.mcp_server import McpServer
    from lncontextservice.surface.store_opening import PendingStore
    from lncontextservice.surface.tool_catalog import default_catalog

    resolution = discover_store(_no_git)
    assert resolution.absence_reason == ABSENT_GIT_UNASKED
    pending = PendingStore(
        stage_settings(), lambda: "http://127.0.0.1:1", resolution.statement(),
        absence_reason=resolution.absence_reason,
    )
    server = McpServer(default_catalog(), fault_log=FaultLog(None), pending=pending)
    before = os.getcwd()
    os.chdir(_no_git)
    try:
        answer = server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "get_unresolved_leaves", "arguments": {}}}
        )
    finally:
        os.chdir(before)
        pending.stop()

    assert answer is not None
    payload = json.loads(answer["result"]["content"][0]["text"])
    (fault,) = payload["rejection"]["faults"]
    assert "remedy_command" not in fault
    assert "git could not be asked" in fault["detail"]


def test_the_hermes_absence_carries_no_founding_invitation_when_git_is_mute(
    _no_git: Path, tmp_path: Path
) -> None:
    from lnhermes.session_store import resolve_session_store

    store = resolve_session_store(str(_no_git))

    assert not store.found()
    assert store.absence_reason == ABSENT_GIT_UNASKED
    assert "lninstaller" not in store.absence


def test_the_hermes_empty_surface_answers_a_tool_call_with_the_reason(
    _no_git: Path, tmp_path: Path
) -> None:
    """부재는 문자열이 아니라 사유를 나르고, 최종 도구 응답이 그것을 싣는다."""
    from lnhermes.session_store import resolve_session_store
    from lnhermes.surface_registry import SurfaceRegistry

    store = resolve_session_store(str(_no_git))
    server = SurfaceRegistry(lambda _store: None).doors_for(store)  # type: ignore[arg-type,return-value]

    answer = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "get_nodes", "arguments": {"node_nos": [1]}}}
    )

    assert answer is not None
    payload = json.loads(answer["result"]["content"][0]["text"])
    (fault,) = payload["rejection"]["faults"]
    assert "remedy_command" not in fault
    assert "git could not be asked" in fault["detail"]


def test_the_installer_refuses_to_create_a_store_when_git_is_mute(
    _no_git: Path, tmp_path: Path
) -> None:
    """부재 응답을 따라 쳐도 갈라진 저장소가 태어나지 않는다."""
    sink = io.StringIO()
    code = installer_main(
        ["project"], sink=sink, cwd=_no_git, home=tmp_path / "ihome"
    )

    assert code == 1
    assert "git could not be asked" in sink.getvalue()
    assert not (_no_git / STORE_DIRECTORY_NAME).exists()
