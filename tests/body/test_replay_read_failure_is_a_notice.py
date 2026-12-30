"""리뷰 증거 — 복구 재생 중 노드 하나의 현행 읽기가 실패하면 고지로 답한다.

색인이 복구돼 재생할 때 ``items_touched_after`` 와 ``absorb`` 의 실패는 이미 ``NOTICE_INDEX_CATCHUP_FAILED`` 였지만, 그 사이에서
노드마다 현행을 읽는 걸음은 보호되지 않아 sqlite 읽기 오류가 표면 호출자까지 그대로 올라갔다. 이제 그 걸음의 실패도
``read`` 걸음의 고지이고, 복구는 끝난 것으로 적히지 않아 다음 진입이 다시 재생한다.
"""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from test_index_catchup_replay import _stage

from lncontext.interface_text import NOTICE_INDEX_CATCHUP_FAILED


def test_a_failed_current_read_in_the_replay_is_a_read_notice(monkeypatch: pytest.MonkeyPatch) -> None:
    stage, corpus, catchup, numbers = _stage()
    try:
        items = stage.write.ctx.items()
        real_current = items.current

        def failing_current(item_no: int) -> Any:
            raise sqlite3.OperationalError("disk I/O error (injected)")

        monkeypatch.setattr(items, "current", failing_current)
        corpus.recovery = 3
        notices = catchup.catch_up()
        assert [one.kind for one in notices] == [NOTICE_INDEX_CATCHUP_FAILED]
        error = notices[0].values["index_catchup_error"]
        assert error["stage"] == "read" and "disk I/O error" in error["message"]
        assert corpus.absorbed == [] and corpus.finished == [], "the recovery is not marked finished"
        monkeypatch.setattr(items, "current", real_current)
        assert catchup.catch_up() == ()  # the next entry replays it
        assert set(numbers) <= set(corpus.absorbed[0]) and corpus.finished == [3]
    finally:
        stage.close()
