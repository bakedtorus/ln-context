"""원자 경계 — 최후 두 방벽이 **어디서 자를 수 있나**.

과녁 넷: **툴콜을 나르는 assistant와 인접 결과가 한 원자다** · **그 밖은 각자
한 원자다** · **툴콜을 안 나르는 assistant는 뒤 결과를 안 데려간다** · **주인
없는 결과는 혼자 한 원자다**(멀쩡한 산문이 잔해와 함께 지지 않게).
"""

from __future__ import annotations

from lncontext.window.message_atom import atom_spans


def test_툴콜_그룹은_한_원자다() -> None:
    members = [
        ("user", False),
        ("assistant", True),
        ("tool", False),
        ("tool", False),
        ("user", False),
    ]

    assert atom_spans(members) == [(0, 1), (1, 4), (4, 5)]


def test_툴콜을_안_나르는_assistant는_뒤_결과를_안_데려간다() -> None:
    """앞선 판이 호출만 지운 잔해가 멀쩡한 산문에 붙으면 함께 진다."""
    members = [("assistant", False), ("tool", False)]

    assert atom_spans(members) == [(0, 1), (1, 2)]


def test_주인_없는_결과는_혼자_한_원자다() -> None:
    assert atom_spans([("tool", False)]) == [(0, 1)]


def test_빈_열은_원자가_없다() -> None:
    assert atom_spans([]) == []
