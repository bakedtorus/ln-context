"""저장소 자격 — «디렉터리가 있다»는 «저장소가 있다»가 아니다.

과녁 넷(수용시험 계약): 1) 껍데기(빈 폴더 · ``.gitignore``·
``domain.json`` 뿐)는 «없음»이라 발견이 둘째 자리로 넘어간다 2) DB · 정상 로컬
표식은 저장소이고, 다른 서버의 소유를 적은 파일은 DB 와 공존해도 먼저 판정돼 열기를 거절한다 3) 알 수
없는 잔여물 · 깨진 표식 · 깨진 링크 · 권한 오류는 «판독 불가»로 **멈추고**, 본
체크아웃에 정상 저장소가 있어도 그리로 우회하지 않는다 4) 옛 프로필 흔적만 있는
자리는 «없음»이고, 저장소 신호와 섞이면 멈춘다 — 실 기계의 ``~/.ln_context`` 가
그 자리였다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from environment_plugin import skip_unless
from git_layouts import repository

from lncontext.store.external_store_marker import CONNECTION_FILE_NAME, EXTERNAL_MARKER_NAMES, MANAGED_MARKER_NAME
from lncontext.store.store_discovery import (
    ABSENT_EXTERNAL_STORE,
    ABSENT_MIXED_LEGACY,
    ABSENT_STORE_UNREADABLE,
    ORIGIN_MAIN_CHECKOUT,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)
from lncontext.store.store_qualification import (
    CACHE_FILE_NAME,
    DOMAIN_FILE_NAME,
    GITIGNORE_NAME,
    LEGACY_PROFILE_MEMBERS,
    LOCAL_STORE_MARKER_NAME,
    QUALIFICATION_ABSENT,
    QUALIFICATION_CONFIG_SHELL,
    QUALIFICATION_LEGACY_PROFILE,
    QUALIFICATION_LOCAL,
    QUALIFICATION_MIXED_LEGACY,
    QUALIFICATION_EXTERNAL,
    QUALIFICATION_UNREADABLE,
    marker_document_text,
    qualify_store_directory,
)


def _site(where: Path, *names: str) -> Path:
    """``.ln_context`` 하나에 이름들을 놓는다 — 끝이 ``/`` 면 디렉터리다."""
    directory = where / STORE_DIRECTORY_NAME
    directory.mkdir(parents=True, exist_ok=True)
    for name in names:
        if name.endswith("/"):
            (directory / name.rstrip("/")).mkdir()
        else:
            (directory / name).write_text("", encoding="utf-8")
    return directory


# ------------------------------------------------------------------ 자격


def test_a_missing_directory_is_absent(tmp_path: Path) -> None:
    assert qualify_store_directory(tmp_path / STORE_DIRECTORY_NAME).kind == QUALIFICATION_ABSENT


@pytest.mark.parametrize(
    "names",
    [(), (GITIGNORE_NAME,), (DOMAIN_FILE_NAME,), (GITIGNORE_NAME, DOMAIN_FILE_NAME)],
)
def test_what_git_carries_along_is_a_config_shell(tmp_path: Path, names: tuple) -> None:
    """빈 폴더와 추적 가능한 둘만 있는 폴더는 저장소가 아니다."""
    qualification = qualify_store_directory(_site(tmp_path, *names))
    assert qualification.kind == QUALIFICATION_CONFIG_SHELL
    assert qualification.continuable()
    assert not qualification.is_store()


def test_a_database_makes_a_local_store(tmp_path: Path) -> None:
    qualification = qualify_store_directory(_site(tmp_path, STORE_FILE_NAME))
    assert qualification.kind == QUALIFICATION_LOCAL
    assert qualification.is_store()


def test_a_valid_marker_makes_a_local_store_before_the_database_exists(tmp_path: Path) -> None:
    site = _site(tmp_path, GITIGNORE_NAME)
    (site / LOCAL_STORE_MARKER_NAME).write_text(marker_document_text(), encoding="utf-8")
    qualification = qualify_store_directory(site)
    assert qualification.kind == QUALIFICATION_LOCAL
    assert not (site / STORE_FILE_NAME).exists()


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        json.dumps({"version": 2, "mode": "local"}),
        json.dumps({"version": 1, "mode": "remote"}),
        json.dumps({"version": 1}),
        json.dumps({"version": 1, "mode": "local", "path": "/x"}),
    ],
)
def test_a_malformed_marker_halts_even_beside_a_database(tmp_path: Path, body: str) -> None:
    """형식이 어긋난 표식은 의사를 모르는 것이다 — DB 가 있어도 멈춘다."""
    site = _site(tmp_path, STORE_FILE_NAME)
    (site / LOCAL_STORE_MARKER_NAME).write_text(body, encoding="utf-8")
    qualification = qualify_store_directory(site)
    assert qualification.kind == QUALIFICATION_UNREADABLE
    assert qualification.halting()
    assert LOCAL_STORE_MARKER_NAME in qualification.detail


@pytest.mark.parametrize("marker", EXTERNAL_MARKER_NAMES)
def test_an_external_marker_halts_even_beside_a_database_and_a_local_marker(tmp_path: Path, marker: str) -> None:
    site = _site(tmp_path, marker, STORE_FILE_NAME)
    (site / LOCAL_STORE_MARKER_NAME).write_text(marker_document_text(), encoding="utf-8")
    for one in (site, _site(tmp_path / "b", marker)):
        qualification = qualify_store_directory(one)
        assert qualification.kind == QUALIFICATION_EXTERNAL
        assert qualification.halting() and not qualification.is_store()


@pytest.mark.parametrize(
    "names",
    [(CACHE_FILE_NAME,), ("hooks.log",), ("index/",), (GITIGNORE_NAME, "fault.log")],
)
def test_leftovers_without_a_store_are_unreadable_not_a_shell(tmp_path: Path, names: tuple) -> None:
    """DB 없이 운용 파일만 남은 자리는 잃은 DB 일 수 있다 — 건너뛰지 않는다."""
    qualification = qualify_store_directory(_site(tmp_path, *names))
    assert qualification.kind == QUALIFICATION_UNREADABLE
    assert qualification.halting()


def test_a_file_where_the_directory_should_be_is_unreadable(tmp_path: Path) -> None:
    (tmp_path / STORE_DIRECTORY_NAME).write_text("", encoding="utf-8")
    assert qualify_store_directory(tmp_path / STORE_DIRECTORY_NAME).kind == QUALIFICATION_UNREADABLE


def test_a_dangling_symlink_is_unreadable(tmp_path: Path) -> None:
    link = tmp_path / STORE_DIRECTORY_NAME
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    link.symlink_to(tmp_path / "nowhere")
    assert qualify_store_directory(link).kind == QUALIFICATION_UNREADABLE


@pytest.mark.environment("not_root", reason="POSIX permission bits decide; root ignores them")
def test_a_directory_that_cannot_be_listed_is_unreadable(tmp_path: Path) -> None:
    site = _site(tmp_path, STORE_FILE_NAME)
    site.chmod(0o000)
    try:
        assert qualify_store_directory(site).kind == QUALIFICATION_UNREADABLE
    finally:
        site.chmod(0o700)


def test_profile_traces_alone_are_a_legacy_profile_and_are_passed_over(tmp_path: Path) -> None:
    for member in LEGACY_PROFILE_MEMBERS:
        qualification = qualify_store_directory(_site(tmp_path / member, member + "/"))
        assert qualification.kind == QUALIFICATION_LEGACY_PROFILE, member
        assert qualification.continuable()
    # 훅의 옆 파일이 함께 남아 있어도 저장소 신호가 없으면 여전히 프로필이다.
    qualification = qualify_store_directory(
        _site(tmp_path / "with-hooks", "credentials/", "servers/", "hooks.log")
    )
    assert qualification.kind == QUALIFICATION_LEGACY_PROFILE


@pytest.mark.parametrize("signal", [STORE_FILE_NAME, CONNECTION_FILE_NAME, LOCAL_STORE_MARKER_NAME])
def test_profile_traces_beside_a_store_signal_halt(tmp_path: Path, signal: str) -> None:
    """실 기계의 ~/.ln_context 가 이 꼴이었다 — 어느 쪽 의도인지 추정하지 않는다."""
    site = _site(tmp_path, "credentials/", "servers/", "pycache/", signal)
    if signal == LOCAL_STORE_MARKER_NAME:
        (site / signal).write_text(marker_document_text(), encoding="utf-8")
    qualification = qualify_store_directory(site)
    assert qualification.kind == QUALIFICATION_MIXED_LEGACY
    assert qualification.halting()


# ------------------------------------------------------------------ 발견


def test_a_shell_here_is_none_and_the_main_checkouts_store_is_taken(tmp_path: Path) -> None:
    """껍데기는 «없음»이다 — 발견이 둘째 자리(본 체크아웃)로 넘어간다."""
    main = repository(tmp_path / "repo")
    top = _site(main, STORE_FILE_NAME)
    leaf = main / "shell"
    leaf.mkdir()
    _site(leaf, GITIGNORE_NAME, DOMAIN_FILE_NAME)

    resolution = discover_store(leaf)

    assert resolution.found()
    assert resolution.origin == ORIGIN_MAIN_CHECKOUT
    assert resolution.directory == str(top.resolve())
    assert resolution.qualification == QUALIFICATION_LOCAL


def test_a_legacy_profile_here_is_none_too(tmp_path: Path) -> None:
    """옛 프로필 흔적만 있는 자리도 «없음»이라 둘째 자리가 답한다."""
    main = repository(tmp_path / "repo")
    top = _site(main, STORE_FILE_NAME)
    leaf = main / "profile-like"
    leaf.mkdir()
    _site(leaf, "credentials/", "servers/")

    assert discover_store(leaf).directory == str(top.resolve())


def test_a_shell_alone_is_absence_not_a_store(tmp_path: Path) -> None:
    _site(tmp_path, GITIGNORE_NAME)
    resolution = discover_store(tmp_path)
    assert not resolution.found()
    assert resolution.database_path is None


def test_an_unreadable_site_halts_even_with_a_good_store_in_the_main_checkout(tmp_path: Path) -> None:
    """오류 후보를 지나쳐 본 저장소로 우회하지 않는다 — 그 자리가 먼저다."""
    main = repository(tmp_path / "repo")
    _site(main, STORE_FILE_NAME)
    leaf = main / "mid"
    leaf.mkdir()
    bad = _site(leaf, CACHE_FILE_NAME)

    resolution = discover_store(leaf)

    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_STORE_UNREADABLE
    assert resolution.halted_at == str(bad.resolve())
    assert resolution.repair_first()
    assert str(bad.resolve()) in resolution.statement()
    assert CACHE_FILE_NAME in resolution.statement()


def test_an_unreadable_main_checkout_store_halts_too(tmp_path: Path) -> None:
    """둘째 자리에서 멈춰도 같다 — 무엇인지 알 수 없는 자리는 열지 않는다."""
    main = repository(tmp_path / "repo")
    bad = _site(main, CACHE_FILE_NAME)
    leaf = main / "src"
    leaf.mkdir()

    resolution = discover_store(leaf)

    assert resolution.absence_reason == ABSENT_STORE_UNREADABLE
    assert resolution.halted_at == str(bad.resolve())


def test_a_mixed_legacy_profile_halts(tmp_path: Path) -> None:
    """프로필 흔적과 DB 가 한 자리에 있으면 그 DB 를 열지 않고 멈춘다."""
    home = tmp_path / "home"
    home.mkdir()
    mixed = _site(home, "credentials/", "servers/", STORE_FILE_NAME)

    resolution = discover_store(home)

    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_MIXED_LEGACY
    assert resolution.halted_at == str(mixed.resolve())
    assert resolution.repair_first()
    assert "profile home" in resolution.statement()


@pytest.mark.parametrize("marker", [CONNECTION_FILE_NAME, MANAGED_MARKER_NAME])
def test_an_external_marker_stops_discovery_with_the_cause_and_the_remedy(tmp_path: Path, marker: str) -> None:
    """The main checkout's good store is not opened instead, and nothing in the refused directory changes."""
    main = repository(tmp_path / "repo")
    _site(main, STORE_FILE_NAME)
    leaf = main / "leaf"
    leaf.mkdir()
    site = _site(leaf, marker, STORE_FILE_NAME)

    resolution = discover_store(leaf)

    assert not resolution.found() and resolution.database_path is None
    assert resolution.absence_reason == ABSENT_EXTERNAL_STORE
    assert resolution.halted_at == str(site.resolve())
    statement = resolution.statement()
    assert marker in statement and "opens local stores only" in statement and "To use a local store here" in statement
    assert {one.name: one.read_bytes() for one in site.iterdir()} == {marker: b"", STORE_FILE_NAME: b""}


