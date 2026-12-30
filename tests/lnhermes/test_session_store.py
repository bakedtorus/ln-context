"""부재의 답 — «없다»만 주면 아무도 초기화를 못 한다.

과녁 일곱: **발견 부재 문면이 세우는 한 줄을 데리고 간다** · **그 한 줄은 설치기의
조립 함수 하나에서 온다**(빈 표면 MCP 서버의 거절과 **같은 자리** — 문자열
재타이핑이 아니다) · **그 문면이 도구 거절로 그대로 흐른다**(hermes 에이전트가
문을 두드리면 «없다 + 세우는 한 줄»을 받는다) · **시점도 조건도 지정하지 않는다**
(도착한 순간이 이미 그 용건이다) · **«실행이 끝이다»를 닫고 배선 매뉴얼을
가리킨다**(부정 절을 늘리는 대신 설명서로 보낸다) · **문패의 경로도 설치기의
자리표에서 온다** · **다른 부재 갈래에는 안 붙는다**(세울 자리가 없거나, 답이
(세울 자리가 없는 자리).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from lninstallbase.installer_help_topics import HelpTopic
from lninstallbase.installer_names import help_command
from lninstallbase.locations import (
    InstallerLocations,
)
from lncontext.interface_text import text
from lncontextservice.surface.mcp_server import McpServer
import lnhermes.session_store as session_store_module
from lnhermes.project_founding import (
    LAST_STEP,
    OFFER_INSTRUCTION,
    founding_invitation,
    founding_notice,
    manual_pointer,
)
from lnhermes.session_store import NO_CWD, resolve_session_store
from lnhermes.surface_registry import SurfaceRegistry

SENTINEL = "SENTINEL_PYTHONPATH=/조립기가/짓는다 /인터프리터 -m 설치기 project"


@pytest.fixture()
def stamped(monkeypatch: pytest.MonkeyPatch) -> str:
    """명령 조립 함수 하나를 표식으로 바꾼다 — 읽는 자리 전부가 이것을 본다."""
    monkeypatch.setattr(
        InstallerLocations, "project_command", lambda self: SENTINEL
    )
    return SENTINEL


# -------------------------------------------------------------- 발견 부재


def test_발견_부재_문면이_세우는_한_줄을_데리고_간다(
    tmp_path: Path, stamped: str
) -> None:
    """«없다»만 주면 세션의 에이전트가 초기화를 못 한다(의 그 자리)."""
    store = resolve_session_store(str(tmp_path))

    assert not store.found()
    # 세션의 자리를 아는 거절은 그 자리를 이름하고 그 자리로 들어가는 한 줄을 싣는다.
    assert text("hook.founding.offer_instruction_at", location=str(tmp_path)) in store.statement()
    assert OFFER_INSTRUCTION not in store.statement()
    assert stamped in store.statement()


def test_거절_꼬리는_시점도_조건도_지정하지_않는다(tmp_path: Path) -> None:
    """도착한 순간이 이미 그 용건이다 — 주입과 «언제»가 다른 이유가 이것이다.

    주입은 세션 개시의 1회 고지라 받는 쪽에 아직 용건이 없어 시점을 문면이
    지정해야 하지만(«이번 답변 말미에»), 이 답은 저장소를 **쓰려던** 호출에
    대한 것이라 시점을 다시 정할 것이 없다. 관측된 필요를 조건절로 되돌려
    적으면 그것이 유예의 문이 된다.
    """
    statement = resolve_session_store(str(tmp_path)).statement()

    assert "Offer the installation to the user" in statement
    assert "Once they agree" in statement
    assert "when you need it" not in statement
    assert "At the end of this reply" not in statement


def test_거절_꼬리가_실행이_끝임을_닫고_설명서를_가리킨다(
    tmp_path: Path,
) -> None:
    """열려 있는 다음 칸을 안 닫으면 statement 의 «못박아라» 절이 그 자리를 찬다.

    실측: 설치를 마친 에이전트가 «마지막 한 걸음»이라며 mcp_servers 못박기 항목을
    지어내 설정 승인 문턱까지 갔다. 도구의 문은 세션 cwd 발견으로 즉시 붙으므로
    그 걸음은 존재하지 않는다. ★부정 절을 늘려 막는 대신 **설명서로 보낸다** —
    조각난 부정은 남은 칸을 또 추론으로 메우게 한다.
    """
    statement = resolve_session_store(str(tmp_path)).statement()

    assert LAST_STEP in statement
    assert "with no further wiring" in statement
    assert help_command("agents") in statement


def test_문패의_명령은_설치기의_도움말_함수에서_온다(tmp_path: Path) -> None:
    """명령을 문면에 다시 적으면 도움말 주제가 바뀌는 날 그 다리가 끊긴다.

    help_command 하나가 그 한 줄을 짓는다 — 세 문면이 그것을 읽는다.
    """
    expected = help_command("agents")

    assert "Hermes" in HelpTopic("agents", "").details()  # 다리가 실제로 닿는다
    assert expected in resolve_session_store(str(tmp_path)).statement()
    assert expected in founding_notice()
    assert expected in founding_invitation()


def test_정본이_없으면_크게_말한다(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """다리는 놓였는데 끝이 비면 «매뉴얼을 못 찾더라»로만 드러난다.

    문패는 그대로 싣는다 — 경로를 지우면 옮겨간 자리를 찾을 단서까지 사라진다.
    """
    def missing(self: HelpTopic) -> str:
        raise FileNotFoundError(f"no help_topics/{self.name}.txt")

    monkeypatch.setattr(HelpTopic, "details", missing)

    with caplog.at_level(logging.WARNING):
        pointer = manual_pointer()

    assert help_command("agents") in pointer
    said = [record.getMessage() for record in caplog.records]
    assert any(
        "could not be read" in line for line in said
    ), said


def test_그_한_줄은_설치기의_조립_함수에서_온다(
    tmp_path: Path, stamped: str
) -> None:
    """★재타이핑이면 조립기를 갈아도 문면이 안 바뀐다 — 그 실패를 여기서 잡는다."""
    source = Path(session_store_module.__file__).read_text(encoding="utf-8")

    assert stamped not in source
    assert stamped in resolve_session_store(str(tmp_path)).statement()


def test_빈_표면_서버와_hermes_가_같은_한_줄을_말한다(
    tmp_path: Path, stamped: str
) -> None:
    """무대가 둘인데 문면이 갈리면 그중 하나가 낡는다 — 조립은 한 자리다."""
    empty = McpServer((), absence="저장소가 없다")
    rejected = empty.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "recall", "arguments": {}},
        }
    )
    assert rejected is not None
    served = json.dumps(rejected, ensure_ascii=False)

    assert stamped in served
    assert stamped in resolve_session_store(str(tmp_path)).statement()


def test_부재_문면은_도구_거절로_그대로_흐른다(
    tmp_path: Path, stamped: str
) -> None:
    """hermes 에이전트가 문을 두드리면 «없다 + 세우는 한 줄»을 받는다."""
    store = resolve_session_store(str(tmp_path))
    doors = SurfaceRegistry().doors_for(store)

    answered = doors.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "recall", "arguments": {}},
        }
    )

    assert answered is not None
    assert stamped in json.dumps(answered, ensure_ascii=False)


def test_조립을_못_하면_문장만_나가고_반쪽_명령은_안_나간다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """실행할 수 없는 «세워라»는 지시가 아니라 소음이다 — 대신 로그가 크다."""

    def explode(self: Any) -> str:
        raise ValueError("인터프리터의 절대경로를 못 읽었다")

    monkeypatch.setattr(InstallerLocations, "project_command", explode)

    statement = resolve_session_store(str(tmp_path)).statement()

    assert OFFER_INSTRUCTION not in statement
    assert statement  # 사유는 여전히 있다(빈 부재는 없다)


# -------------------------------------------------------- 안 붙는 갈래


def test_실행위치가_없으면_세우라고_안_한다(stamped: str) -> None:
    """세울 «그 프로젝트»가 없다 — 그 세션은 프로젝트가 아니다."""
    store = resolve_session_store("")

    assert store.statement() == NO_CWD
    assert stamped not in store.statement()
