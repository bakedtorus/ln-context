"""MessageSplicer — 창을 줄이는 **유일한 편집 권한**.

압축의 쓰기 축이다. 필터는 «무엇을» 접을지 고르고, 접는 행위 자체는 전부 이
한 자리를 지난다. 그래서 세 가지가 한곳에 모인다:

1. **예산 차감** — 편집이 번 토큰이 그 자리에서 목표에서 깎인다.
2. **원자성** — 대상 중 하나라도 창에 없으면 아무것도 안 하고 돌아온다(반쪽
   편집이 없다).
3. **기록** — 성공한 편집마다 대장에 한 줄(:class:`~lncontext.window.
   splice_manifest.SpliceManifest`).

이 셋이 흩어지면 각각 다른 방식으로 조용히 진다: 예산은 세는 곳과 쓰는 곳이
갈리고, 원자성은 예산이 중간에 닫힐 때 반쪽을 남기며, 기록은 우회한 편집만큼
비어서 «아무 일도 없었던 것»처럼 보인다.

★**리스트를 제자리에서 고친다**: 새 리스트를 만들어 돌려주지 않고 빌린 리스트를
직접 편집한다. 그래야 창의 다른 자리(:class:`~lncontext.window.
compression_window.CompressionWindow` 의 블록)가 같은 객체를 계속 보고, 다음
필터가 앞 필터의 결과 위에서 일한다.

★**예산 문을 건너뛰는 자리가 있다**(``budget_gated=False``): 항목 접기와 문서
stale 이다. 접히는 구간은 이미 항목이 대신 기억하고 낡은 판은 **틀렸기 때문에**
지우는 것이라, 둘 다 압박과 무관하게 안전하다. 건너뛰는 것은 **문**뿐이고 벌이와
기록은 그대로다 — 접어서 번 토큰은 예산에 똑같이 들어간다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence

from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.splice_manifest import SpliceManifest
from lncontext.window.splice_record import (
    ACTION_PRUNED,
    ACTION_REPLACED,
    SpliceRecord,
)
from lncontext.window.token_count import count_message_tokens

logger = logging.getLogger(__name__)


class MessageSplicer:
    """빌린 메시지 리스트 하나의 편집 권한 — 예산·원자성·기록이 여기 있다."""

    def __init__(
        self,
        region: List[Msg],
        budget: Optional[EarnedBudget],
        manifest: SpliceManifest,
        formatter: MessageFormatter,
    ) -> None:
        self._region = region
        self._budget = budget
        self._manifest = manifest
        self._formatter = formatter

    # ---------------------------------------------------------------- 읽기

    def view(self) -> List[MatchedMessage]:
        """지금 이 구간의 겉면 목록 — 편집 대상을 고르는 재료."""
        return [
            MatchedMessage(msg, self._formatter)
            for msg in self._region
            if isinstance(msg, dict)
        ]

    def budget_open(self) -> bool:
        """예산이 아직 열려 있는가 — 예산이 없으면 언제나 열려 있다."""
        return self._budget is None or self._budget.needs_more()

    def estimate(self, target: MatchedMessage) -> int:
        """대상 하나의 토큰 추정(계수의 자리는 하나다)."""
        return target.token_count()

    # ---------------------------------------------------------------- 편집

    def splice(
        self,
        remove: Sequence[MatchedMessage],
        insert: Sequence[Msg] = (),
        *,
        by: str,
        reason: str,
        budget_gated: bool = True,
    ) -> bool:
        """대상들을 걷어내고 첫 자리에 대체물을 끼운다 — 한 거래로.

        돌려주는 값은 「실제로 편집했는가」다. 예산이 닫혔거나 대상 중 하나가
        이미 창에 없으면 **아무것도 안 하고** ``False`` — 부분 성공이 없다.

        *insert* 가 여럿이어도 전부 **첫 절단 자리**에 들어간다. 흩어진 대상을
        지우고 마커 하나를 남기는 경우(항목 접기)가 그 모양이라, 구간이
        갈라져 있어도 마커는 맨 앞 한 자리에만 선다.
        """
        if not remove:
            return False
        if budget_gated and not self.budget_open():
            return False

        indexes = self._indexes_of(remove)
        if indexes is None:
            return False

        removed_tokens = sum(self.estimate(target) for target in remove)
        inserted_tokens = sum(count_message_tokens(msg) for msg in insert)
        credit = max(0, removed_tokens - inserted_tokens)
        first = min(indexes)

        for index in sorted(set(indexes), reverse=True):
            del self._region[index]
        self._region[first:first] = list(insert)

        if self._budget is not None:
            self._budget.earn(credit)
        self._manifest.add(
            SpliceRecord(
                by=by,
                reason=reason,
                action=ACTION_REPLACED if insert else ACTION_PRUNED,
                ordinals=tuple(target.ordinal() for target in remove),
                credit=credit,
            )
        )
        logger.debug(
            "splice — %s/%s: removed %d, inserted %d, credit %d tokens",
            by, reason, len(remove), len(insert), credit,
        )
        return True

    # ---------------------------------------------------------------- 내부

    def _indexes_of(
        self, targets: Sequence[MatchedMessage]
    ) -> Optional[List[int]]:
        """대상들의 현재 위치 — 하나라도 못 찾으면 ``None``(거래 전체 무효)."""
        indexes: List[int] = []
        for target in targets:
            index = self._index_of(target)
            if index is None:
                logger.debug(
                    "splice target is no longer in the window — the whole "
                    "transaction is rolled back"
                )
                return None
            indexes.append(index)
        return indexes

    def _index_of(self, target: MatchedMessage) -> Optional[int]:
        for index, msg in enumerate(self._region):
            if target.is_outer(msg):
                return index
        return None
