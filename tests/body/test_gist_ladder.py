"""GistLadder 공개 계약 — 구조의 계산 뷰로서의 요지 사다리.

과녁 다섯:

- **조립은 결정론**이다 — 같은 원자면 같은 노드·같은 식별자.
- **구성원이 하나뿐인 묶음은 노드를 낳지 않는다**(전 층) — 더하는 정보가 0이다.
- **가르기가 없다** — 원자(요지)가 유계라 탐욕이 **묶음 자를 항상 지킨다**.
- **사다리는 끝난다** — 한 층이 하나로 줄거나 못 줄면 거기서 멈춘다.
- **부모 요지가 머리**이고 구성원은 **출생 순**(= 번호순)이다.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from lncontext.body.gist_ladder import GistLadder
from lncontext.body.ladder_member import LadderMember
from lncontext.body.ladder_node import LadderNode
from lncontext.search.document_chunking import INDEX_WINDOW

# 요지 상한 — 원자의 유계가 이 값이다(sibling 수가 얼마든 창이 지켜지는
# 근거). 값의 정본은 write_thresholds라 여기서 읽는다.
from lncontext.body.write_thresholds import GIST_MAX_CHARS


def _member(
    item_no: int, parent: int, gist: str = "", head: str = "부모 요지"
) -> LadderMember:
    return LadderMember(
        item_no=item_no,
        gist=gist or f"요지 {item_no}",
        parent_no=parent,
        parent_gist=head,
    )


def _levels(nodes: Sequence[LadderNode]) -> List[int]:
    return [node.level for node in nodes]


def _at(nodes: Sequence[LadderNode], level: int) -> Tuple[LadderNode, ...]:
    return tuple(node for node in nodes if node.level == level)


def test_the_same_atoms_build_the_same_nodes_and_the_same_keys() -> None:
    members = [_member(order, parent=1) for order in range(2, 8)]

    first = GistLadder().assemble(members)
    again = GistLadder().assemble(list(reversed(members)))

    assert first == again  # 차례를 흐트러뜨려도 같은 답(번호순이 곧 출생 순).
    # 식별자는 «층 + 첫 덮음 번호»에서 유도된다 — 자리 서수가 아니라 덮음이라
    # 앞에 하나가 껴도 뒤 전량이 밀리지 않는다.
    assert [node.key for node in first] == [
        f"{node.level}/{node.covered[0]}" for node in first
    ]


def test_a_group_of_one_does_not_become_a_node() -> None:
    """형제가 하나뿐인 부모는 노드를 안 낳는다 — 더하는 정보가 0이다."""
    nodes = GistLadder().assemble([_member(2, parent=1)])

    assert nodes == ()


def test_the_head_is_the_parent_gist_and_members_follow_in_birth_order() -> None:
    nodes = GistLadder().assemble(
        [
            _member(5, parent=1, gist="다섯", head="부모의 요지"),
            _member(3, parent=1, gist="셋", head="부모의 요지"),
            _member(4, parent=1, gist="넷", head="부모의 요지"),
        ]
    )

    assert len(nodes) == 1
    assert nodes[0].text.splitlines() == [
        "부모의 요지",
        "[3] 셋",
        "[4] 넷",
        "[5] 다섯",
    ]
    assert nodes[0].covered == (3, 4, 5)
    assert nodes[0].level == 1


def test_siblings_of_two_parents_make_two_nodes_ordered_by_parent_birth() -> (
    None
):
    nodes = GistLadder().assemble(
        [
            _member(10, parent=2, head="둘째 부모"),
            _member(11, parent=2, head="둘째 부모"),
            _member(20, parent=1, head="첫째 부모"),
            _member(21, parent=1, head="첫째 부모"),
        ]
    )

    first = _at(nodes, 1)
    assert [node.covered for node in first] == [(20, 21), (10, 11)]


def test_the_atom_is_bounded_so_greedy_never_overruns_the_window() -> None:
    """극단 입력 — 요지 상한을 꽉 채운 형제 200명도 묶음 자를 못 넘긴다.

    ★이것이 «가르기가 없다»의 근거다: 원자가 유계라 탐욕이 자를 넘길 수
    없고, 넘칠 자리가 없으므로 이분도 깊이 상한도 성립하지 않는다.
    """
    head = "머" * GIST_MAX_CHARS
    members = [
        _member(order, parent=1, gist="요" * GIST_MAX_CHARS, head=head)
        for order in range(2, 202)
    ]

    nodes = GistLadder().assemble(members)

    assert nodes, "형제 200명이면 묶음이 여럿 선다"
    assert all(node.size() <= INDEX_WINDOW for node in nodes)
    assert len(_at(nodes, 1)) > 1  # 한 부모가 여러 묶음으로 갈린다.


def test_every_number_is_covered_exactly_once_within_a_level() -> None:
    members = [_member(order, parent=1 + order % 3) for order in range(3, 30)]

    nodes = GistLadder().assemble(members)

    for level in set(_levels(nodes)):
        seen: List[int] = []
        for node in _at(nodes, level):
            seen.extend(node.covered)
        assert len(seen) == len(set(seen))  # 한 층의 덮음은 서로소다.


def test_each_level_is_strictly_smaller_than_the_one_below() -> None:
    """층이 오를수록 노드 수가 **엄격히** 준다 — 그래서 반드시 끝난다."""
    members = [
        _member(order, parent=100 + order % 40, gist=f"요지{order}")
        for order in range(200, 400)
    ]

    nodes = GistLadder().assemble(members)

    counts = [len(_at(nodes, level)) for level in sorted(set(_levels(nodes)))]
    assert len(counts) > 1, "위층이 실제로 섰다"
    assert all(
        later < earlier for earlier, later in zip(counts, counts[1:])
    )


def test_the_ladder_stops_at_the_level_that_holds_one_node() -> None:
    """작은 코퍼스에서는 «하나로 줄면 끝난다»가 그대로 관측된다."""
    members = [
        _member(order, parent=1 + order % 3, gist=f"요지{order}")
        for order in range(10, 22)
    ]

    nodes = GistLadder().assemble(members)

    counts = [len(_at(nodes, level)) for level in sorted(set(_levels(nodes)))]
    assert counts == [3, 1]
    top = _at(nodes, 2)[0]
    assert len(top.covered) == 12  # 꼭대기가 전량을 덮는다.


def test_an_upper_level_node_covers_the_numbers_of_the_nodes_it_folded() -> (
    None
):
    members = [_member(order, parent=1 + order % 4) for order in range(4, 24)]

    nodes = GistLadder().assemble(members)

    first = _at(nodes, 1)
    second = _at(nodes, 2)
    assert second, "층 1이 넷이면 그 위가 선다"
    folded = {item_no for node in second for item_no in node.covered}
    assert folded <= {item_no for node in first for item_no in node.covered}
    for node in second:
        assert node.text.count("\n") >= 2  # 아래 노드 둘 이상이 이어 붙었다.


def test_nodes_that_alone_fill_the_window_do_not_climb() -> None:
    """혼자서 자를 채우는 노드는 위층에서 짝을 못 찾아 **거기서 멈춘다**.

    멈춤이 실패가 아니라는 것이 요점이다 — 그 노드는 층 1에 그대로 서 있고,
    위층은 «더할 정보가 없어» 안 선다. 하나짜리 묶음이 노드를 안 낳는 규칙은
    층 1만의 것이 아니라 **전 층**에 그대로 산다.
    """
    wide = "요" * GIST_MAX_CHARS
    members = [
        _member(order, parent=1 + order % 2, gist=wide, head="머" * 400)
        for order in range(2, 10)
    ]

    nodes = GistLadder().assemble(members)

    assert nodes, "층 1은 섰다"
    assert set(_levels(nodes)) == {1}  # 위층은 하나짜리 묶음뿐이라 안 선다.
    assert all(node.size() <= INDEX_WINDOW for node in nodes)
