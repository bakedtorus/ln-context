"""redirect file — ``.ln_context`` 자리의 file 이 가리키는 저장소로 발견을 잇는다.

과녁:
1) 한 줄 ``store: <path>`` 를 읽는다 — 상대 경로는 file 이 놓인 디렉터리 기준, 절대 경로는 그대로, CRLF 도 받는다.
2) 멈춤 여섯 — file 을 못 읽음 · 형식이 틀림 · 대상 이름이 ``.ln_context`` 아님 · 대상이 없음 · 대상이 또 file ·
   대상이 저장소 아님 — 은 모두 판독 불가이고 ``redirected_from`` 을 싣는다. 혼재 대상은 그 판정 그대로다.
3) local·remote 대상이면 그 판정이 답이고, 발견의 database·cache·domain 경로가 대상 안이다.
4) 발견은 redirect 를 지난 멈춤을 ``redirect_unresolved`` 로 답하고, 본 체크아웃의 저장소를 대신 열지 않는다.
5) 본 체크아웃의 ``.ln_context`` 가 redirect 인 worktree 는 그 대상을 연다.
"""

from __future__ import annotations

from pathlib import Path

from git_layouts import repository, worktree_of

from lncontext.store.external_store_marker import CONNECTION_FILE_NAME
from lncontext.store.store_discovery import (
    ABSENT_REDIRECT_UNRESOLVED,
    ORIGIN_HERE,
    ORIGIN_MAIN_CHECKOUT,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)
from lncontext.store.store_qualification import (
    CACHE_FILE_NAME,
    DOMAIN_FILE_NAME,
    QUALIFICATION_LOCAL,
    QUALIFICATION_MIXED_LEGACY,
    QUALIFICATION_EXTERNAL,
    QUALIFICATION_UNREADABLE,
    qualify_store_directory,
)
from lncontext.store.store_redirect import (
    read_redirect,
    redirect_document_text,
    redirect_path_text,
)


def _store(project: Path, *names: str) -> Path:
    """*project* 에 ``.ln_context`` 저장소 디렉터리를 세우고 이름들을 놓는다 — 끝이 ``/`` 면 디렉터리다."""
    site = project / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    for name in names or (STORE_FILE_NAME,):
        if name.endswith("/"):
            (site / name.rstrip("/")).mkdir()
        else:
            (site / name).write_text("", encoding="utf-8")
    return site


def _redirect(project: Path, line: str) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    file = project / STORE_DIRECTORY_NAME
    file.write_bytes(line.encode("utf-8"))
    return file


# ------------------------------------------------------------------ 1) 읽기


def test_a_relative_path_resolves_from_the_directory_the_file_stands_in(tmp_path: Path) -> None:
    file = _redirect(tmp_path / "b", "store: ../a/.ln_context\n")
    reading = read_redirect(file)
    assert reading.resolved() and reading.target == tmp_path / "b" / ".." / "a" / STORE_DIRECTORY_NAME


def test_an_absolute_path_is_taken_as_written(tmp_path: Path) -> None:
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    file = _redirect(tmp_path / "b", f"store: {target}\n")
    assert read_redirect(file).target == target


def test_crlf_and_a_missing_last_newline_are_both_taken(tmp_path: Path) -> None:
    assert read_redirect(_redirect(tmp_path / "c", "store: ../a/.ln_context\r\n")).resolved()
    assert read_redirect(_redirect(tmp_path / "d", "store: ../a/.ln_context")).resolved()


def test_the_writer_writes_what_the_reader_reads(tmp_path: Path) -> None:
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    text = redirect_path_text(tmp_path / "b", target)
    assert text == "../a/.ln_context"
    file = _redirect(tmp_path / "b", redirect_document_text(text))
    assert read_redirect(file).target == tmp_path / "b" / ".." / "a" / STORE_DIRECTORY_NAME


# ------------------------------------------------------------------ 2) 멈춤 여섯


def _halt(file: Path) -> str:
    """판독 불가로 멈추고 redirect file 의 자리를 싣는다 — 그 사유를 답한다."""
    reached = qualify_store_directory(file)
    assert reached.kind == QUALIFICATION_UNREADABLE, reached
    assert reached.redirected_from == file, reached
    return reached.detail


def test_an_undecodable_file_halts(tmp_path: Path) -> None:
    file = tmp_path / "b" / STORE_DIRECTORY_NAME
    file.parent.mkdir()
    file.write_bytes(b"store: \xff\xfe\n")
    assert "could not be read" in _halt(file)


