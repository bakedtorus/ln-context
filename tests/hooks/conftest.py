"""훅 시험의 무대 경로 — 저장소를 세우는 무대는 **본체 시험의 것을 쓴다**.

훅이 읽는 트리는 본체가 세운 그 트리여야 한다(손으로 조립한 트리는 시스템이 실제로
만들 수 있는 트리가 아니다 · ``tests/body/conftest.py`` 의 규율). 그래서
:mod:`write_stage` 를 여기서 다시 쓰지 않고 그 자리를 import 경로에 얹는다 —
무대가 둘이 되면 그중 하나가 조용히 낡는다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_BODY_STAGE = Path(__file__).resolve().parent.parent / "body"
if str(_BODY_STAGE) not in sys.path:
    sys.path.insert(0, str(_BODY_STAGE))


@pytest.fixture(autouse=True)
def _runtime_home_of_the_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """훅이 읽는 실행 영역(등록부·잠금)은 시험의 것이다 — 이 기계의 실제 runtime home 을 읽지 않는다.

    훅은 공급 절에서 프로젝트 등록부를 읽는다. 환경을 물려받는 하위 프로세스까지 같은 자리를 보도록
    변수로 준다. 제 자리를 따로 주는 시험은 그 뒤에 덮어쓴다.
    """
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(tmp_path / "runtime-home"))
