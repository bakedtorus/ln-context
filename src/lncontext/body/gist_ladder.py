"""GistLadder — 요지 사다리는 **구조의 계산 뷰**다.

사다리는 부를 때마다 검색 가능 현행의 {번호 · 요지 · 현재 부모 · 출생 순}에서
유도된다 — **저장도 임베딩도 재편입도 없다**(매듭 설계가 색인 참여를
은퇴시켰다: 값은 벡터가 아니라 구조에 있었다). 그래서 신선도는 지켜야 할 규율이
아니라 **계산의 성질**이다: 재료가 그 순간의 현행이므로 사다리는 낡을 수가 없다.

★**색인·축어·수명 장부·제시 집합 어디에도 등장하지 않는다**. 이 모듈이
내주는 것은 값뿐이고, 그 값을 어디에 쓸지는 소비처의 몫이다(응답 조립의 묶음 축 ·
압축기의 묶음 단위 · 조망) — **지금은 아무 소비처도 배선돼 있지 않다.**

층의 구성:

- **층 1** = «같은 부모의 형제 요지 묶음» — 부모 요지를 머리로 구성원 요지들을
  **출생 순**으로 자가 차기 직전까지 담는 탐욕이다.
- 더 위는 «아래 층 노드들을 부모의 출생 순으로 같은 탐욕으로 접고», 한 층의
  노드가 하나로 줄면 사다리가 끝난다.

★**묶음 자(尺)는 색인의 창을 계승한다**(:data:`INDEX_WINDOW`): 이 수는 여기서
임베딩 조건으로 쓰이지 않는다(노드는 임베드되지 않는다) — 한 묶음이 «한 번에 읽는
크기»의 눈금으로 쓰인다. 값을 새로 세우지 않고 물려받는 이유는 눈금이 둘이 되면
둘 중 하나가 조용히 낡기 때문이다.

★**가르기가 없다**: 원자인 요지가 길이 상한을 가진 유계라 탐욕이 자를 항상
지킨다. 생성 산문을 괴롭힌 이분과 깊이 상한의 문제가 여기서는 성립할 자리가
없다.

★**구성원이 하나뿐인 묶음은 노드를 낳지 않는다**(전 층): 그 문면은 이미 원자
그대로라 노드가 더하는 정보가 0이다. 위층에서 «아래 노드 하나만 든 묶음»도
그 아래 노드의 문면과 글자까지 같아 마찬가지다.

★**그래서 사다리는 반드시 끝난다**: 한 층의 노드 수는 아래 층보다 **엄격히
작다**. 묶음이 둘 이상을 들면 그 수만큼 줄고, 전부 하나씩만 들면 그 층은 **비어**
사다리가 거기서 끝난다. 종료는 규율이 아니라 위 한 규칙에서 나오는 성질이다.

★**조립기는 순수 함수다**: :class:`GistLadder` 는 저장소도 시계도 임베더도 안
본다. 같은 원자이면 같은 노드·같은 식별자가 나오는 것이 이 객체의 전부다. 재료를
읽는 자리는 :func:`ladder_members` 하나이고, 그 둘의 합성이 곧 «부를 때마다 서는»
계산 뷰다.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.ladder_member import LadderMember
from lncontext.body.ladder_node import LadderNode
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.search.document_chunking import INDEX_WINDOW

logger = logging.getLogger(__name__)

# 노드 문면의 줄 구분 — 문면이 곧 그 노드의 정체성이라 이 한 글자도 그 일부다.
_LINE = "\n"

# 부모 자리에 요지가 없는 두 경우의 **묶음 이름**. 인터페이스 문면이 아니라 이
# 계산 뷰의 그룹 키라 여기 산다 — 응답의 부모 칸은 요지를 비우고
# 상태를 값으로 답하고, 이 자리는 «같은 부모 아래»를 판별할 이름이 필요하다.
ROOT_PARENT_HEAD = "project root"
DELETED_PARENT_HEAD = "deleted parent"


class GistLadder:
    """검색 가능 현행의 원자들 → 사다리 노드 전량(층 1부터 꼭대기까지)."""

    def __init__(self, window: int = INDEX_WINDOW) -> None:
        """*window* 는 **묶음의 자**이고, 그 눈금은 색인의 창을 계승한다.

        수치를 여기서 새로 세우지 않는다(:data:`INDEX_WINDOW`) — 노드는
        임베드되지 않으므로 이 수는 임베딩 조건이 아니라 «한 묶음이 한 번에 읽는
        크기»의 눈금이고, 눈금이 두 벌이 되면 한쪽이 조용히 낡는다.
        """
        if window < 1:
            raise ValueError(
                f"the ladder window has to be 1 or more: {window}"
            )
        self._window = window

    def assemble(
        self, members: Sequence[LadderMember]
    ) -> Tuple[LadderNode, ...]:
        """원자들 → 노드 전량(층 오름차순 · 층 안에서는 첫 번호 오름차순).

        *members* 의 차례는 **출생 순**을 뜻한다(번호가 단조 발급이라 번호순이
        곧 출생 순). 부르는 쪽이 정렬을 잊어도 같은 답이 나오게 여기서
        한 번 더 세운다 — 조립이 결정론이라는 것이 이 층의 계약이다.
        """
        ordered = sorted(members, key=lambda one: one.item_no)
        nodes: List[LadderNode] = []
        level = 1
        current = self._first_level(ordered)
        while current:
            nodes.extend(current)
            if len(current) <= 1:
                break  # 한 층의 노드가 하나로 줄면 사다리가 끝난다.
            level += 1
            current = self._folded(current, level)
        logger.debug(
            "gist ladder — %d atoms -> %d nodes (top level %d)",
            len(ordered),
            len(nodes),
            nodes[-1].level if nodes else 0,
        )
        return tuple(nodes)

    # ------------------------------------------------------------------ 내부

    def _first_level(
        self, members: Sequence[LadderMember]
    ) -> Tuple[LadderNode, ...]:
        """층 1 — 같은 부모의 형제들을 부모 요지 머리 아래 탐욕으로 담는다."""
        buckets: Dict[Optional[int], List[LadderMember]] = {}
        heads: Dict[Optional[int], str] = {}
        for member in members:
            buckets.setdefault(member.parent_no, []).append(member)
            heads.setdefault(member.parent_no, member.parent_gist)
        nodes: List[LadderNode] = []
        for parent in sorted(buckets, key=_parent_order):
            head = heads[parent]
            for group in self._packed(
                [one.line() for one in buckets[parent]], len(head)
            ):
                if len(group) < 2:
                    continue  # 하나짜리 묶음의 문면은 그 원자 한 줄 그대로다.
                lines = [buckets[parent][index].line() for index in group]
                covered = tuple(
                    buckets[parent][index].item_no for index in group
                )
                text = _LINE.join([head, *lines] if head else lines)
                nodes.append(LadderNode.of(1, text, covered))
        return _distinct(tuple(nodes))

    def _folded(
        self, lower: Sequence[LadderNode], level: int
    ) -> Tuple[LadderNode, ...]:
        """위 층 하나 — 아래 층 노드들을 같은 탐욕으로 접는다.

        차례는 아래 층 그대로다(층 1이 부모의 출생 순으로 났고, 그 뒤 층은
        아래 층의 차례를 물려받는다 — «부모의 출생 순»이 위로 전파된다).
        """
        nodes: List[LadderNode] = []
        for group in self._packed([one.text for one in lower], 0):
            if len(group) < 2:
                continue  # 아래 노드 하나짜리 묶음은 그 노드와 글자까지 같다.
            text = _LINE.join(lower[index].text for index in group)
            covered = tuple(
                item_no for index in group for item_no in lower[index].covered
            )
            nodes.append(LadderNode.of(level, text, covered))
        return _distinct(tuple(nodes))

    def _packed(self, texts: Sequence[str], head: int) -> List[List[int]]:
        """차례를 지키며 **자가 차기 직전까지** 담는 탐욕 — 자리 번호의 묶음들.

        한 묶음은 언제나 최소 하나를 든다: 혼자서도 자를 넘는 조각이 있으면
        그 자리에서 멈추는 대신 그 하나만 들고 다음으로 간다(멈추면 뒤 전량이
        사라진다 — 조망 카드 층의 «건너뛰기»와 같은 결). 그런 묶음은 하나짜리라
        노드를 낳지 않으므로, 넘치는 문면이 노드가 되는 길은 없다.
        """
        groups: List[List[int]] = []
        current: List[int] = []
        carried = head
        for index, text in enumerate(texts):
            grown = carried + (len(_LINE) if current or head else 0) + len(text)
            if current and grown > self._window:
                groups.append(current)
                current = [index]
                carried = head + (len(_LINE) if head else 0) + len(text)
                continue
            current.append(index)
            carried = grown
        if current:
            groups.append(current)
        return groups


def _parent_order(parent: Optional[int]) -> Tuple[int, int]:
    """부모의 출생 순 — 번호가 곧 출생 순이고, 부모 없는 자리는 맨 뒤다."""
    return (1, 0) if parent is None else (0, parent)


def _distinct(nodes: Tuple[LadderNode, ...]) -> Tuple[LadderNode, ...]:
    """한 층의 식별자가 겹치면 **그 자리에서 올린다**.

    식별자는 «층 + 첫 덮음 번호»이고 한 층의 덮음 집합은 서로소라 겹칠 수 없다.
    겹쳤다면 위의 서로소 성질이 깨진 것이라, 조용히 덮으면 노드 하나가 로그도
    없이 사라진다.
    """
    seen: Dict[str, LadderNode] = {}
    for node in nodes:
        if node.key in seen:
            raise RuntimeError(
                f"duplicate ladder key: {node.key!r}. The covers of "
                "one level have to be disjoint (the earlier one "
                f"covers {seen[node.key].covered}, this one "
                f"{node.covered})"
            )
        seen[node.key] = node
    return nodes


def ladder_members(ctx: BodyContext) -> Tuple[LadderMember, ...]:
    """검색 가능 현행 → 사다리의 원자들(번호순 = 출생 순).

    **소비처가 부르는 진입점**이다 — 사다리를 세우려는 자리는 이 함수로
    지금의 재료를 뜨고 :meth:`GistLadder.assemble` 에 넘긴다. 저장된 것을 읽는
    것이 아니라 **그 순간의 현행에서 유도**하는 것이 사다리의 성격 그대로다.

    모집단은 **검색 가능 현행 하나**다 — 사다리가 그 밖의 모집단을
    가지면 물러난 몸체의 요지가 조망에 되살아난다.

    부모 요지의 문면은 :class:`~lncontext.body.companion.Companion` 의 것을 그대로
    쓴다(루트·삭제된 부모까지) — 두 자리에서 지으면 같은 부모가 히트 줄과 사다리
    에서 다른 얼굴을 갖는다.
    """
    corpus = SearchableCorpus(ctx)
    rows = corpus.rows()
    items = ctx.items()
    projection = ctx.projection()
    heads: Dict[Optional[int], str] = {}

    def head_of(parent: Optional[int]) -> str:
        if parent in heads:
            return heads[parent]
        if parent is None:
            gist = ""
        elif parent == ROOT_ITEM_NO:
            gist = ROOT_PARENT_HEAD
        else:
            current = items.current(parent)
            gist = (
                DELETED_PARENT_HEAD if current is None else current.gist
            )
        heads[parent] = gist
        return gist

    members = tuple(
        LadderMember(
            item_no=item_no,
            gist=rows[item_no].gist,
            parent_no=projection.current_parent_of(item_no),
            parent_gist=head_of(projection.current_parent_of(item_no)),
        )
        for item_no in sorted(rows)
    )
    logger.debug(
        "ladder atoms %d (every searchable current node)",
        len(members),
    )
    return members
