"""HardCutoffBudget — 최후 밸브의 **남기는 쪽** 산술 하나.

최신에서 오래된 쪽으로 걸으면서 「이것까지는 남긴다」를 답한다. 목표만큼 담은
뒤부터는 전부 «넘친 옛것»이다.

★**가장 새 것은 무조건 남는다.** 목표가 0이어도 첫 것은 통과시킨다 — 창을 통째로
비우면 그 다음 턴에 이어 붙일 문맥이 없어서, 압축이 성공했는데 대화가 끊긴다.
초과 한 번을 허용하는 것도 같은 이유다(:class:`~lncontext.window.earned_budget.
EarnedBudget` 의 그 규율과 짝). ★**«것»의 단위는 부르는 쪽이 정한다**: 하드컷은
원자(툴콜 그룹)의 토큰 합을 넘기므로, 남는 하나도 원자 하나다.

★**v0.2의 압박(shed_fraction) 계열은 안 옮겼다.** 그것은 「요약으로 바꿔 놓는」
1차 통과를 위한 산술인데, 그 통과의 자리를 0.3에서는 항목 접기가 가져갔다
(:class:`~lncontext.window.filter_item_fold.ItemFoldFilter`).
소비처가 없는 산술을 「나중에 쓸지 몰라」로 남기면 그것이 곧 유령 노브다.
"""

from __future__ import annotations


class HardCutoffBudget:
    """남길 토큰 목표 하나 — 최신부터 담는다."""

    def __init__(self, target: int) -> None:
        self._target = max(0, target)
        self._kept = 0

    def admit(self, tokens: int) -> bool:
        """이것을 남기는가 — 아니면 넘친 옛것으로 떨어뜨리는가.

        허용치 안이면 담고 ``True``. 가장 새 것(아직 아무것도 안 담았을 때)은
        허용치와 무관하게 담는다.
        """
        if self._kept == 0 or self._kept < self._target:
            self._kept += tokens
            return True
        return False
