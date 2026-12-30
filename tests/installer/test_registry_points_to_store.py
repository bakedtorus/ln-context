"""등록부 줄은 발견 규칙이 고른 저장소를 가리킨다 — 시험 디렉터리와 시험 runtime home 만 쓴다.

* 본체와 그 워크트리(``--use-main-store``)에서 등록해도 줄은 그 저장소 하나다;
* redirect file 자리는 실제 프로젝트 설치를 거쳐 등록 걸음에 닿고, 줄은 대상 저장소를 가리킨다;
* 다른 서버의 소유를 적은 파일이 있는 저장소는 등록하지도 옮기지도 않는다.
"""

from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path

import pytest

from lnportableio.local_paths import runtime_area
from lncontextservice.access.project_registry import (
    MODE_DIRECT,
    REGISTRY_FILE_NAME,
    ProjectRegistry,
)
from lncontext.body.store_identity import StoreIdentity
from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_registry_step import project_registry_step
from lninstallbase.installer_names import MOVE_FROM_OLD_PLACE
from lncontextservice.installer.store_label_step import store_label_step
from lninstallbase.installer_names import USE_MAIN_STORE
from lncontext.store.external_store_marker import EXTERNAL_MARKER_NAMES, MANAGED_MARKER_NAME
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path
from lncontext.store.store_qualification import STORE_FILE_NAME

def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


def _install(tmp_path: Path, cwd: Path, *words: str) -> tuple[int, str]:
    """실제 프로젝트 명령 한 번 — home 은 시험 것이고 등록부는 그 home 의 실행 영역에 선다."""
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, *words], sink=sink, cwd=cwd, home=tmp_path / "home",
                    run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


def _registry(tmp_path: Path) -> ProjectRegistry:
    return ProjectRegistry(runtime_area({}, tmp_path / "home").root)


def _store_id(store_directory: Path) -> str:
    connection = open_database(str(store_directory / STORE_FILE_NAME))
    try:
        return StoreIdentity.read(connection).store_id
    finally:
        connection.close()


def _direct(path: Path) -> Path:
    (path / STORE_DIRECTORY_NAME).mkdir(parents=True)
    store_label_step(path)
    return path


# --------------------------------------------------------------------- 한 저장소 한 줄


def test_the_main_checkout_and_its_worktree_register_one_row(tmp_path: Path) -> None:
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    code, text = _install(tmp_path, main)
    assert code == 0, text
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", str(side), "-b", "side")

    code, text = _install(tmp_path, side, USE_MAIN_STORE)

    assert code == 0, text
    (entry,) = _registry(tmp_path).entries()
    assert entry.mode == MODE_DIRECT
    assert entry.store_directory == str(canonical_path(main / STORE_DIRECTORY_NAME))
    assert entry.store_id == _store_id(main / STORE_DIRECTORY_NAME)
    # 설치기를 돌린 자리는 마지막에 돌린 자리다.
    assert entry.registered_from == str(canonical_path(side))
    assert "registered_from" in text


def test_a_redirect_place_is_registered_at_its_target_through_the_real_install(tmp_path: Path) -> None:
    target = tmp_path / "a"
    target.mkdir()
    assert _install(tmp_path, target)[0] == 0
    (runtime_area({}, tmp_path / "home").root / REGISTRY_FILE_NAME).unlink()
    site = tmp_path / "b"
    site.mkdir()
    (site / STORE_DIRECTORY_NAME).write_text("store: ../a/.ln_context\n", encoding="utf-8")

    code, text = _install(tmp_path, site)

    assert code == 0, text
    assert "registered 'a'" in text, text
    (entry,) = _registry(tmp_path).entries()
    assert entry.store_directory == str(canonical_path(target / STORE_DIRECTORY_NAME))
    assert entry.registered_from == str(canonical_path(site))
    assert (site / STORE_DIRECTORY_NAME).is_file()




# --------------------------------------------------------------------- 판 1 옮겨 쓰기


def test_owner_marker_arriving_during_move_blocks_rename(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lncontext.store.store_ownership import StoreHold, acquire_store
    from lncontextservice.installer import project_registry_step as step

    home = tmp_path / "runtime"
    site = _direct(tmp_path / "original")
    copy = tmp_path / "copy"
    project_registry_step(site, home)
    shutil.copytree(site, copy)
    registry = ProjectRegistry(home)
    before = registry.entries()
    database = site / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    original = database.read_bytes()

    def acquire_after_registration(path: str) -> StoreHold:
        Path(path).with_name(MANAGED_MARKER_NAME).write_text("{}", encoding="utf-8")
        return acquire_store(path)

    monkeypatch.setattr(step, "acquire_store", acquire_after_registration)
    result = project_registry_step(copy, home, MOVE_FROM_OLD_PLACE)
    assert result.failed and not result.acted and MOVE_FROM_OLD_PLACE not in result.action
    assert registry.entries() == before and (database.parent / MANAGED_MARKER_NAME).is_file()
    assert database.read_bytes() == original and not list(site.glob(f"{STORE_DIRECTORY_NAME}.moved-*"))


@pytest.mark.parametrize("marker", EXTERNAL_MARKER_NAMES)
def test_a_store_another_server_owns_is_not_registered_and_not_changed(tmp_path: Path, marker: str) -> None:
    site = _direct(tmp_path / "far")
    directory = site / STORE_DIRECTORY_NAME
    (directory / marker).write_text("{}", encoding="utf-8")
    before = {one.name: one.read_bytes() for one in directory.iterdir()}

    result = project_registry_step(site, tmp_path / "runtime")

    assert result.failed and not result.acted, result
    assert marker in f"{result.detail} {result.cause} {result.action}", result
    assert ProjectRegistry(tmp_path / "runtime").entries() == ()
    assert {one.name: one.read_bytes() for one in directory.iterdir()} == before
