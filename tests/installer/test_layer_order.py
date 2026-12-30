"""두 층의 순서 — 프로젝트 층은 전역 층을 **확인하지 않는다**.

설치는 명령 둘이고 사람은 «1단계 → 2단계»로 읽는다. 그 순서가 **강제인가 권고인가**가
이 시험의 과녁이다. 답은 권고다: 프로젝트 명령은 전역 배선을 읽지도 요구하지도 않고
그대로 완주한다. 막지 않는 이유는 두 층이 서로의 상태를 묻지 않기 때문이고, 그래야
재실행이 언제나 안전하다는 성질이 층을 건너 깨지지 않는다.

★**막지 않는 것과 순서가 없는 것은 다르다.** 전역 배선이 서기 전에는 서버가 없으므로
이 명령이 세운 자리를 열 주체가 없다. 그래서 완주하되 그 사실을 출력이 말해야 한다 —
«전역 배선이 서 있으면 다음 세션의 서버가 이 저장소를 연다». 그 한 마디가 없으면
사람은 «자리가 섰으니 됐다»로 읽고, 도구가 안 보이는 이유를 다른 데서 찾는다.

강제인 순서는 이 자리가 아니라 다른 둘이고 각자의 시험이 진다 — 워크트리의
``--use-main-store`` 가 본체의 저장소를 요구하는 것은
:mod:`tests.installer.test_worktree_choice`, 이미 선 저장소에 다른 첫 이름을 주는 것은
:mod:`tests.body.test_schema` 가 덮는다.
"""

from __future__ import annotations

import io
from pathlib import Path

from lncontextservice.access.project_registry import REGISTRY_FILE_NAME, REGISTRY_LOCK_NAME
from lninstaller.cli import main
from lninstallbase.installer_names import PROJECT_VERB
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME


def _project(site: Path, home: Path) -> tuple[int, str]:
    """프로젝트 명령 한 번 — 홈은 시험 것이라 실 설정에 닿지 않는다."""
    sink = io.StringIO()
    # 실행 로그는 홈 밖의 시험 자리에 둔다 — 이 시험은 프로젝트 층이 홈을 읽지 않음을 본다.
    code = main([PROJECT_VERB], sink=sink, cwd=site, home=home, run_log_directory=home.parent / "run-logs")
    return code, sink.getvalue()


def test_전역_배선이_없어도_프로젝트_명령은_완주한다(tmp_path: Path) -> None:
    """1단계를 건너뛴 기계에서도 2단계가 자리를 세운다 — 층은 서로를 묻지 않는다."""
    site = tmp_path / "project"
    site.mkdir()
    untouched_home = tmp_path / "home"  # 만들지도 않는다 — 읽지 않는다는 뜻이다

    code, _ = _project(site, untouched_home)

    assert code == 0
    assert (site / STORE_DIRECTORY_NAME).is_dir()
    # 프로젝트 층이 홈 쪽에 남기는 것은 실행 영역의 등록부 두 파일뿐이다 — 전역 배선은
    # 읽지도 쓰지도 않는다.
    left = {path.name for path in untouched_home.rglob("*") if path.is_file()} if untouched_home.exists() else set()
    assert left <= {REGISTRY_FILE_NAME, REGISTRY_LOCK_NAME}


def test_완주하면서도_전역_배선이_선행임을_출력이_말한다(tmp_path: Path) -> None:
    """막지 않으므로 문면이 진다 — 서버가 있어야 이 자리가 열린다는 것."""
    site = tmp_path / "project"
    site.mkdir()

    _, text = _project(site, tmp_path / "home")

    assert "global wiring in place" in text
