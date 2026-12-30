"""IndexMaintenance — 배경 스레드가 미는 유지보수 방아쇠.

판 세우기와 재구축은 **쓰기 폼 안이 아니라 서버의 배경 스레드**에서 돈다. 등록 한
건의 op이 색인 재학습을 기다리면 그 한 건의 지연이 색인 규모의 함수가 되고, 그
사실은 어느 표면에도 안 실린다. 그래서 그 둘을 이 방아쇠 하나로 모으고, 배경
스레드가 **편입 뒤와 기동 화해 뒤에** 이 문을 두드린다.

순서는 재구축 → 학습이다: 재구축이 죽은 행을 실제로 걷어내므로 그 뒤의 살아 있는
행 수가 학습이 볼 참값이고, 반대로 두면 곧 버려질 행까지 세어 중심을 짓는다.

★**여기서 죽지 않는다**: 유지보수가 실패해도 색인은 그
전의 판으로 계속 답한다 — 그래서 예외를 배경 스레드로 올려 그 스레드를 죽이는
대신, 크게 로그하고 **무슨 일이 있었나를 문장으로** 돌려준다. 조용한 성공으로
접지는 않는다.
"""

from __future__ import annotations

import logging
from typing import Callable, List, Tuple

from lnsealedrecord.disk_region_index import DiskRegionIndex

logger = logging.getLogger(__name__)


class IndexMaintenance:
    """색인 하나의 유지보수 — 조건을 보고 재구축·학습을 돌린다."""

    def __init__(self, index: DiskRegionIndex) -> None:
        self._index = index

    def consider(self) -> Tuple[str, ...]:
        """조건을 보고 할 일을 한다 — **한 일**을 문장으로 돌려준다.

        아무 조건도 안 서면 빈 열이다(정상 경로는 조용하다 — 매번 «할 일 없음»을
        내면 그것이 곧 현황 소음이 된다).
        """
        done: List[str] = []
        self._attempt(done, "rebuild", self._rebuild)
        self._attempt(done, "routing epoch training", self._train)
        return tuple(done)

    # ------------------------------------------------------------------ 내부

    def _rebuild(self) -> str:
        if not self._index.wants_rebuild():
            return ""
        if not self._index.rebuild():
            return ""
        total, live = self._index.row_totals()
        return f"index rebuild — {live} live rows (of {total})"

    def _train(self) -> str:
        if not self._index.wants_training():
            return ""
        if not self._index.train():
            return (
                "routing epoch contention — another process built it first"
            )
        return f"routing epoch {self._index.epoch_number()} committed"

    @staticmethod
    def _attempt(
        done: List[str], what: str, run: Callable[[], str]
    ) -> None:
        """한 가지를 해 본다 — 실패는 크게 말하고 문장으로 남긴다."""
        try:
            said = run()
        except Exception as failure:
            reason = f"{type(failure).__name__}: {failure}"
            logger.exception(
                "index maintenance failed — %s (%s: %s). "
                "Inspect the current pair and recovery state before retrying",
                what,
                type(failure).__name__,
                failure,
            )
            done.append(f"{what} failed — {reason}")
            return
        if said:
            logger.info("index maintenance — %s", said)
            done.append(said)
