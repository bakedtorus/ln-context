"""저장소 발견 — «어디서 여는가»가 **배선 없이**, 그리고 **두 자리만 보고** 답해진다.

과녁 다섯: 1) 선 자리의 저장소면 그것으로 끝이다 2) 아니면 git 이
답한 본 체크아웃 한 곳만 본다 3) 조상 사슬은 걷지 않는다 — 작업공간·홈의 저장소는
선택지에 없다 4) git 에게 묻지 못한 것은 «git 밖»도 «초기화 안 됨»도 아닌 제 사유다
5) 경로는 정규화되어 심링크로 갈라지지 않는다. 그리고 부재는 죽음이 아니라 «열린 문
0»이고, 그 사유가 문을 두드리는 자리에서 문장으로 나온다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from environment_plugin import skip_unless
from git_layouts import repository, stand_store, worktree_of

from lncontext.interface_text import (
    REASON_STORE_ABSENT,
    REFUSAL_NOT_RECOVERABLE,
)
from lncontextservice.surface.mcp_server import McpServer
from lncontext.store.store_discovery import (
    ABSENT_GIT_UNASKED,
    ABSENT_HERE_AND_MAIN,
    ABSENT_OUTSIDE_GIT,
    CACHE_FILE_NAME,
    ORIGIN_HERE,
    ORIGIN_MAIN_CHECKOUT,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    StoreResolution,
    discover_store,
)

# ------------------------------------------------------------ 선 자리 먼저


def test_the_store_standing_here_is_the_one(tmp_path: Path) -> None:
    """첫째 자리는 프로세스가 선 자리다 — git 에게 물을 것도 없다."""
    here = stand_store(tmp_path)

    resolution = discover_store(tmp_path)

    assert resolution.found()
    assert resolution.origin == ORIGIN_HERE
    assert resolution.directory == str(here.resolve())
    assert resolution.opened() == (
        str(here.resolve() / STORE_FILE_NAME),
        str(here.resolve() / CACHE_FILE_NAME),
    )


# --------------------------------------------------------- 둘째 자리는 본 체크아웃


def test_a_subdirectory_reads_the_main_checkouts_store(tmp_path: Path) -> None:
    """제 저장소가 없는 하위 폴더는 본 체크아웃의 기록을 읽는다."""
    repository_root = repository(tmp_path / "repo")
    store = stand_store(repository_root)
    leaf = repository_root / "src" / "pkg"
    leaf.mkdir(parents=True)

    resolution = discover_store(leaf)

    assert resolution.origin == ORIGIN_MAIN_CHECKOUT
    assert resolution.directory == str(store.resolve())
    assert resolution.main_checkout == str(repository_root.resolve())


def test_a_worktree_reads_the_main_checkouts_store(tmp_path: Path) -> None:
    repository_root = repository(tmp_path / "repo")
    store = stand_store(repository_root)
    side = worktree_of(repository_root, tmp_path / "side")
    deep = side / "deep"
    deep.mkdir()

    resolution = discover_store(deep)

    assert resolution.origin == ORIGIN_MAIN_CHECKOUT
    assert resolution.directory == str(store.resolve())


def test_the_worktrees_own_store_beats_the_main_checkout(tmp_path: Path) -> None:
    """제 저장소가 있으면 그것이 그 자리의 진실이다 — git 에게 묻지 않는다."""
    repository_root = repository(tmp_path / "repo")
    stand_store(repository_root)
    side = worktree_of(repository_root, tmp_path / "side")
    own = stand_store(side)

    resolution = discover_store(side)

    assert resolution.origin == ORIGIN_HERE
    assert resolution.directory == str(own.resolve())
    assert resolution.main_checkout is None


# ------------------------------------------------------------ 조상은 걷지 않는다


def test_a_store_in_the_workspace_above_is_never_taken(tmp_path: Path) -> None:
    """오귀속 — 초기화하지 않은 프로젝트가 위의 저장소를 상속하지 않는다."""
    workspace = tmp_path / "workspace"
    stand_store(workspace)
    repository_root = repository(workspace / "repo")
    leaf = repository_root / "src"
    leaf.mkdir()

    resolution = discover_store(leaf)

    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_HERE_AND_MAIN
    assert resolution.main_checkout == str(repository_root.resolve())


def test_a_store_above_a_plain_directory_is_not_taken_either(tmp_path: Path) -> None:
    """git 밖에서도 마찬가지다 — 걷지 않으므로 상속이 없다."""
    stand_store(tmp_path)
    leaf = tmp_path / "가" / "나"
    leaf.mkdir(parents=True)

    resolution = discover_store(leaf)

    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_OUTSIDE_GIT


def test_nothing_anywhere_is_absence_not_failure(tmp_path: Path) -> None:
    """아무 데도 없으면 «부재» — 그 사실과 선 자리를 함께 쥔다."""
    leaf = tmp_path / "가" / "나"
    leaf.mkdir(parents=True)

    resolution = discover_store(leaf)

    assert not resolution.found()
    assert resolution.database_path is None
    assert resolution.searched_from == str(leaf.resolve())
    assert str(leaf.resolve()) in resolution.statement()
    with pytest.raises(ValueError):
        resolution.opened()  # 부재에는 열 경로가 없다(빈 경로를 안 지어낸다)


# ------------------------------------------------------------ 정규화


def test_a_symlinked_path_opens_the_same_store(tmp_path: Path) -> None:
    """심링크로 들어와도 한 문자열이다 — 갈리면 조립·색인이 두 벌 선다."""
    repository_root = repository(tmp_path / "repo")
    store = stand_store(repository_root)
    link = tmp_path / "link"
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    link.symlink_to(repository_root, target_is_directory=True)

    assert discover_store(link).directory == str(store.resolve())


def test_a_symlinked_store_directory_opens_the_target(tmp_path: Path) -> None:
    """서로 다른 저장소가 한 기록을 함께 쓰는 배치 — 링크는 실물의 자리로 푼다."""
    shared = repository(tmp_path / "shared")
    store = stand_store(shared)
    other = repository(tmp_path / "other")
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    (other / STORE_DIRECTORY_NAME).symlink_to(store, target_is_directory=True)

    resolution = discover_store(other)

    assert resolution.origin == ORIGIN_HERE
    assert resolution.directory == str(store.resolve())
    assert discover_store(shared).opened() == resolution.opened()


# ------------------------------------------------------------ git 을 못 물을 때


def test_git_that_cannot_be_run_is_its_own_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«묻지 못함»은 «git 밖»이 아니다 — 세우라고 권하지 않는다."""
    empty = tmp_path / "빈자리"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "no-tools"))

    resolution = discover_store(empty)

    assert resolution.absence_reason == ABSENT_GIT_UNASKED
    assert resolution.repair_first()
    assert "not the same as 'not initialised'" in resolution.statement()


