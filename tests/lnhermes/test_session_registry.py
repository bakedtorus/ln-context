"""세션 표 — 훅이 **살아 있는 사본**을 되찾는 길과 그 표의 상한.

과녁: **세션으로 사본을 되찾는다** · **모르는 세션은 아무것도 못 찾는다**(다른 사본으로
안 떨어진다) · **최근 사본은 식별 없는 명령의 별도 문만 준다** · **상한을 넘으면
보호되지 않은 오래된 것부터 축출한다** · **사용 중인 칸은 축출하지 않고, 축출할 칸이
없으면 등록을 거절한다** · **쥔 참조는 표가 바뀌어도 그대로다** · **축출된 사본은 제
식별로 돌아오되 더 새 사본을 덮지 않는다** · **첫 축출만 크게, 실제 미제공을 말한다**
· **동시 조회·축출·재등록에서 교차가 0이다**.
"""

from __future__ import annotations

import logging
import threading
from typing import List

import pytest

from lnhermes.session_registry import MAX_TRACKED_SESSIONS, SessionRegistry


def test_세션으로_사본을_되찾는다() -> None:
    registry: SessionRegistry[str] = SessionRegistry()
    registry.remember("A", "사본-가")
    registry.remember("B", "사본-나")

    assert registry.resolve_exact("A") == "사본-가"
    assert registry.resolve_exact("B") == "사본-나"


def test_모르는_세션은_다른_사본으로_떨어지지_않는다() -> None:
    registry: SessionRegistry[str] = SessionRegistry()
    registry.remember("A", "사본-가")
    registry.remember("B", "사본-나")

    assert registry.resolve_exact("처음보는세션") is None
    assert registry.resolve_exact(None) is None
    with registry.hold_exact("처음보는세션") as live:
        assert live is None


def test_최근_사본은_식별_없는_문만_준다() -> None:
    registry: SessionRegistry[str] = SessionRegistry()
    assert registry.resolve_latest() is None

    registry.remember("A", "사본-가")
    registry.remember("B", "사본-나")
    assert registry.resolve_latest() == "사본-나"

    # 같은 세션의 새 등록은 그 세션을 가장 최근으로 옮긴다.
    registry.remember("A", "사본-가2")
    assert registry.resolve_latest() == "사본-가2"


def test_식별_없는_등록은_거절된다(caplog: pytest.LogCaptureFixture) -> None:
    registry: SessionRegistry[str] = SessionRegistry()

    with caplog.at_level(logging.ERROR, logger="lnhermes.session_registry"):
        assert registry.remember(None, "가") is False
        assert registry.remember("", "가") is False

    assert registry.tracked() == 0
    assert "no injection" in caplog.text


def test_상한을_넘으면_오래된_것부터_축출한다() -> None:
    registry: SessionRegistry[str] = SessionRegistry(cap=2)

    registry.remember("A", "가")
    registry.remember("B", "나")
    registry.remember("C", "다")

    assert registry.tracked() == 2
    assert registry.resolve_exact("B") == "나"
    assert registry.resolve_exact("C") == "다"
    assert registry.resolve_exact("A") is None  # 강등 없음


def test_기본_상한은_예순넷이다() -> None:
    """값은 정책이 아니라 방어다 — 그러나 «몇»인지는 계약으로 못 박는다."""
    registry: SessionRegistry[str] = SessionRegistry()
    for index in range(MAX_TRACKED_SESSIONS + 5):
        registry.remember(f"S{index}", f"사본{index}")

    assert MAX_TRACKED_SESSIONS == 64
    assert registry.tracked() == MAX_TRACKED_SESSIONS


def test_사용_중인_칸은_축출되지_않는다() -> None:
    registry: SessionRegistry[str] = SessionRegistry(cap=2)
    registry.remember("A", "가")
    registry.remember("B", "나")

    with registry.hold_exact("A") as held:
        assert registry.remember("C", "다") is True
        assert registry.resolve_exact("A") == "가"
        assert registry.resolve_exact("B") is None  # 보호되지 않은 다음 칸이 나갔다
        assert held == "가"


