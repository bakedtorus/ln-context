"""저장소 초기화 — 껍데기 · 로컬 표식 · 브랜치 경고 · 추적 조건(수용시험 계약).

과녁: 1) git 이 실어 나른 ``.ln_context/`` 껍데기(``.gitignore``·``domain.json``
커밋)가 있는 실제 linked worktree 는 본 저장소를 고르고 워크트리에는 DB 도 표식도
생기지 않는다 2) 설치기는 껍데기를 «이미 있다»로 읽지 않는다 — 인자 없음 거절 ·
공유 선택 · 독립 선택 · 정상 재실행 · 진짜 독립 대상과 공유 인자의 충돌 · 표식이
추적되는 조건의 실패 3) 신규 생성 직전에만 브랜치 경고가 서고 재설치·공유 선택에는
없다 4) 판독 불가·프로필 흔적의 자리에는 어느 인자로도 세우지 않는다.
"""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

from lncontextservice.installer.branch_diagnosis import (
    DEFAULT_FROM_ORIGIN_HEAD,
    HEAD_DETACHED,
    diagnose_branch,
)
from lninstaller.cli import PROJECT_VERB, main
from lncontextservice.installer.project_wiring import (
    GITIGNORE_BODY,
    GITIGNORE_NAME,
)
from lninstallbase.installer_names import MAKE_OWN_STORE, USE_MAIN_STORE
from lncontext.store.store_discovery import (
    ORIGIN_MAIN_CHECKOUT,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)
from lncontext.store.store_qualification import (
    CACHE_FILE_NAME,
    DOMAIN_FILE_NAME,
    LOCAL_STORE_MARKER_NAME,
    marker_document_text,
)


def _git(root: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments],
        cwd=str(root), check=True, capture_output=True, text=True, encoding="utf-8")
    return done.stdout


def _main_checkout(tmp_path: Path, branch: str = "main") -> Path:
    root = tmp_path / "main"
    root.mkdir(parents=True)
    _git(root, "init", "-q", "-b", branch)
    _git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root


def _worktree_of(main: Path, tmp_path: Path, name: str = "side") -> Path:
    site = tmp_path / name
    _git(main, "worktree", "add", "-q", str(site), "-b", name)
    return site


def _run(site: Path, tmp_path: Path, *arguments: str) -> tuple[int, str]:
    sink = io.StringIO()
    code = main([PROJECT_VERB, *arguments], sink=sink, cwd=site, home=tmp_path / "home")
    return code, sink.getvalue()


_SHELL_DOMAIN = {
    "chain_order": ["프로젝트", "세대", "컨셉", "구조설계", "동작설계", "구현", "통합", "반성"],
    "transitions": {"프로젝트": ["세대"], "세대": ["컨셉"], "컨셉": ["구조설계"], "구조설계": ["동작설계"],
                    "동작설계": ["구현"], "구현": ["통합"], "통합": ["반성"], "반성": []},
    "disposition_tags": ["반성"],
}


def _commit_shell(main: Path, *, domain: bool) -> None:
    """옛 설치기의 정본대로 ``.ln_context/.gitignore``(와 domain.json)를 커밋한다."""
    site = main / STORE_DIRECTORY_NAME
    site.mkdir(exist_ok=True)
    (site / GITIGNORE_NAME).write_text(
        GITIGNORE_BODY, encoding="utf-8"
    )
    tracked = [f"{STORE_DIRECTORY_NAME}/{GITIGNORE_NAME}"]
    if domain:
        # 실제 기동이 읽는 꼴의 도메인 — 설치기 걸음도 그 저장소를 이 정의로 연다(store_schema).
        (site / DOMAIN_FILE_NAME).write_text(json.dumps(_SHELL_DOMAIN, ensure_ascii=False), encoding="utf-8")
        tracked.append(f"{STORE_DIRECTORY_NAME}/{DOMAIN_FILE_NAME}")
    _git(main, "add", "-f", *tracked)
    _git(main, "commit", "-q", "-m", "shell")


# ------------------------------------------------ 껍데기가 실려 간 워크트리


def test_a_worktree_that_git_gave_a_shell_takes_the_main_store(tmp_path: Path) -> None:
    """시험 — 추적된 껍데기가 있는 실제 워크트리가 본 저장소를 고른다."""
    main = _main_checkout(tmp_path)
    _commit_shell(main, domain=True)
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()  # 본 저장소의 DB
    side = _worktree_of(main, tmp_path)
    assert (side / STORE_DIRECTORY_NAME / GITIGNORE_NAME).is_file()  # git 이 실어 왔다
    assert (side / STORE_DIRECTORY_NAME / DOMAIN_FILE_NAME).is_file()

    (side / "deep").mkdir()
    resolution = discover_store(side / "deep")

    assert resolution.found()
    assert resolution.origin == ORIGIN_MAIN_CHECKOUT
    assert Path(resolution.directory or "").resolve() == (main / STORE_DIRECTORY_NAME).resolve()
    assert not (side / STORE_DIRECTORY_NAME / STORE_FILE_NAME).exists()
    assert not (side / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).exists()