# --------------------------------------------------- 배선 한 벌 · 저장소 여럿


def test_one_global_wiring_follows_each_project_cwd(tmp_path: Path) -> None:
    """배선에 저장소를 적는 칸이 없어도(있을 수도 없다) 프로젝트가 안 섞인다.

    ★이것이 발견 하나로 서는 이유다: 클라이언트 설정 한 벌이 모든 프로젝트를
    먹이고, 갈리는 것은 프로세스가 선 **자리**뿐이다.
    """
    alpha_store = stand_store(tmp_path / "alpha")
    beta_store = stand_store(tmp_path / "beta")

    alpha_resolution = discover_store(tmp_path / "alpha")
    beta_resolution = discover_store(tmp_path / "beta")

    assert alpha_resolution.directory == str(alpha_store.resolve())
    assert beta_resolution.directory == str(beta_store.resolve())
    assert alpha_resolution.opened() != beta_resolution.opened()


# ------------------------------------------------------- 부재의 빈 표면


def _handled(server: McpServer, message: Dict[str, Any]) -> Dict[str, Any]:
    answered = server.handle(message)
    assert answered is not None
    result = answered["result"]
    assert isinstance(result, dict)
    return result


def test_an_absent_store_serves_an_empty_surface_set(tmp_path: Path) -> None:
    """저장소가 없어도 서버는 산다 — 악수 정상 · 목록 빈 것 · 거절이 사유를 나른다.

    죽는 쪽을 고르면 클라이언트에 남는 것은 «Connection closed» 한 줄뿐이라
    (2026-08-13 실측) 정작 알아야 할 «저장소가 없다»가 사라진다.
    """
    empty = tmp_path / "빈자리"
    empty.mkdir()
    server = McpServer((), absence=discover_store(empty).statement())

    handshake = _handled(
        server, {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    assert handshake["serverInfo"]["name"] == "ln_context"

    listed = _handled(
        server, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    )
    assert listed["tools"] == []

    called = _handled(
        server,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "recall", "arguments": {}},
        },
    )
    assert called["isError"] is True
    payload = json.loads(called["content"][0]["text"])
    fault = payload["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_STORE_ABSENT
    # 본 자리의 서술은 로그의 몫이다 — 응답이 나르는 값은 «무엇을 실행하면
    # 열리는가» 하나다.
    assert fault["remedy_command"]


def test_the_absence_statement_names_both_places(tmp_path: Path) -> None:
    """부재의 문면은 «어디와 어디를 봤나»를 말한다 — 부재도 경계의 진술이다."""
    statement = StoreResolution.absent(
        str(tmp_path), ABSENT_HERE_AND_MAIN, main_checkout=tmp_path / "main"
    ).statement()

    assert str(tmp_path) in statement
    assert str(tmp_path / "main") in statement
