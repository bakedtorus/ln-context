"""프로젝트 층 — 자리 셋(저장소 · 무시 규칙 · 온보딩 다리)의 멱등.

과녁 넷: 1) 두 번 돌리면 두 번째는 전부 무동작이다 2) 남의 파일은 한 글자도 안
고친다(말미 첨부만) 3) 파일이 없으면 블록 하나로 새로 짓는다 4) 정형구 표지가
중복을 막는 유일한 기준이다.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

from lninstaller.cli import main
from lninstallbase.locations import (MANUAL_RELATIVE, ONBOARDING_SKILL_RELATIVE, PROJECT_DECLARATION_NAME, PROJECT_NAME, SKILL_TOPIC_FILES, InstallerLocations)
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.stage_definition_step import STAGE_DEFINITION_STEP_NAME
from lncontextservice.installer.project_registry_step import REGISTRY_STEP
from lncontextservice.installer.project_wiring import (
    GITIGNORE_BODY,
    GITIGNORE_NAME,
    LEGACY_BACKUP_ABSENT,
    LEGACY_BACKUP_CONFLICT,
    LEGACY_BACKUP_STEP,
    ONBOARDING_SENTINEL,
    ONBOARDING_TARGETS,
    ProjectReport,
    ProjectStep,
    install_project,
    onboarding_block,
)
from lncontextservice.surface.archive_surface import (
    EXPORT_DIRECTORY_NAME,
    LEGACY_EXPORT_DIRECTORY_NAME,
)
from lncontext.store.store_qualification import LOCAL_STORE_MARKER_NAME
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    discover_store,
)

EXISTING = "# 어떤 프로젝트\n\n이 줄은 사람의 것이다.\n"


def _locations(tmp_path: Path) -> InstallerLocations:
    """정본 셋(스킬 · 두 매뉴얼)이 실제로 서 있는 체크아웃 꼴의 가짜 자리 하나."""
    skill = tmp_path / "저장소" / "src" / ONBOARDING_SKILL_RELATIVE
    skill.parent.mkdir(parents=True)
    skill.write_text("# 플러그인 스킬\n", encoding="utf-8")
    for topic in SKILL_TOPIC_FILES:
        (skill.parent / "references").mkdir(exist_ok=True)
        (skill.parent / "references" / topic).write_text("# topic\n", encoding="utf-8")
    for manual in (MANUAL_RELATIVE,):
        (tmp_path / "저장소" / manual).write_text("# 매뉴얼\n", encoding="utf-8")
    (tmp_path / "저장소" / PROJECT_DECLARATION_NAME).write_text(
        f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8"
    )
    return InstallerLocations(
        interpreter="/기계/bin/python3",
        source_root=str(tmp_path / "저장소" / "src"),
    )


# ------------------------------------------------------------------ 멱등


def test_the_second_run_does_nothing_at_all(tmp_path: Path) -> None:
    """★재실행이 안전하지 않으면 사람이 «이미 했던가»를 기억해야 한다."""
    root = tmp_path / "project"
    root.mkdir()
    locations = _locations(tmp_path)

    first = install_project(root, locations, make_store=True)
    frozen = {
        path: path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
    second = install_project(root, locations, make_store=True)

    acted = {step.what: step.acted for step in first.steps}
    # 옛 이름의 백업 자리가 없는 프로젝트라, 이관 걸음만 처음부터 무동작이다 —
    # 그리고 표식의 비추적 확인은 검사라 무동작이다(git 밖이면 볼 것도 없다).
    assert acted.pop(LEGACY_BACKUP_STEP) is False
    # 방금 세운 저장소는 식별자로 서 있어 정의 걸음도 무동작이다.
    assert acted.pop(STAGE_DEFINITION_STEP_NAME) is False
    # 등록부의 자리(runtime home)를 주지 않은 실행이라 등록 걸음은 «등록하지 않음»이다.
    assert acted.pop(REGISTRY_STEP) is False
    assert acted.pop(f"{STORE_DIRECTORY_NAME}/{LOCAL_STORE_MARKER_NAME} untracked") is False
    assert all(acted.values())
    assert first.acted() is True
    assert not any(step.acted for step in second.steps)
    assert second.acted() is False
    assert second.notes == ()
    assert {
        path: path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    } == frozen


def test_the_store_place_becomes_discoverable(tmp_path: Path) -> None:
    """이 층이 하는 일은 서버가 **발견할 수 있는 자리**를 만드는 것이다."""
    root = tmp_path / "project"
    root.mkdir()

    install_project(root, _locations(tmp_path), make_store=True)

    resolution = discover_store(root)
    assert resolution.found()
    assert resolution.directory == str((root / STORE_DIRECTORY_NAME).resolve())


# ------------------------------------------------------------------ 무시 규칙


def test_the_ignore_rule_lives_inside_the_store(tmp_path: Path) -> None:
    """프로젝트 루트의 무시 파일에는 한 줄도 필요 없어진다."""
    root = tmp_path / "project"
    root.mkdir()

    install_project(root, _locations(tmp_path), make_store=True)

    body = (root / STORE_DIRECTORY_NAME / GITIGNORE_NAME).read_text(
        encoding="utf-8"
    )
    assert body == GITIGNORE_BODY
    # 자기 자신은 추적하지 않는다 — 추적된 껍데기가 워크트리마다
    # 실려 가던 자리다. 로컬 표식도 «전부 무시»에 남는다.
    assert body.splitlines() == ["*", "!domain.json"]
    assert not (root / GITIGNORE_NAME).exists()


def test_an_existing_ignore_file_is_not_touched(tmp_path: Path) -> None:
    """사람이 조정해 둔 무시 규칙의 주인은 사람이다."""
    root = tmp_path / "project"
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    mine = "!내가_정한것\n"
    (root / STORE_DIRECTORY_NAME / GITIGNORE_NAME).write_text(
        mine, encoding="utf-8"
    )

    install_project(root, _locations(tmp_path), make_store=True)

    assert (root / STORE_DIRECTORY_NAME / GITIGNORE_NAME).read_text(
        encoding="utf-8"
    ) == mine


# ------------------------------------------------------------------ 온보딩


def test_an_existing_document_keeps_every_character(tmp_path: Path) -> None:
    """★있는 내용은 한 글자도 안 고친다 — 붙이는 것은 말미뿐이다."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "CLAUDE.md").write_text(EXISTING, encoding="utf-8")

    install_project(root, _locations(tmp_path), make_store=True)

    text = (root / "CLAUDE.md").read_text(encoding="utf-8")
    assert text.startswith(EXISTING)
    assert ONBOARDING_SENTINEL in text
    assert "session start ritual" not in text
    assert "greeting or small talk" in text
    assert "Reading is unconditional" in text
    assert "depends on the current request" in text
    assert str(
        tmp_path / "저장소" / "src" / ONBOARDING_SKILL_RELATIVE
    ) in text