def test_a_shell_with_only_the_ignore_file_is_passed_over_too(tmp_path: Path) -> None:
    main = _main_checkout(tmp_path)
    _commit_shell(main, domain=False)
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    side = _worktree_of(main, tmp_path)

    resolution = discover_store(side)

    assert resolution.found() and resolution.origin == ORIGIN_MAIN_CHECKOUT


# ------------------------------------------------------------ 설치기의 판단


def test_the_installer_does_not_take_a_shell_for_a_store_of_its_own(tmp_path: Path) -> None:
    """껍데기가 있는 워크트리에서 인자 없음은 거절이다 — 옛 판은 종료 0으로 지나갔다."""
    main = _main_checkout(tmp_path)
    _commit_shell(main, domain=True)
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    side = _worktree_of(main, tmp_path)

    code, text = _run(side, tmp_path)

    assert code == 2
    assert USE_MAIN_STORE in text and MAKE_OWN_STORE in text
    assert "holds only what git carried along" in text
    assert not (side / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).exists()


def test_sharing_from_a_shell_keeps_the_shell_and_resolves_to_the_main_store(tmp_path: Path) -> None:
    main = _main_checkout(tmp_path)
    _commit_shell(main, domain=True)
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    side = _worktree_of(main, tmp_path)
    before = (side / STORE_DIRECTORY_NAME / GITIGNORE_NAME).read_text(encoding="utf-8")

    code, text = _run(side, tmp_path, USE_MAIN_STORE)

    assert code == 0, text
    assert "share one record" in text
    assert (side / STORE_DIRECTORY_NAME / GITIGNORE_NAME).read_text(encoding="utf-8") == before
    assert not (side / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).exists()
    assert "WARNING" not in text  # 공유 선택에는 새로 세우는 것이 없다


def test_an_own_store_in_a_shell_writes_the_marker_and_warns_about_the_branch(tmp_path: Path) -> None:
    main = _main_checkout(tmp_path)
    _commit_shell(main, domain=True)
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    side = _worktree_of(main, tmp_path)

    code, text = _run(side, tmp_path, MAKE_OWN_STORE)

    assert code == 0, text
    marker = side / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME
    assert marker.read_text(encoding="utf-8") == marker_document_text()
    assert "WARNING" in text and "'side'" in text and str(marker.parent.resolve()) in text
    # 경고는 첫 쓰기 전에 진행 줄로 나가고, 구획에서는 결과 구획이 아니라 오류 구획에 선다.
    from lninstallbase.output_sections import ERRORS_TITLE, split_run_output
    head, sections = split_run_output(text)
    assert head.index("WARNING:") < head.index("[created]")
    assert sections.index("[created]") < sections.index(ERRORS_TITLE) < sections.index("WARNING:")
    # 껍데기의 옛 무시 규칙은 사람의 것이라 그대로다 — 그런데 그것은 표식을
    # 추적하지 않으므로(``*``) 완료다.
    assert "ignored by git" in text
    assert discover_store(side).directory == str((side / STORE_DIRECTORY_NAME).resolve())


def test_a_second_run_on_a_real_own_store_is_quiet_and_needs_no_word(tmp_path: Path) -> None:
    main = _main_checkout(tmp_path)
    side = _worktree_of(main, tmp_path)
    assert _run(side, tmp_path, MAKE_OWN_STORE)[0] == 0

    code, text = _run(side, tmp_path)

    assert code == 0, text
    assert "WARNING" not in text
    assert "[created]" not in text


def test_use_main_store_on_a_real_own_store_is_a_conflict_that_deletes_nothing(tmp_path: Path) -> None:
    main = _main_checkout(tmp_path)
    (main / STORE_DIRECTORY_NAME).mkdir()
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    side = _worktree_of(main, tmp_path)
    assert _run(side, tmp_path, MAKE_OWN_STORE)[0] == 0
    marker = side / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME

    code, text = _run(side, tmp_path, USE_MAIN_STORE)

    assert code == 1
    assert "already has a store of its own" in text
    assert marker.is_file()


def test_the_installer_refuses_an_unreadable_site_with_every_argument(tmp_path: Path) -> None:
    main = _main_checkout(tmp_path)
    (main / STORE_DIRECTORY_NAME).mkdir()
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    side = _worktree_of(main, tmp_path)
    (side / STORE_DIRECTORY_NAME).mkdir()
    (side / STORE_DIRECTORY_NAME / CACHE_FILE_NAME).touch()  # DB 없는 잔여물

    for arguments in ((), (USE_MAIN_STORE,), (MAKE_OWN_STORE,)):
        code, text = _run(side, tmp_path, *arguments)
        assert code == 1, arguments
        assert "neither a store nor only what git" in text
        assert not (side / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).exists()
        assert (side / STORE_DIRECTORY_NAME / CACHE_FILE_NAME).exists()


def test_the_installer_refuses_to_found_a_project_store_in_a_profile_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / STORE_DIRECTORY_NAME / "credentials").mkdir(parents=True)
    (home / STORE_DIRECTORY_NAME / "servers").mkdir()

    code, text = _run(home, tmp_path)

    assert code == 1
    assert "profile home" in text
    assert not (home / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).exists()


