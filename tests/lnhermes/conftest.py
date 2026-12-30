"""어댑터 시험의 선행 조건 — **호스트 스텁이 import 보다 먼저** 서야 한다.

:mod:`lnhermes` 는 기반 클래스(``agent.context_engine.ContextEngine``)를 모듈
최상단에서 문다. 실물 호스트가 없는 이 자리에서 그 import 가 서려면 가짜 ``agent``
가 ``sys.modules`` 에 먼저 꽂혀 있어야 하고, 그 «먼저»의 자리가 conftest 다.

★**무대는 다시 안 짓는다**: 저장소를 세우는 무대(``tests/body``)와 훅의 자리를
세우는 무대(``tests/hooks``), 호스트 메시지를 짓는 손(``tests/window``), 실 표면
조립과 결정적 임베더(``tests/surface``))를 import 경로에 얹어 **그대로 쓴다**.
무대가 둘이 되면 그중 하나가 조용히 낡는다(``tests/hooks/conftest.py`` 의 규율과
같다).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterator

_HERE = Path(__file__).resolve().parent
_TESTS = _HERE.parent

for _stage in (
    _HERE,
    _TESTS / "body",
    _TESTS / "hooks",
    _TESTS / "surface",
    _TESTS / "window",
):
    if str(_stage) not in sys.path:
        sys.path.insert(0, str(_stage))

import pytest  # noqa: E402  — 위 경로가 선 뒤라야 한다.
from host_stage import PLUGIN_KEY, install_agent_stub, reset_agent_stub  # noqa: E402

install_agent_stub()

from lnhermes import plugin_settings  # noqa: E402
from lnhermes.surface_registry import REGISTRY  # noqa: E402
from lnhermes.window_context_engine import WindowContextEngine  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_host() -> Iterator[None]:
    """호스트가 아는 사실도 프로세스 전역 표들도 **시험마다 처음 상태**로.

    스텁 자체는 갈아 끼우지 않는다(모듈이 이미 그것을 물었다) — 손잡이만
    되돌린다. 표면 캐시는 라이터 스레드를 물고 있으므로 **시험이 끝난 뒤에도**
    거둔다(안 거두면 시험 사이에 스레드와 열린 sqlite 연결이 쌓인다).
    """
    reset_agent_stub()
    WindowContextEngine.registry().forget_all()
    REGISTRY.reset()
    # The plugin's register declares its settings area; a test that opens a surface without it stands the same.
    plugin_settings.bind_plugin_settings(PLUGIN_KEY)
    yield
    REGISTRY.reset()
    WindowContextEngine.registry().forget_all()
    plugin_settings.reset_plugin_settings()
