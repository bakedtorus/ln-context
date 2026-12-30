"""RecencyView — 최근활동 창구, 저장소 전체의 시각 축.

전 항목의 판 열과 이행 사건 열을 **시각 역순**으로 병합해 요청된 시각
구간의 최근 N줄을 답한다(구간을 안 주면 전 구간). 번호를 모르는 자의 문이 둘이 되는데 축이 다르다 — recall은 **뜻**으로 찾고
 이 문은 **시각**으로 찾는다. 세션을 다시 여는 행위자가 «마지막에 무엇이
움직였는가»에 닿는 자리다.

★**행은 선 사슬로 묶인다**: 납작한 시간순 목록은 받은 쪽에 번호만 주고 자리를 주지 않아, 그 번호를
하나씩 읽는 것이 다음 걸음이 된다. 묶음의 머리가 컨셉과 설계를 말하고, 읽기는 거기서 시작한다.

★**본문을 싣지 않는다**: 행이 나르는 것은 시각·번호·요지·사건의 문면 넷뿐이다.
내용이 필요하면 번호를 얻었으니 핀포인트로 가고, 한 항목의 구조가 필요하면
이력열람으로 간다 — 이 문은 그 두 문의 **입구**이지 그 문들의 대역이 아니다.

★**축이 검색 가능성이 아니라 시각이다**: 삭제 판·재분류 판·물러난 항목의 판도
행으로 선다. 검색 가능 현행만 보는 창구와 갈리는 자리가 여기이고, 그래서 이
문은 «색인에서 빠진 것»이 마지막으로 움직인 사실도 답한다.

★**판정을 두 자리에 두지 않는다**: 사건의 문면과 결함 관측(무근거 개정·사유 없는
재분류의 loud error)은 :mod:`~lncontext.body.revision_events` 한 벌의 것이고, 이
창구는 그 한 벌을 부를 뿐 따로 판정하지 않는다.

★**수명 장부와 무관하다**(§모듈 read_surface): 본문을 안 내보내므로 «이번 수명에
이미 줬는가»를 물을 것도 적을 것도 없다 — 번호로 여는 문들과 같은 결이다.

★**커밋하지 않는다·쓰지 않는다** — 조회만 한다.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.changelog_groups import PlaceReading, grouped_rows
from lncontext.body.history_event import MIGRATION, HistoryEvent
from lncontext.body.item_revision import ItemRevision
from lncontext.body.recency_report import RecencyReport
from lncontext.body.recency_row import RecencyRow
from lncontext.body.revision_events import revision_event
from lncontext.interface_text import (
    FLAW_NO_REVISION_COLUMN,
    TOOL_GET_CHANGELOG_DURING_PERIOD,
)

logger = logging.getLogger(__name__)

SURFACE = TOOL_GET_CHANGELOG_DURING_PERIOD

# 개수 인자의 자리표 — **코드 상수**다(운용 자리표가 아니다). 필수 env를 하나 더
# 세우면 이 문 하나 때문에 모든 배선이 깨지고, 이 값은 «응답이 얼마나 기냐»의
# 국소 선택이라 저장소마다 달라야 할 이유가 없다. 재론 조건: 실사용이 20줄로
# 모자라거나 100줄이 예산을 깨는 것이 관측되면.
DEFAULT_LIMIT = 20
LIMIT_CEILING = 100


class RecencyView:
    """두 열의 최근을 시각 축으로 병합한다. 문면은 이력의 한 벌이 짓는다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._items = ctx.items()
        self._edges = ctx.edges()
        # 행마다 선 자리 — 묶음의 머리가 된다.
        self._places = PlaceReading(ctx)

    def build(
        self,
        limit: Optional[int] = None,
        after: Optional[float] = None,
        before: Optional[float] = None,
    ) -> RecencyReport:
        """*after*~*before* 구간의 최근 *limit* 줄 — 안 주면 :data:`DEFAULT_LIMIT`.

        범위 밖은 **말없이 깎지 않고 거절**된다: 100을 넘겨 받고 100줄을
        답하면 부르는 쪽은 자기가 준 값으로 답이 왔다고 읽어, 잘린 답이 온전한
        답으로 위장된다. 그 판정은 **선언**이 진다 — 천장이 이
        모듈의 코드 상수라 저장소를 안 봐도 참이고, 그러면 광고와 판정이 한
        선언에서 나온다.

        ★**구간은 ``[after, before)`` 반개구간이다**: 표면이 넘겨
        주는 두 값이 «그 눈금 칸의 시작»과 «그 다음 눈금»이라, 부르는 쪽이 본
        시각이 가리키는 칸은 통째로 들어오고 그다음 칸은 안 들어온다. 안 주면
        그쪽이 열려 무한이고, 둘 다 안 주면 전 구간이라 종전과 같은 답이다.

        **전수를 뜨지 않는다**: 두 열에서 각각 «구간 안의» 최근 *limit* 개만
        뜨면 그 합집합의 상위 *limit* 개가 구간 전체의 상위 *limit* 개와 같다
        (각 열이 자기 안에서 이미 정렬돼 있으므로, 어느 열에서든 *limit* 번째
        보다 오래된 것은 답에 못 든다). 구간을 **질의에 실어** 거르는 이유가
        여기 있다: 최근 *limit* 개를 뜬 뒤 파이썬에서 거르면 구간 안에 있으나 그
        창 밖인 행이 통째로 사라져, 있는 것을 «없다»고 답하게 된다.
        """
        asked = DEFAULT_LIMIT if limit is None else limit
        rows: List[RecencyRow] = [
            *self._revision_rows(asked, after, before),
            *self._migration_rows(asked, after, before),
        ]
        # 오름차순으로 세운 뒤 뒤집는다 — 차례의 규칙이 이력 1단계와 **같은 키**
        # 한 벌이어야 «같은 두 사건의 앞뒤»가 문마다 달라지지 않는다.
        rows.sort(key=RecencyRow.order_key)
        rows.reverse()
        shown = rows[:asked]
        report = RecencyReport(
            rows=shown,
            groups=grouped_rows(shown, self._places.of),
            total_revisions=self._items.revision_total(),
            total_migrations=self._edges.migration_total(),
            limit=asked,
        )
        logger.debug(
            "changelog during period — %d rows of %d revisions and %d "
            "migrations (limit %d, after %s, before %s, shown %s..%s)",
            len(report.rows()),
            report.total_revisions(),
            report.total_migrations(),
            report.limit(),
            after,
            before,
            report.oldest_time_shown(),
            report.newest_time_shown(),
        )
        return report

    # ------------------------------------------------------------------ 내부

    def _revision_rows(
        self,
        limit: int,
        after: Optional[float],
        before: Optional[float],
    ) -> List[RecencyRow]:
        """판의 행 — 요지는 **그 판의 것**이다(그때 무엇이라 적혔나)."""
        return [
            RecencyRow(
                item_no=revision.item_no,
                gist=revision.gist,
                event=revision_event(
                    revision.item_no, revision, self._old_tag(revision)
                ),
            )
            for revision in self._items.recent_revisions(
                limit, after=after, before=before
            )
        ]

    def _old_tag(self, revision: ItemRevision) -> Optional[str]:
        """재분류 판의 옛 태그 — 다른 판에는 물을 것이 없다.

        열 전수를 읽는 창구는 훑으며 들고 가지만 이쪽은 판 하나만 쥐고 있으므로
        저장소에 되묻는다. 답이 같은 값이라 두 창구의 문면이 갈리지 않는다.
        """
        if not revision.is_retag():
            return None
        earlier = self._items.tagged_revision_before(
            revision.item_no, revision.ordinal
        )
        return None if earlier is None else earlier.stage_tag

    def _migration_rows(
        self,
        limit: int,
        after: Optional[float],
        before: Optional[float],
    ) -> List[RecencyRow]:
        """이행의 행 — 요지는 그 항목의 **현행**이다(누구의 사건인가의 식별)."""
        return [
            RecencyRow(
                item_no=migration.child_no,
                gist=self._current_gist(migration.child_no),
                structural_flaw=(
                    None
                    if self._items.head(migration.child_no) is not None
                    else FLAW_NO_REVISION_COLUMN
                ),
                event=HistoryEvent(
                    kind=MIGRATION,
                    at=migration.at,
                    old_parent=migration.old_parent,
                    new_parent=migration.new_parent,
                    ground=migration.ground_pair(),
                    cause=migration.cause,
                    reason=migration.reason,
                ),
            )
            for migration in self._edges.recent_migrations(
                limit, after=after, before=before
            )
        ]

    def _current_gist(self, item_no: int) -> str:
        """식별용 요지 — 삭제 판이 현행이어도 그 판의 요지가 답한다.

        읽는 것은 :meth:`~lncontext.body.item_store.ItemStore.head` 다(현행이
        아니라): 삭제된 항목의 이행 사건도 이 열에 서므로, «현행 없음»을 빈
        요지로 접으면 그 줄이 누구의 것인지가 사라진다.
        """
        head = self._items.head(item_no)
        if head is not None:
            return head.gist
        logger.error(
            "structural violation — node %d of a migration event has no "
            "revision column, so its summary cannot be read",
            item_no,
        )
        # 요지 자리는 **빈 채로** 두고 그 사실은 행의 ``structural_flaw`` 가
        # 값으로 말한다 — 산문을 요지 자리에 넣으면 받는 쪽이
        # 그것을 요지로 읽는다.
        return ""
