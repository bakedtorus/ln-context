"""표면 시험의 픽스처 — 임시 파일 저장소 위의 실 조립 하나.

무대는 :mod:`surface_stage` 가 짓는다. 여기는 수명(열고 닫기)만 진다 — 라이터
스레드가 뜨므로 시험마다 반드시 ``stop`` 해야 한다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from surface_stage import SurfaceStage


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    """실 조립 한 벌 — 시험이 끝나면 라이터를 세우고 연결을 반납한다."""
    built = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        yield built
    finally:
        built.close()
