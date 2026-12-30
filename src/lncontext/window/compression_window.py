"""CompressionWindow — 분할된 창의 배치와 그 일생, 그리고 **재조립 단일 권한**.

분할기가 낳고, 블록이 필터에게 편집되고, 비상 밸브가 통째로 빌려 가고, 마지막에
스스로를 평평한 메시지 열로 되편다. 배치는 전부 사적이다 — 소비처는 행동으로만
말한다.

배치:

| 자리 | 무엇 |
|---|---|
| head | 앞에서 ``protect_first_n`` 개 |
| middle_blocks | 압축 대상 블록들(개수 제한 없음 · 빌 수 있다) |
| protect_pairs | 블록 사이에 낀 보호 구간들(마지막 짝·skill 그룹) |
| tail | 뒤에서 ``protect_last_n`` 개 |

재조립 순서 = ``head + Σ(middle_blocks[i] + protect_pairs[i]) + tail``.

★**블록과 짝의 개수는 «둘·하나»로 고정돼 있지 않다.** 보호 무리는 가운데
여기저기에 여럿 있을 수 있어(앞쪽 skill 그룹 + 뒤쪽 마지막 짝 …), 분할기는
``len(blocks) == len(pairs) + 1`` 의 교대 열을 낸다. 이 배치를 «앞 블록·뒤
블록·짝 하나»로 읽는 코드는 사이의 메시지를 잃거나 순서를 뒤집는다.

★**재조립의 자리는 하나다.** 창을 다시 펴는 코드가 두 군데 있으면 그 둘은
반드시 갈리고, 갈린 쪽이 낸 결과는 「가끔 메시지가 중복된다」로만 드러난다.

★**비상 밸브에게는 통째로 빌려준다**(:meth:`grant_full_context`): 보호구역까지
포함한 평평한 리스트 하나. 보호 컨테이너마다 따로 마스크를 씌우는 대신 배치를
한 번 접어서 넘기고, 그 리스트가 그대로 결과가 된다.

★**포맷터를 쥔다.** 위생 상한이 **원자 경계에서만** 자르기 때문이다
(:mod:`~lncontext.window.message_atom`) — 「이 assistant가 툴콜을 나르나」는
호스트 스키마 지식이고, 그 물음의 자리는 포트 하나뿐이다. 여기서 ``role`` 칸을
직접 열면 포맷터를 둔 이유가 이 한 자리에서 샌다.
"""

from __future__ import annotations

from typing import Iterator, List, Optional, Set, Tuple

from lncontext.window.message_atom import atom_spans
from lncontext.window.message_formatter import MessageFormatter, Msg
from lncontext.window.message_ordinal import is_protected