def test_a_missing_document_is_created_from_the_block_alone(
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    locations = _locations(tmp_path)

    install_project(root, locations, make_store=True)

    for name in ONBOARDING_TARGETS:
        assert (root / name).read_text(encoding="utf-8") == onboarding_block(
            locations.onboarding_skill(), locations.skill_references()
        )


def test_the_sentinel_is_the_only_guard_against_a_second_block(
    tmp_path: Path,
) -> None:
    """표지만 있으면 본문이 어떻게 바뀌어 있든 다시 붙이지 않는다."""
    root = tmp_path / "project"
    root.mkdir()
    mine = f"# 내 문서\n\n{ONBOARDING_SENTINEL}\n사람이 다시 쓴 안내.\n"
    (root / "AGENTS.md").write_text(mine, encoding="utf-8")

    install_project(root, _locations(tmp_path), make_store=True)

    assert (root / "AGENTS.md").read_text(encoding="utf-8") == mine


def test_a_document_without_a_trailing_newline_still_gets_a_gap(
    tmp_path: Path,
) -> None:
    """말미 첨부가 남의 마지막 줄에 달라붙지 않는다."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "CLAUDE.md").write_text("마지막 줄", encoding="utf-8")

    install_project(root, _locations(tmp_path), make_store=True)

    text = (root / "CLAUDE.md").read_text(encoding="utf-8")
    assert text.startswith("마지막 줄\n\n" + ONBOARDING_SENTINEL)


# ------------------------------------------- 옛 이름의 백업 디렉터리 이관


def _migration(report: ProjectReport) -> ProjectStep:
    """이관 걸음 하나 — 이름으로 집어 온다."""
    return next(
        step for step in report.steps if step.what == LEGACY_BACKUP_STEP
    )


def _git(root: Path, *arguments: str) -> str:
    """그 프로젝트에서 git 한 번 — 시험이 실패를 조용히 넘기지 않는다."""
    done = subprocess.run(
        ("git", "-C", str(root), *arguments),
        capture_output=True,
        text=True,
        check=True, encoding="utf-8")
    return done.stdout


def _legacy_backup(root: Path, name: str = "item.jsonl") -> Path:
    """옛 이름으로 쓰인 산출물 한 벌."""
    directory = root / LEGACY_EXPORT_DIRECTORY_NAME
    directory.mkdir(parents=True)
    (directory / name).write_text('{"no": 1}\n', encoding="utf-8")
    return directory


def test_a_project_without_the_old_name_is_left_alone(tmp_path: Path) -> None:
    """옛 이름의 자리가 없으면 이관은 무동작이고 새 자리도 안 생긴다."""
    root = tmp_path / "project"
    root.mkdir()

    report = install_project(root, _locations(tmp_path), make_store=True)

    step = _migration(report)
    assert (step.acted, step.detail) == (False, LEGACY_BACKUP_ABSENT)
    assert not (root / EXPORT_DIRECTORY_NAME).exists()
    assert report.notes == ()


def test_an_untracked_legacy_backup_directory_is_renamed(
    tmp_path: Path,
) -> None:
    """★git 밖의 자리는 그냥 이름을 바꾼다 — 그리고 두 번째 실행은 무동작이다."""
    root = tmp_path / "project"
    _legacy_backup(root)
    locations = _locations(tmp_path)

    report = install_project(root, locations, make_store=True)

    step = _migration(report)
    assert step.acted is True
    assert step.detail == (
        f"moved {LEGACY_EXPORT_DIRECTORY_NAME}/ -> "
        f"{EXPORT_DIRECTORY_NAME}/ (rename)"
    )
    assert not (root / LEGACY_EXPORT_DIRECTORY_NAME).exists()
    assert (root / EXPORT_DIRECTORY_NAME / "item.jsonl").read_text(
        encoding="utf-8"
    ) == '{"no": 1}\n'
    assert report.notes == ()
    # 옮긴 뒤에는 옛 이름이 없다 = 재실행이 다시 옮길 것도 없다.
    again = _migration(install_project(root, locations, make_store=True))
    assert (again.acted, again.detail) == (False, LEGACY_BACKUP_ABSENT)


def test_a_tracked_legacy_backup_directory_moves_with_git_mv(
    tmp_path: Path,
) -> None:
    """★git이 아는 자리는 ``git mv`` 로 옮긴다 — 이력이 이어져야 diff가 작다."""
    root = tmp_path / "project"
    _legacy_backup(root)
    _git(root, "init", "-q")
    _git(root, "add", LEGACY_EXPORT_DIRECTORY_NAME)

    report = install_project(root, _locations(tmp_path), make_store=True)

    step = _migration(report)
    assert step.acted is True
    assert step.detail == (
        f"moved {LEGACY_EXPORT_DIRECTORY_NAME}/ -> "
        f"{EXPORT_DIRECTORY_NAME}/ (git mv)"
    )
    # 디스크만이 아니라 **git이 아는 것**도 새 이름이다.
    tracked = _git(root, "ls-files").splitlines()
    assert f"{EXPORT_DIRECTORY_NAME}/item.jsonl" in tracked
    assert not any(
        one.startswith(f"{LEGACY_EXPORT_DIRECTORY_NAME}/") for one in tracked
    )
    assert not (root / LEGACY_EXPORT_DIRECTORY_NAME).exists()


def test_both_names_at_once_are_untouched_and_spoken_loudly(
    tmp_path: Path,
) -> None:
    """★어느 쪽이 최신인지는 사람만 안다 — 합치지 않고 크게 말한다."""
    root = tmp_path / "project"
    _legacy_backup(root, "old.jsonl")
    (root / EXPORT_DIRECTORY_NAME).mkdir()
    (root / EXPORT_DIRECTORY_NAME / "new.jsonl").write_text(
        '{"no": 2}\n', encoding="utf-8"
    )

    report = install_project(root, _locations(tmp_path), make_store=True)

    step = _migration(report)
    assert step.acted is False
    assert step.detail == LEGACY_BACKUP_CONFLICT
    # 걸음 줄 하나에 묻히지 않게 보고의 note로 한 번 더 선다.
    assert report.notes == (LEGACY_BACKUP_CONFLICT,)
    assert "by hand" in LEGACY_BACKUP_CONFLICT
    # 두 자리 다 한 글자도 안 바뀐다.
    assert (root / LEGACY_EXPORT_DIRECTORY_NAME / "old.jsonl").read_text(
        encoding="utf-8"
    ) == '{"no": 1}\n'
    assert (root / EXPORT_DIRECTORY_NAME / "new.jsonl").read_text(
        encoding="utf-8"
    ) == '{"no": 2}\n'


# --------------------------------------------------------- 정본 부재는 loud


def test_a_skill_that_is_not_there_is_spoken_loudly(tmp_path: Path) -> None:
    """다리가 가리키는 자리가 비어 있으면 그 다리는 아무 데도 안 닿는다.

    정본은 셋이고 셋 다 각자의 줄로 선다 — 하나만 검사하면 나머지의 부재는
    «에이전트가 매뉴얼을 못 찾더라»로만 드러난다.
    """
    root = tmp_path / "project"
    root.mkdir()
    nowhere = InstallerLocations(
        interpreter="/기계/bin/python3",
        source_root=str(tmp_path / "없는저장소" / "src"),
    )

    report = install_project(root, nowhere, make_store=True)

    # 스킬, README, 그리고 스킬 옆의 주제 파일마다 한 줄이다.
    assert len(report.notes) == 2 + len(SKILL_TOPIC_FILES)
    assert all(note.startswith("warning") for note in report.notes)
    assert "plugin manual skill" in report.notes[0]
    assert nowhere.manual() in report.notes[1]
    assert all("skill topic file" in note and nowhere.skill_references() in note for note in report.notes[2:])


def test_only_the_absent_manual_is_spoken(tmp_path: Path) -> None:
    """있는 것은 말하지 않고 없는 것만 그 이름으로 말한다."""
    root = tmp_path / "project"
    root.mkdir()
    locations = _locations(tmp_path)
    missing = locations.skill_topic_files()[0]
    missing.unlink()

    report = install_project(root, locations, make_store=True)

    assert len(report.notes) == 1
    assert "skill topic file" in report.notes[0]
    assert str(missing) in report.notes[0]


# ------------------------------------------------------------------ 엔트리


def test_the_entry_reports_what_it_did_and_did_not(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    first, second = io.StringIO(), io.StringIO()

    assert main([PROJECT_VERB], first, cwd=root) == 0
    assert main([PROJECT_VERB], second, cwd=root) == 0

    # 진행 줄이 걸음마다 그 줄을 한 번 더 싣는다 — 세는 것은 구획이다.
    from lninstallbase.output_sections import sections_of

    first_sections, second_sections = sections_of(first.getvalue()), sections_of(second.getvalue())
    assert "[created]" in first_sections
    # 첫 실행의 무동작은 이관 걸음(옛 이름의 백업 자리가 없다)과 표식의 비추적
    # 확인(검사)뿐이다.
    assert first_sections.count("[no change]") == 4  # 이관·비추적 확인·정의(방금 섰다)·등록(자리 없음)
    assert LEGACY_BACKUP_ABSENT in first_sections
    assert "[created]" not in second.getvalue()
    # 둘째 실행은 이미 저장소인 자리라 표식을 새로 두지 않는다 — 자리·무시 규칙·
    # 표식의 비추적 확인·이름(이미 정해짐)·이관과 온보딩 다리들.
    assert second_sections.count("[no change]") == 7 + len(
        ONBOARDING_TARGETS
    )
    assert "idempotent" in second_sections


def test_launcher_안내_블록은_두_번째_실행에서_무동작이다(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    locations = _locations(tmp_path)
    install_project(root, locations, make_store=True)
    before = (root / "AGENTS.md").read_bytes()
    report = install_project(root, locations, make_store=True)
    assert (root / "AGENTS.md").read_bytes() == before
    assert not any(step.acted and step.what == "AGENTS.md" for step in report.steps)


def test_ln_context_체크아웃_자신에는_온보딩_블록을_붙이지_않는다(tmp_path: Path) -> None:
    """체크아웃의 지침 파일이 곧 매뉴얼이다 — 붙이면 사람이 매번 되돌린다."""
    locations = _locations(tmp_path)
    root = Path(locations.source_root).parent  # 그 체크아웃의 뿌리
    (root / "CLAUDE.md").write_text("# 저장소의 지침\n", encoding="utf-8")

    report = install_project(root, locations, make_store=True)

    assert (root / "CLAUDE.md").read_text(encoding="utf-8") == "# 저장소의 지침\n"
    assert not (root / "AGENTS.md").exists()
    assert any(
        not step.acted and "ln-context checkout itself" in step.detail
        for step in report.steps if step.what == "AGENTS.md"
    )
    # 다른 프로젝트에는 종전대로 붙는다.
    other = tmp_path / "other"
    other.mkdir()
    install_project(other, locations, make_store=True)
    assert ONBOARDING_SENTINEL in (other / "AGENTS.md").read_text(encoding="utf-8")


def test_설치기를_돌린_곳이_아닌_다른_ln_context_체크아웃에도_붙이지_않는다(
    tmp_path: Path,
) -> None:
    """배포 체크아웃의 설치기로 개발 worktree에 프로젝트 층을 돌린 경우다.

    그 worktree의 지침 파일도 곧 매뉴얼이므로, 설치기가 어느 체크아웃에서
    돌았는지와 관계없이 프로젝트 뿌리가 ln-context 체크아웃이면 붙이지 않는다.
    """
    locations = _locations(tmp_path)  # 설치기가 도는 체크아웃(배포 자리)
    worktree = tmp_path / "worktree"
    (worktree / "src").mkdir(parents=True)
    (worktree / PROJECT_DECLARATION_NAME).write_text(
        f'[project]\nname = "{PROJECT_NAME}"\n', encoding="utf-8"
    )
    (worktree / "CLAUDE.md").write_text("# worktree의 지침\n", encoding="utf-8")

    report = install_project(worktree, locations, make_store=True)

    assert (worktree / "CLAUDE.md").read_text(encoding="utf-8") == "# worktree의 지침\n"
    assert not (worktree / "AGENTS.md").exists()
    assert any(
        not step.acted and "ln-context checkout itself" in step.detail
        for step in report.steps if step.what == "AGENTS.md"
    )


def test_src_옆_선언이_다른_패키지면_ln_context_체크아웃이_아니다(tmp_path: Path) -> None:
    """남의 프로젝트가 src 와 pyproject.toml 을 가져도 종전대로 블록이 붙는다."""
    locations = _locations(tmp_path)
    project = tmp_path / "someone_else"
    (project / "src").mkdir(parents=True)
    (project / PROJECT_DECLARATION_NAME).write_text(
        '[project]\nname = "someone-else"\n', encoding="utf-8"
    )

    install_project(project, locations, make_store=True)

    assert ONBOARDING_SENTINEL in (project / "AGENTS.md").read_text(encoding="utf-8")


def _block_of(source_root: str, separator: str = "/") -> str:
    """The onboarding block an installation at *source_root* writes."""
    skill = source_root + separator + ONBOARDING_SKILL_RELATIVE.as_posix().replace("/", separator)
    return onboarding_block(skill, skill.rsplit(separator, 1)[0] + separator + "references")


@pytest.mark.parametrize("name", ONBOARDING_TARGETS)
def test_project_replaces_generated_blocks_in_place_across_installations(tmp_path: Path, name: str) -> None:
    project = tmp_path / "project"
    project.mkdir()
    locations = _locations(tmp_path)
    old, relocated = _block_of("/old/one/src"), _block_of("/old/two/src")
    head = "# Project rules\r\n\n"
    middle = "\n## Person's notes\r\nKeep this example.\n"
    tail = "\r\n# End\r\n"
    target = project / name
    target.write_bytes((head + old.replace("\n", "\r\n") + middle + relocated + tail).encode())

    install_project(project, locations, make_store=True)
    current = onboarding_block(locations.onboarding_skill(), locations.skill_references())
    expected = (head + current.replace("\n", "\r\n") + middle + tail).encode()
    assert target.read_bytes() == expected
    assert f"Set `PYTHONPATH` to `{locations.source_root}` for both commands" in current
    install_project(project, locations, make_store=True)
    assert target.read_bytes() == expected


def test_rewire_preserves_a_fenced_example_and_an_edited_block(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    locations = _locations(tmp_path)
    old = _block_of("/old/one/src")
    edited = old.replace("You run the installer yourself.", "Our own instructions.")
    assert edited != old
    content = "````md\n" + old + "````\n\n" + edited
    target = project / "CLAUDE.md"
    target.write_bytes(content.encode())
    install_project(project, locations, make_store=True)
    assert target.read_bytes() == content.encode()


def test_windows_generated_paths_can_be_upgraded_on_another_platform(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    locations = _locations(tmp_path)
    target = project / "AGENTS.md"
    bom = b"\xef\xbb\xbf"
    target.write_bytes(bom + _block_of(r"C:\old\ln_context\src", "\\").encode())
    install_project(project, locations, make_store=True)
    assert target.read_bytes() == bom + onboarding_block(locations.onboarding_skill(),
                                                         locations.skill_references()).encode()