def test_보호되지_않은_칸이_없으면_새_등록을_거절한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry: SessionRegistry[str] = SessionRegistry(cap=2)
    registry.remember("A", "가")
    registry.remember("B", "나")

    with registry.hold_exact("A"), registry.hold_exact("B"):
        with caplog.at_level(logging.ERROR, logger="lnhermes.session_registry"):
            assert registry.remember("C", "다") is False
        assert registry.resolve_exact("C") is None
        assert registry.resolve_exact("A") == "가"
        assert registry.resolve_exact("B") == "나"

    assert "could not be entered" in caplog.text
    # 보호가 풀리면 같은 등록이 선다.
    assert registry.remember("C", "다") is True
    assert registry.resolve_exact("C") == "다"


def test_쥔_참조는_표가_바뀌어도_그대로다() -> None:
    registry: SessionRegistry[str] = SessionRegistry(cap=1)
    registry.remember("A", "가")

    with registry.hold_exact("A") as held:
        registry.remember("A", "가-새사본")  # 같은 세션의 갈아 끼움
        assert held == "가"
        assert registry.resolve_exact("A") == "가-새사본"
    # 보호는 잡은 칸(옛 칸)에서 풀렸다 — 새 칸은 보호되지 않아 축출될 수 있다.
    assert registry.remember("B", "나") is True
    assert registry.resolve_exact("A") is None


def test_축출된_사본은_제_식별로_돌아온다() -> None:
    registry: SessionRegistry[str] = SessionRegistry(cap=2)
    registry.remember("A", "가")
    registry.remember("B", "나")
    registry.remember("C", "다")  # A 축출
    assert registry.resolve_exact("A") is None

    assert registry.reclaim("A", "가") is True
    assert registry.resolve_exact("A") == "가"
    assert registry.resolve_exact("B") is None  # 자리를 내준 것은 가장 오래된 B
    # 이미 서 있으면 아무것도 안 바뀐다.
    assert registry.reclaim("A", "가") is True
    assert registry.tracked() == 2


def test_재등록은_더_새_사본을_덮지_않는다() -> None:
    registry: SessionRegistry[str] = SessionRegistry()
    registry.remember("A", "옛사본")
    registry.remember("A", "새사본")

    assert registry.reclaim("A", "옛사본") is False
    assert registry.resolve_exact("A") == "새사본"
    assert registry.reclaim(None, "옛사본") is False


def test_첫_축출만_크게_실제_미제공을_말한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry: SessionRegistry[str] = SessionRegistry(cap=1)
    registry.remember("A", "가")

    with caplog.at_level(logging.WARNING, logger="lnhermes.session_registry"):
        registry.remember("B", "나")
        registry.remember("C", "다")

    warnings = [
        record for record in caplog.records if record.levelno >= logging.WARNING
    ]
    assert len(warnings) == 1
    said = warnings[0].getMessage()
    assert "no injection, surface tools or reminders" in said
    assert "never served from another session's instance" in said
    assert "singleton" not in said


def test_동시_조회_축출_재등록에서_교차가_0이다() -> None:
    """스레드 여럿이 제 세션만 조회·보호·재등록하고, 한 스레드가 계속 새 세션으로
    축출을 민다 — 어느 조회도 남의 사본을 받지 않는다."""
    registry: SessionRegistry[str] = SessionRegistry(cap=8)
    owners = [f"S{index}" for index in range(8)]
    for owner in owners:
        registry.remember(owner, f"사본-{owner}")
    crossed: List[str] = []
    stop = threading.Event()

    def own(owner: str) -> None:
        mine = f"사본-{owner}"
        for _ in range(2000):
            with registry.hold_exact(owner) as live:
                if live is not None and live != mine:
                    crossed.append(f"{owner}<-{live}")
                if live is None:
                    registry.reclaim(owner, mine)
            other = registry.resolve_exact(owner)
            if other is not None and other != mine:
                crossed.append(f"{owner}<-{other}")

    def churn() -> None:
        index = 0
        while not stop.is_set():
            registry.remember(f"N{index}", f"사본-N{index}")
            index += 1

    pusher = threading.Thread(target=churn)
    pusher.start()
    workers = [threading.Thread(target=own, args=(o,)) for o in owners]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    stop.set()
    pusher.join()

    assert crossed == []
    assert registry.tracked() <= 8