class CompressionWindow:
    """분할된 배치 + 그 일생 + 재조립."""

    def __init__(
        self,
        head: List[Msg],
        middle_blocks: List[List[Msg]],
        protect_pairs: List[List[Msg]],
        tail: List[Msg],
        formatter: MessageFormatter,
    ) -> None:
        self._formatter = formatter
        self._head = head
        self._middle_blocks = middle_blocks
        self._protect_pairs = protect_pairs
        self._tail = tail
        # 비상 단계의 접힘: 밸브가 통째로 빌려 간 뒤로는 배치가 평평한 리스트
        # 하나로 접히고, 그것이 편집 대상이자 결과가 된다.
        self._collapsed: Optional[List[Msg]] = None

    # ------------------------------------------------------------ 블록 편집

    def compressible_blocks(self) -> Iterator[Tuple[int, List[Msg]]]:
        """압축 대상 블록들을 (자리, 블록)으로."""
        return enumerate(self._middle_blocks)

    def replace_block(self, index: int, messages: List[Msg]) -> None:
        """편집된 블록을 제자리에 되쓴다."""
        self._middle_blocks[index] = messages

    # ------------------------------------------------------------ 보호 구역

    def protected_messages(self) -> List[Msg]:
        """head + tail + 보호 짝 — 늘 보호되는 것 전부."""
        pairs = [msg for pair in self._protect_pairs for msg in pair]
        return [*self._head, *pairs, *self._tail]

    def grant_full_context(self) -> List[Msg]:
        """비상 밸브에게 창 전체를 편집 가능한 평평한 리스트 하나로 빌려준다.

        두 번 불러도 같은 리스트를 준다 — 밸브가 둘이므로(절단·하드컷) 각자
        다른 리스트를 받으면 뒤의 편집이 앞의 편집을 못 본다.
        """
        if self._collapsed is None:
            self._collapsed = [
                *self._head,
                *self._interleaved(),
                *self._tail,
            ]
        return self._collapsed

    # ---------------------------------------------------------------- 관측

    def summary(self) -> str:
        return (
            f"head={len(self._head)}, "
            f"blocks={[len(block) for block in self._middle_blocks]}, "
            f"protect={[len(pair) for pair in self._protect_pairs]}, "
            f"tail={len(self._tail)}"
        )

    # ---------------------------------------------------------------- 출력

    def reassemble(self, hygiene_limit: int) -> List[Msg]:
        """배치를 평평하게 편다 — 위생 상한을 넘으면 **오래된 비보호부터** 깎는다.

        상한은 토큰이 아니라 **메시지 개수**의 마지막 방벽이다: 아주 짧은
        메시지 수천 개는 토큰 예산을 다 지켜도 호스트의 요청 한도를 깬다.
        """
        full = self._full()
        if len(full) <= hygiene_limit:
            return full
        return self._capped(hygiene_limit)

    def _full(self) -> List[Msg]:
        if self._collapsed is not None:
            return list(self._collapsed)
        return [*self._head, *self._interleaved(), *self._tail]

    def _interleaved(self) -> List[Msg]:
        result: List[Msg] = []
        for segment, _protected in self._middle_segments():
            result.extend(segment)
        return result

    def _middle_segments(self) -> Iterator[Tuple[List[Msg], bool]]:
        """가운데를 (구간, 보호인가)의 교대 열로 — 재조립과 판정이 같은 순서다.

        블록과 짝의 개수가 어긋나도(손으로 세운 창) 남는 쪽을 안 버린다 —
        재조립이 조용히 메시지를 잃는 자리를 남기지 않는다.
        """
        count = max(len(self._middle_blocks), len(self._protect_pairs))
        for index in range(count):
            if index < len(self._middle_blocks):
                yield self._middle_blocks[index], False
            if index < len(self._protect_pairs):
                yield self._protect_pairs[index], True

    def _capped(self, hygiene_limit: int) -> List[Msg]:
        """상한을 넘긴 창 — 보호는 전부 남기고 **오래된 비보호 원자부터** 버린다.

        ★뜻: ``head`` · **모든** 보호 짝 · ``tail`` 은 남고, 남는 허용량은 블록
        메시지 중 **최신 쪽부터**(뒤에서부터) 채우되 원 순서는 보존한다. 즉
        버려지는 것은 언제나 가장 오래된 비보호 메시지들이다.

        ★**버리는 단위는 원자다**(:mod:`~lncontext.window.message_atom`): 툴콜
        그룹이 상한 경계에 걸치면 호출만 지고 결과가 남아 **주인 없는 결과**가
        된다. 상한이 무엇을 남길지는 안 따지되 어디서 자를지는 따진다. 원자
        하나가 여러 개를 지우므로 결과가 상한보다 더 작아질 수 있다 — 원자성이
        정확한 개수보다 앞선다.

        ★**근거**: 이 자리는 종전에 «첫 블록의 앞머리만 남긴다»였다 — 보호
        무리가 여럿일 때 첫 짝 말고는 전부 잃었고(배치를 «블록 2·짝 1»로 읽던
        잔재), 남기는 쪽도 **가장 오래된** 앞머리라 하드컷 밸브(:mod:`~lncontext.
        window.filter_hard_cutoff` — 최신부터 담고 넘친 옛것을 버린다)와 방향이
        정반대였다. 같은 창을 두 층이 반대 방향으로 깎으면 「예산은 최신을
        남겼는데 위생 상한이 그것을 도로 버린다」가 된다. 최후 방벽의 철학은
        하나여야 한다: **오래된 비보호부터 진다.**
        """
        full = self._full()
        excess = len(full) - hygiene_limit
        flags = self._protection_flags(full)
        dropped: Set[int] = set()
        for start, stop in self._atom_spans(full):
            if excess <= 0:
                break
            if any(flags[index] for index in range(start, stop)):
                continue  # 원자 안에 보호가 하나라도 있으면 원자 전체가 남는다.
            dropped.update(range(start, stop))
            excess -= stop - start
        return [msg for index, msg in enumerate(full) if index not in dropped]

    def _atom_spans(self, full: List[Msg]) -> List[Tuple[int, int]]:
        """평평한 열의 원자 경계 — 스키마는 포맷터가 답한다."""
        return atom_spans(
            [
                (
                    self._formatter.role(msg),
                    self._formatter.has_tool_calls(msg),
                )
                for msg in full
            ]
        )

    def _protection_flags(self, full: List[Msg]) -> List[bool]:
        """평평한 열의 각 자리가 보호인가 — 배치가 살아 있으면 배치가 답한다.

        접힌 뒤에는 밸브가 그 리스트를 제자리에서 편집해 길이·자리가 이미
        달라졌으므로, 위치로 자른 좌표는 낡는다. 그때는 메시지에 찍힌 보호
        표식(:func:`~lncontext.window.message_ordinal.is_protected` — 사본
        교체에도 물려받는 칸)이 유일하게 안 낡는 답이다.
        """
        if self._collapsed is not None:
            return [is_protected(msg) for msg in full]
        flags: List[bool] = [True] * len(self._head)
        for segment, protected in self._middle_segments():
            flags.extend([protected] * len(segment))
        flags.extend([True] * len(self._tail))
        return flags
