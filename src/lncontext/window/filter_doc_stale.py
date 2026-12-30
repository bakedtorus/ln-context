"""DocStaleFilter — T3(문서 조작)은 **경로별 최신본만** 남긴다.

같은 ``.md`` 를 다섯 번 읽고 고친 창에는 그 문서의 다섯 판이 들어 있는데, 그중
현재를 말하는 것은 마지막 하나뿐이다. 나머지는 이미 틀린 내용이라 남겨 둘수록
모델이 낡은 판을 근거로 삼는다.

★**예산 밖이다.** 압박이 있든 없든 접는다 — 낡은 판은 «자리를 아껴서» 지우는
것이 아니라 **틀렸기 때문에** 지우는 것이다. 예산에 매달면 압박이 없는 판에서
틀린 내용이 창에 남는다.

★**op 범위가 툴콜 접기와 다르다**: 여기는 ``patch`` 를 **포함**한다. 문서의
어느 부분을 고쳤든 그 뒤에 그 문서를 또 만졌다면 이 판은 현재가 아니다(툴콜
접기는 반대로 patch를 뺀다 — 정책이 다르고, 그래서 표는 넓게 짓고 질의를
좁힌다).

★**lazy view 규율**: 지울 것을 **먼저 다 모은 뒤** 편집한다. 순회하면서 지우면
지운 만큼 뒤가 앞으로 당겨져 한 칸씩 건너뛴다.
"""

from __future__ import annotations

import logging

from lncontext.window.block_axes import BlockAxes
from lncontext.window.block_axis_filter import BlockAxisFilter
from lncontext.window.compression_tier import TIER_DOC
from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.matched_message import MatchedMessage

logger = logging.getLogger(__name__)


class DocStaleFilter(BlockAxisFilter):
    """경로에 더 나중의 조작이 있는 T3 메시지를 걷는다(예산 밖)."""

    @property
    def name(self) -> str:
        return "doc_stale"

    def _run(self, axes: BlockAxes) -> None:
        splicer = axes.splicer()
        recency = axes.recency()
        stale = [
            matched
            for matched in axes.view().each()
            if self._is_stale(matched, recency)
        ]
        pruned = 0
        for matched in stale:
            if splicer.splice(
                [matched],
                by=self.name,
                reason="stale_doc",
                budget_gated=False,
            ):
                pruned += 1
        if pruned:
            logger.info("doc stale — dropped %d stale T3 messages", pruned)

    @staticmethod
    def _is_stale(
        matched: MatchedMessage, recency: FileRecencyTable
    ) -> bool:
        """겨눈 경로 중 **하나라도** 더 나중 조작에 밀렸으면 낡았다.

        전부(all)가 아니라 하나라도(any)인 이유: 한 메시지가 여러 문서를 만졌고
        그중 하나가 갱신됐다면 이 메시지의 내용은 이미 부분적으로 틀렸다.
        """
        if not matched.is_tier(TIER_DOC) or matched.is_protected():
            return False
        return any(
            recency.is_superseded(matched.ordinal(), path)
            for path in matched.file_paths()
        )