def test_a_plain_project_gets_the_marker_and_the_untracked_check_passes(tmp_path: Path) -> None:
    root = _main_checkout(tmp_path)

    code, text = _run(root, tmp_path)

    assert code == 0, text
    assert (root / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).is_file()
    assert (root / STORE_DIRECTORY_NAME / GITIGNORE_NAME).read_text(encoding="utf-8") == GITIGNORE_BODY
    assert "ignored by git" in text
    assert _git(root, "status", "--porcelain", "--", STORE_DIRECTORY_NAME).strip() == ""


def test_a_marker_that_git_would_track_is_reported_as_failed_and_kept(tmp_path: Path) -> None:
    """사람의 규칙이 표식을 통과시키면 완료가 아니다 — 파일은 보존한다."""
    root = _main_checkout(tmp_path)
    (root / STORE_DIRECTORY_NAME).mkdir()
    (root / STORE_DIRECTORY_NAME / GITIGNORE_NAME).write_text(
        "*\n!domain.json\n!local-store.json\n", encoding="utf-8"
    )

    code, text = _run(root, tmp_path)

    assert code == 1
    assert "[failed]" in text and "git would track the marker" in text
    assert (root / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).is_file()
    assert "not complete" in text


def test_a_marker_git_already_tracks_is_reported_as_failed_and_kept(tmp_path: Path) -> None:
    root = _main_checkout(tmp_path)
    (root / STORE_DIRECTORY_NAME).mkdir()
    marker = root / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME
    marker.write_text(marker_document_text(), encoding="utf-8")
    _git(root, "add", "-f", f"{STORE_DIRECTORY_NAME}/{LOCAL_STORE_MARKER_NAME}")
    _git(root, "commit", "-q", "-m", "tracked marker")

    code, text = _run(root, tmp_path)

    assert code == 1
    assert "git already tracks the marker" in text
    assert marker.is_file()


def test_a_marker_with_other_content_is_not_overwritten(tmp_path: Path) -> None:
    root = tmp_path / "plain"
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    marker = root / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME
    marker.write_text('{"version": 9}', encoding="utf-8")

    code, text = _run(root, tmp_path)

    # 자격 판정이 그 표식을 판독 불가로 세우므로 설치기는 세우기 전에 거절한다.
    assert code == 1
    assert marker.read_text(encoding="utf-8") == '{"version": 9}'


# ------------------------------------------------------------ 브랜치 진단


def test_the_branch_warning_names_the_default_branch_from_origin_head(tmp_path: Path) -> None:
    origin = _main_checkout(tmp_path / "o", branch="trunk")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    _git(clone, "checkout", "-q", "-b", "feature")

    diagnosis = diagnose_branch(clone)
    lines = diagnosis.warning_lines(clone / STORE_DIRECTORY_NAME)

    assert diagnosis.default_branch == "trunk"
    assert diagnosis.default_source == DEFAULT_FROM_ORIGIN_HEAD
    assert lines and "'feature'" in lines[0] and "'trunk'" in lines[0]
    assert str((clone / STORE_DIRECTORY_NAME).resolve()) in lines[0]
    assert "not to a branch" in "\n".join(lines)


def test_on_the_default_branch_itself_there_is_no_warning(tmp_path: Path) -> None:
    origin = _main_checkout(tmp_path / "o", branch="main")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))

    assert diagnose_branch(clone).warning_lines(clone / STORE_DIRECTORY_NAME) == ()


def test_a_detached_head_and_an_unborn_branch_are_told_apart(tmp_path: Path) -> None:
    root = _main_checkout(tmp_path, branch="main")
    _git(root, "checkout", "-q", "--detach")
    detached = diagnose_branch(root)
    assert detached.head_state == HEAD_DETACHED
    assert "detached HEAD" in detached.warning_lines(root / STORE_DIRECTORY_NAME)[0]

    unborn = tmp_path / "unborn"
    unborn.mkdir()
    _git(unborn, "init", "-q", "-b", "fresh")
    fresh = diagnose_branch(unborn)
    assert fresh.current_branch == "fresh"


def test_disagreeing_remote_heads_leave_the_default_undetermined(tmp_path: Path) -> None:
    one = _main_checkout(tmp_path / "one", branch="main")
    two = _main_checkout(tmp_path / "two", branch="develop")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", "--origin", "alpha", str(one), str(clone))
    _git(clone, "remote", "add", "beta", str(two))
    _git(clone, "fetch", "-q", "beta")
    _git(clone, "remote", "set-head", "beta", "develop")

    diagnosis = diagnose_branch(clone)

    assert diagnosis.default_branch is None
    assert "undetermined" in diagnosis.warning_lines(clone / STORE_DIRECTORY_NAME)[0]


def test_outside_git_there_is_no_branch_warning(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    assert diagnose_branch(plain).warning_lines(plain / STORE_DIRECTORY_NAME) == ()
    code, text = _run(plain, tmp_path)
    assert code == 0 and "WARNING" not in text
