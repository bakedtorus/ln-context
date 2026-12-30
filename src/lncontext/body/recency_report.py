"""RecencyReport — 최근활동 한 판의 응답 (의 시각 축 창구).

담긴 행과, 저장소가 든 사건의 총수와, 경계의 값들을 함께 나른다. 총수가 함께 있어야
«실은 것이 전부가 아니다»가 응답 안에서 말해진다 — 최근 N만 답하는 문에서 그 계수가
빠지면 조용한 잘림이 된다.

★**0건은 침묵이 아니라 경계의 값이다**: 사건이 하나도 없는 저장소는 «판 0건·
이행 0건»이라고 답한다. 빈 목록만 돌려주면 «아직 아무 일도 없었다»와 «상한이 0이라
못 실었다»가 같은 답이 된다.

★**답한 구간의 양끝도 경계의 값이다**: 물은 구간은 부르는 쪽이 이미
알지만, ``row_max`` 에 잘리면 답한 구간이 그보다 좁아진다 — 그 사실은 여기서만
나온다. 값은 저장의 꼴(epoch 초)로 서고, 표면의 꼴(ISO 8601)로 옮기는 것은 wire의
몫이다 — 이 층은 정렬·비교가 도는 꼴을 쥔다.

★**«전량인가»는 «물은 것을 다 실었는가»다**: 저장소의 사건 총수와
견주면 구간을 준 요청은 그 구간을 남김없이 답해도 언제나 거짓이 되어, 잘림의
표시로 쓸 수 없고 다음 문 안내가 늘 따라붙는다. 판정은 **개수 상한에 걸렸는가**
하나이고, 구간이 없을 때의 답은 종전과 같다(상한에 안 걸렸으면 그것이 전량이다).
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from lncontext.body.changelog_groups import ChangelogGroup
from lncontext.body.recency_row import RecencyRow
from lncontext.interface_text import TOOL_GET_CHANGELOG_OF_NODE


class RecencyReport:
    """시각 역순의 행들 + 저장소가 든 사건의 총수 + 경계의 진술."""

    def __init__(
        self,
        rows: Sequence[RecencyRow],
        total_revisions: int,
        total_migrations: int,
        limit: int,
        groups: Sequence[ChangelogGroup] = (),
    ) -> None:
        self._rows: Tuple[RecencyRow, ...] = tuple(rows)
        self._groups: Tuple[ChangelogGroup, ...] = tuple(groups)
        self._total_revisions = total_revisions
        self._total_migrations = total_migrations
        self._limit = limit

    def rows(self) -> Tuple[RecencyRow, ...]:
        """실린 행 전량 — 최근순(시각 역순)."""
        return self._rows

    def groups(self) -> Tuple[ChangelogGroup, ...]:
        """행들을 선 사슬로 묶은 것 — 행 전량이 어느 묶음 하나에 한 번씩 선다."""
        return self._groups

    def is_empty(self) -> bool:
        """행이 0인가.

        구간을 안 물었으면 «저장소에 사건이 하나도 없다»와 같은 말이고, 구간을
        물었으면 «그 구간에 선 사건이 없다»다 — 저장소가 든 총수는
        :meth:`total_events` 가 따로 답하므로 두 사실이 안 섞인다.
        """
        return not self._rows

    def newest_time_shown(self) -> Optional[float]:
        """실제로 답한 행 중 **가장 나중**의 시각 — 0건이면 ``None``.

        요청 인자의 반향이 아니다: 상한을 안 주고 물어도 이 값이
        서고, 그 값은 «저장소의 마지막 움직임이 언제였나»를 말한다.
        """
        return None if not self._rows else max(row.at() for row in self._rows)

    def oldest_time_shown(self) -> Optional[float]:
        """실제로 답한 행 중 **가장 이른** 시각 — 0건이면 ``None``.

        ★**물은 구간이 아니라 답한 구간이다**: ``row_max`` 에 잘리면
        답한 구간이 물은 구간보다 좁아지는데, 그 사실은 부르는 쪽이 달리 알
        길이 없다 — 잘렸다는 것만으로는 «어디까지 답했나»가 안 나온다.
        """
        return None if not self._rows else min(row.at() for row in self._rows)

    def limit(self) -> int:
        """이번 요청이 쓴 상한 — 기본값이었는지 준 값이었는지와 무관한 실효값."""
        return self._limit

    def total_revisions(self) -> int:
        """저장소가 든 판의 총수."""
        return self._total_revisions

    def total_migrations(self) -> int:
        """저장소가 든 이행 사건의 총수."""
        return self._total_migrations

    def total_events(self) -> int:
        """두 열을 합친 사건의 총수 — «실은 것이 전부인가»의 대조군."""
        return self._total_revisions + self._total_migrations

    def carries_all(self) -> bool:
        """**물은 것을 다 실었는가** — 눈금은 개수 상한 하나다.

        상한에 안 걸렸다는 것은 더 실을 것이 없어서 멈췄다는 뜻이다: 창구는 두
        열에서 «구간 안의 최근 상한개»씩 떠 합치므로, 답이 상한보다 짧으면 그
        구간에 그것이 전부다. 저장소의 총수와 견주지 않는 이유는 모듈 도크의 그
        항이다 — 구간을 준 요청이 언제나 거짓이 되면 이 칸이 잘림을 말할 수 없다.
        """
        return len(self._rows) < self._limit

    def boundary(self) -> Dict[str, Any]:
        """어디까지 봤나의 **값들** — 정상 응답에도 0건에도 선다.

        계수가 응답 밖으로 나가면 «몇 줄 받았나»만 남고 «그 뒤에 얼마나 있나»가
        사라진다. ``is_everything_flag`` 가 거짓일 때만 다음 문이 실린다 — 전량을
        받은 자리에 «더 보려면»을 붙이면 그 줄이 나르는 정보가 0이다.
        """
        boundary: Dict[str, Any] = {
            "row_count": len(self._rows),
            "revision_count": self._total_revisions,
            "migration_count": self._total_migrations,
            "limit": self._limit,
            "is_everything_flag": self.carries_all(),
        }
        if not self.carries_all():
            boundary["next_tool"] = TOOL_GET_CHANGELOG_OF_NODE
        return boundary
