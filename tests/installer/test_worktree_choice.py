"""워크트리의 저장소 귀속 — 기본값이 없다는 것이 이 자리의 계약이다.

과녁 다섯: 1) 워크트리가 아니면 종전대로 세운다 2) 워크트리에서 인자가 없으면
아무것도 세우지 않고 사용법으로 거절한다 3) 본체를 쓰기로 하면 이 자리에는
저장소가 서지 않고 발견이 본체를 문다 4) 본체에 읽을 저장소가 없는데 본체를
쓰겠다는 것은 상태 불일치라 다른 코드로 거절한다 5) 이미 제 저장소를 가진
워크트리는 다시 묻지 않는다(재실행은 언제나 안전하다).

문면도 과녁이다 — 두 인자와 «손으로 복사하지 말라»가 사람이 실제로 막히는
자리(거절문·도움말·전역 출력) 셋 모두에 서야 한다.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

from lninstaller.cli import main, usage_text
from lncontextservice.installer.project_layer import NEXT_LAYER
from lninstallbase.locations import (InstallerLocations)
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.worktree_choice import (examine, judge)
from lninstallbase.installer_names import MAKE_OWN_STORE, USE_MAIN_STORE, USE_STORE
from lncontext.store.store_qualification import qualify_store_directory
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)


def _locations(tmp_path: Path) -> InstallerLocations:
    return InstallerLocations(
        source_root=str(tmp_path / "src"),
        interpreter=str(tmp_path / "python3"),
    )


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", *arguments],
        cwd=str(root),
        check=True,
        capture_output=True,
    )


def _main_checkout(tmp_path: Path) -> Path:
    """빈 커밋 하나를 가진 실제 git 저장소 — 워크트리를 달 수 있는 최소치."""
    root = tmp_path / "main"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t",
         "commit", "-q", "--allow-empty", "-m", "init")
    return root


def _worktree_of(main: Path, tmp_path: Path, name: str = "side") -> Path:
    site = tmp_path / name
    _git(main, "worktree", "add", "-q", str(site), "-b", name)
    return site


def _run(site: Path, tmp_path: Path, *arguments: str) -> tuple[int, str]:
    sink = io.StringIO()
    code = main(
        [PROJECT_VERB, *arguments],
        sink=sink,
        cwd=site,
        home=tmp_path / "home",
    )
    return code, sink.getvalue()


# ------------------------------------------------------- 워크트리가 아닐 때


def test_평범한_디렉터리는_인자_없이_종전대로_선다(tmp_path: Path) -> None:
    site = tmp_path / "plain"
    site.mkdir()

    code, text = _run(site, tmp_path)

    assert code == 0
    assert (site / STORE_DIRECTORY_NAME).is_dir()
    assert USE_MAIN_STORE not in text


# ------------------------------------------------- 워크트리에서 말하지 않으면


def test_워크트리에서_인자가_없으면_아무것도_세우지_않고_거절한다(
    tmp_path: Path,
) -> None:
    main_checkout = _main_checkout(tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    code, text = _run(site, tmp_path)

    assert code == 2
    assert not (site / STORE_DIRECTORY_NAME).exists()


def test_거절문이_두_갈래와_그_결과를_그_자리에서_전부_말한다(
    tmp_path: Path,
) -> None:
    main_checkout = _main_checkout(tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    _, text = _run(site, tmp_path)

    assert USE_MAIN_STORE in text
    assert MAKE_OWN_STORE in text
    assert str(main_checkout) in text


def test_거절문이_손으로_복사하지_말라를_싣는다(tmp_path: Path) -> None:
    """복사본은 공유가 아니다 — 같은 번호가 다른 내용을 갖고 되돌아오지 않는다."""
    main_checkout = _main_checkout(tmp_path)
    _run(main_checkout, tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    _, text = _run(site, tmp_path)

    assert "copy" in text
    assert "same number to different content" in text


# ------------------------------------------------------------ 본체를 쓴다


def test_본체를_쓰기로_하면_이_자리에는_저장소가_서지_않는다(
    tmp_path: Path,
) -> None:
    main_checkout = _main_checkout(tmp_path)
    _run(main_checkout, tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    code, _ = _run(site, tmp_path, USE_MAIN_STORE)

    assert code == 0
    assert not (site / STORE_DIRECTORY_NAME).exists()


def test_본체를_쓰기로_한_워크트리에서_발견이_본체의_저장소를_연다(
    tmp_path: Path,
) -> None:
    """계약의 끝은 문면이 아니라 발견이 실제로 무는 자리다."""
    main_checkout = _main_checkout(tmp_path)
    _run(main_checkout, tmp_path)
    site = _worktree_of(main_checkout, tmp_path)
    _run(site, tmp_path, USE_MAIN_STORE)

    resolution = discover_store(site)

    assert str(main_checkout) in str(resolution.directory)


def test_본체에_읽을_저장소가_없으면_다른_코드로_거절한다(
    tmp_path: Path,
) -> None:
    """인자를 안 말한 것은 사용법이고, 본체가 빈 것은 상태라 코드가 갈린다."""
    main_checkout = _main_checkout(tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    code, text = _run(site, tmp_path, USE_MAIN_STORE)

    assert code == 1
    assert MAKE_OWN_STORE in text
    assert not (site / STORE_DIRECTORY_NAME).exists()


# ---------------------------------------------------------- 제 것을 세운다


def test_제_저장소를_세우기로_하면_그_자리에_선다(tmp_path: Path) -> None:
    main_checkout = _main_checkout(tmp_path)
    _run(main_checkout, tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    code, _ = _run(site, tmp_path, MAKE_OWN_STORE)

    assert code == 0
    assert (site / STORE_DIRECTORY_NAME).is_dir()


def test_제_저장소를_가진_워크트리는_다시_묻지_않는다(tmp_path: Path) -> None:
    """재실행이 안전하다는 계약이 이 자리에서 깨지지 않는다."""
    main_checkout = _main_checkout(tmp_path)
    site = _worktree_of(main_checkout, tmp_path)
    _run(site, tmp_path, MAKE_OWN_STORE)

    code, _ = _run(site, tmp_path)

    assert code == 0


def test_두_기록이_나란히_서면_그_사실을_고지한다(tmp_path: Path) -> None:
    """묻지는 않되 조용히 두지도 않는다 — 검색만 비는 증상으로 만나지 않게."""
    main_checkout = _main_checkout(tmp_path)
    _run(main_checkout, tmp_path)
    site = _worktree_of(main_checkout, tmp_path)
    _run(site, tmp_path, MAKE_OWN_STORE)

    _, text = _run(site, tmp_path)

    assert "separate records" in text
    assert USE_MAIN_STORE in text


# ------------------------------------------------------------ 판정 자체


def test_판정은_자리를_세우지_않고_사실만_답한다(tmp_path: Path) -> None:
    """기능과 제약이 갈려 있다 — examine 은 아무것도 만들지 않는다."""
    main_checkout = _main_checkout(tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    situation = examine(site)

    assert situation.record_belongs_to_main()
    assert not situation.main_carries_store()
    assert not (site / STORE_DIRECTORY_NAME).exists()


def test_이미_선_자리는_인자_없이도_만들지_않음으로_답한다(
    tmp_path: Path,
) -> None:
    main_checkout = _main_checkout(tmp_path)
    site = _worktree_of(main_checkout, tmp_path)

    store = site / STORE_DIRECTORY_NAME
    store.mkdir()
    (store / STORE_FILE_NAME).touch()
    verdict = judge(examine(site), site=qualify_store_directory(store), choice=None)

    assert not verdict.refused()
    assert not verdict.make_store
    assert not verdict.uses_main_store


# -------------------------------------------------------------- 문면 셋


def test_도움말이_두_인자를_싣는다(tmp_path: Path) -> None:
    text = usage_text()

    assert USE_MAIN_STORE in text
    assert MAKE_OWN_STORE in text


def test_전역_출력의_문면이_워크트리의_한_마디를_함께_싣는다() -> None:
    """전역 출력이 프로젝트 명령의 매뉴얼이므로 그 매뉴얼에 이 갈림이 있어야 한다.

    ★``main([])`` 을 부르지 않는다 — 전역 층은 ``codex mcp add`` 를 실제로 치고,
    그 하위 프로세스는 부르는 쪽의 ``home`` 인자를 모른 채 이 기계의 실
    ``~/.codex/config.toml`` 을 고친다. 여기서 재는 것은 문면이므로 문면을 낸다.
    """
    text = NEXT_LAYER.format(
        follow_up="",
        project_command="<명령>",
        launcher="ln-context-hook",
        use_main_store=USE_MAIN_STORE,
        make_own_store=MAKE_OWN_STORE,
        use_store=USE_STORE,
    )

    assert USE_MAIN_STORE in text
    assert MAKE_OWN_STORE in text
    assert USE_STORE in text  # 셋째 말하기
    assert "copy" in text