def test_a_wrong_form_halts(tmp_path: Path) -> None:
    assert "not a redirect file" in _halt(_redirect(tmp_path / "p", "gitdir: ../a/.ln_context\n"))
    assert "more than one line" in _halt(_redirect(tmp_path / "q", "store: ../a/.ln_context\nstore: x\n"))
    assert "names no path" in _halt(_redirect(tmp_path / "r", "store:   \n"))


def test_a_target_not_named_ln_context_halts(tmp_path: Path) -> None:
    _store(tmp_path / "a")
    assert "is not a .ln_context directory" in _halt(_redirect(tmp_path / "b", "store: ../a\n"))


def test_a_missing_target_halts(tmp_path: Path) -> None:
    assert "does not exist" in _halt(_redirect(tmp_path / "b", "store: ../gone/.ln_context\n"))


def test_a_redirect_to_another_redirect_is_followed_only_once(tmp_path: Path) -> None:
    _store(tmp_path / "a")
    _redirect(tmp_path / "m", "store: ../a/.ln_context\n")
    assert "followed once" in _halt(_redirect(tmp_path / "b", "store: ../m/.ln_context\n"))


def test_a_target_that_is_not_a_store_halts(tmp_path: Path) -> None:
    (tmp_path / "a" / STORE_DIRECTORY_NAME).mkdir(parents=True)  # 빈 껍데기
    assert "not a store" in _halt(_redirect(tmp_path / "b", "store: ../a/.ln_context\n"))


def test_a_mixed_target_keeps_its_own_judgement(tmp_path: Path) -> None:
    _store(tmp_path / "a", STORE_FILE_NAME, "credentials/")
    file = _redirect(tmp_path / "b", "store: ../a/.ln_context\n")
    reached = qualify_store_directory(file)
    assert reached.kind == QUALIFICATION_MIXED_LEGACY and reached.redirected_from == file


# ------------------------------------------------------------------ 3) 저장소 대상


def test_a_local_target_opens_its_files(tmp_path: Path) -> None:
    target = _store(tmp_path / "a", STORE_FILE_NAME, DOMAIN_FILE_NAME)
    file = _redirect(tmp_path / "b", "store: ../a/.ln_context\n")
    assert qualify_store_directory(file).kind == QUALIFICATION_LOCAL

    resolution = discover_store(tmp_path / "b")
    real = target.resolve()
    assert resolution.found() and resolution.origin == ORIGIN_HERE
    assert resolution.directory == str(real)
    assert resolution.database_path == str(real / STORE_FILE_NAME)
    assert resolution.cache_path == str(real / CACHE_FILE_NAME)
    assert resolution.redirected_from == str(file.parent.resolve() / STORE_DIRECTORY_NAME)
    assert "through the redirect file" in resolution.statement()


def test_a_target_another_server_owns_is_external(tmp_path: Path) -> None:
    _store(tmp_path / "a", CONNECTION_FILE_NAME)
    file = _redirect(tmp_path / "b", f"store: {tmp_path / 'a' / STORE_DIRECTORY_NAME}\n")
    assert qualify_store_directory(file).kind == QUALIFICATION_EXTERNAL


# ------------------------------------------------------------------ 4) 발견의 부재


def test_discovery_answers_redirect_unresolved_and_prescribes_no_founding(tmp_path: Path) -> None:
    _redirect(tmp_path / "b", "store: ../gone/.ln_context\n")
    resolution = discover_store(tmp_path / "b")
    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_REDIRECT_UNRESOLVED and resolution.repair_first()
    assert "redirect file" in resolution.statement() and "does not exist" in resolution.statement()


def test_a_broken_redirect_in_a_worktree_does_not_open_the_main_store(tmp_path: Path) -> None:
    main = repository(tmp_path / "repo")
    _store(main)
    side = worktree_of(main, tmp_path / "side")
    _redirect(side, "store: ../gone/.ln_context\n")

    resolution = discover_store(side)
    assert not resolution.found() and resolution.absence_reason == ABSENT_REDIRECT_UNRESOLVED


# ------------------------------------------------------------------ 5) 본 체크아웃의 redirect


def test_a_worktree_follows_the_main_checkouts_redirect(tmp_path: Path) -> None:
    shared = _store(tmp_path / "shared")
    main = repository(tmp_path / "repo")
    _redirect(main, "store: ../shared/.ln_context\n")
    side = worktree_of(main, tmp_path / "side")

    resolution = discover_store(side)
    assert resolution.found() and resolution.origin == ORIGIN_MAIN_CHECKOUT
    assert resolution.directory == str(shared.resolve())