def test_a_marker_only_store_is_found_and_its_database_path_does_not_exist_yet(tmp_path: Path) -> None:
    main = repository(tmp_path / "repo")
    site = _site(main)
    (site / LOCAL_STORE_MARKER_NAME).write_text(marker_document_text(), encoding="utf-8")
    leaf = main / "a" / "b"
    leaf.mkdir(parents=True)
    resolution = discover_store(leaf)
    assert resolution.found()
    assert resolution.qualification == QUALIFICATION_LOCAL
    assert not Path(resolution.database_path or "").exists()


# ---------------------------------------------------------- 소비처의 전달


def _mixed_home(tmp_path: Path) -> Path:
    """실 기계의 옛 홈과 같은 자리 — 프로필 흔적과 DB 가 한 ``.ln_context`` 에 함께 선다."""
    home = tmp_path / "home"
    home.mkdir()
    _site(home, "credentials/", "servers/", "pycache/", STORE_FILE_NAME)
    return home


def test_the_mcp_absence_refusal_carries_the_reason_and_detail_and_no_founding_command(tmp_path: Path) -> None:
    """멈춘 자리의 거절은 세우는 명령도 수리 명령도 없이 사유와 자리를 나른다."""
    import os

    from lncontextservice.surface.fault_log import FaultLog
    from lncontextservice.surface.mcp_server import McpServer
    from lncontextservice.surface.store_opening import PendingStore
    from lncontextservice.surface.tool_catalog import default_catalog
    from surface_stage import stage_settings

    project = _mixed_home(tmp_path)
    resolution = discover_store(project)
    pending = PendingStore(
        stage_settings(), lambda: "http://127.0.0.1:1", resolution.statement(),
        absence_reason=resolution.absence_reason,
    )
    server = McpServer(default_catalog(), fault_log=FaultLog(None), pending=pending)
    before = os.getcwd()
    os.chdir(project)
    try:
        answer = server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "get_unresolved_leaves", "arguments": {}}}
        )
    finally:
        os.chdir(before)
        pending.stop()
    payload = json.loads(answer["result"]["content"][0]["text"])
    (fault,) = payload["rejection"]["faults"]
    assert fault["absence_tag"] == ABSENT_MIXED_LEGACY
    assert "remedy_command" not in fault
    assert "profile home" in fault["detail"]
    assert str((tmp_path / "home" / STORE_DIRECTORY_NAME).resolve()) in fault["detail"]
    # 그 DB 는 열리지 않았다 — 아무것도 그 자리에 쓰이지 않는다.
    assert not (tmp_path / "home" / STORE_DIRECTORY_NAME / CACHE_FILE_NAME).exists()


def test_the_hook_site_is_none_at_a_halted_walk(tmp_path: Path) -> None:
    from lncontextservice.hooks.hook_site import site_from_payload_cwd

    project = _mixed_home(tmp_path)
    assert site_from_payload_cwd(str(project)) is None


def test_the_hermes_absence_carries_no_founding_invitation_and_the_empty_surface_says_why(tmp_path: Path) -> None:
    from lnhermes.session_store import resolve_session_store
    from lnhermes.surface_registry import SurfaceRegistry

    project = _mixed_home(tmp_path)
    store = resolve_session_store(str(project))
    assert not store.found()
    assert store.absence_reason == ABSENT_MIXED_LEGACY
    assert "lninstaller" not in store.absence  # 세우는 한 줄이 없다
    server = SurfaceRegistry(lambda _store: None).doors_for(store)  # type: ignore[arg-type]

    answer = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": "get_nodes", "arguments": {"node_nos": [1]}}}
    )

    payload = json.loads(answer["result"]["content"][0]["text"])
    (fault,) = payload["rejection"]["faults"]
    assert fault["absence_tag"] == ABSENT_MIXED_LEGACY
    assert "remedy_command" not in fault
    assert "profile home" in fault["detail"]
