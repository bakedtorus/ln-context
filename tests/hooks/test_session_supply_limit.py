"""The session supply stays within SESSION_SUPPLY_MAX_CHARS.

* a small supply is what it was: every section in its place, the recent block on its own budget;
* a large map leaves the recent block less room, and the whole stays within the limit;
* with too little room for the block the recent block gives way to one line, which fits, and the whole stays within;
* with room for neither (20 characters left) neither stands, a warning says so, and the whole stays within;
* sections that alone pass the limit are not cut: a line right after FRAME says so, and an error log names each
  section's length.
"""

from __future__ import annotations

import logging

import pytest

from lncontext.interface_text import text
from lncontextservice.hooks.observed_path import OP_READ, ObservedPath
from lncontextservice.hooks.session_supply_notice import (
    BOUNDARY_NOTE,
    FRAME,
    OPEN_WORK_HEADER,
    RECENT_HEADER,
    SessionSupplyNotice,
)
from lncontextservice.hooks.supply_material import SupplyMaterial
from lncontextservice.surface.surface_settings import SESSION_SUPPLY_MAX_CHARS

LEFT_OUT = text("hook.supply.recent_left_out", max=SESSION_SUPPLY_MAX_CHARS)


def _recent(count: int) -> tuple[ObservedPath, ...]:
    return tuple(ObservedPath(f"/work/project/module_{index:03d}/file_{index:03d}.py", OP_READ, float(index))
                 for index in range(count))


def _material(map_chars: int, recent: int = 200) -> SupplyMaterial:
    return SupplyMaterial.with_recent(open_work="m" * map_chars, boundary="경계의 진술", recent=_recent(recent))


def test_a_small_supply_is_what_it_was() -> None:
    material = _material(200, recent=3)

    notice = SessionSupplyNotice(material)

    block = notice._recent_block()
    assert notice.text() == "\n\n".join([FRAME, f"{OPEN_WORK_HEADER}\n{'m' * 200}", "경계의 진술",
                                         f"{RECENT_HEADER}\n{block}", BOUNDARY_NOTE])


def test_a_large_map_leaves_the_recent_block_less_room_and_the_whole_stays_within() -> None:
    small = SessionSupplyNotice(_material(200)).text()
    large = SessionSupplyNotice(_material(7_000)).text()

    assert len(large) <= SESSION_SUPPLY_MAX_CHARS
    assert RECENT_HEADER in large and LEFT_OUT not in large
    recent_of = lambda supply: supply.split(RECENT_HEADER, 1)[1]  # noqa: E731
    assert len(recent_of(large)) < len(recent_of(small))
    paths = lambda supply: recent_of(supply).count("- @/")  # noqa: E731
    assert 0 < paths(large) < paths(small) and "Omitted" in recent_of(large)


def _room(map_chars: int) -> int:
    """What the recent block is given beside a map of *map_chars* — the other sections joined, its header aside."""
    others = "\n\n".join([FRAME, f"{OPEN_WORK_HEADER}\n{'m' * map_chars}", "경계의 진술", BOUNDARY_NOTE])
    return SESSION_SUPPLY_MAX_CHARS - len(others) - 2 - len(RECENT_HEADER) - 1


def test_with_too_little_room_the_recent_block_gives_way_to_one_line() -> None:
    map_chars = next(chars for chars in range(9_000, 9_500) if _room(chars) == 40)

    supply = SessionSupplyNotice(_material(map_chars)).text()

    assert RECENT_HEADER not in supply
    sections = supply.split("\n\n")
    assert sections[sections.index("경계의 진술") + 1] == LEFT_OUT
    assert len(supply) <= SESSION_SUPPLY_MAX_CHARS


def _room_left(map_chars: int) -> int:
    """What is left of the limit beside the other sections of a map of *map_chars* (R of)."""
    others = "\n\n".join([FRAME, f"{OPEN_WORK_HEADER}\n{'m' * map_chars}", "경계의 진술", BOUNDARY_NOTE])
    return SESSION_SUPPLY_MAX_CHARS - len(others)


def test_with_room_for_neither_the_block_nor_its_line_both_are_left_out_and_the_whole_stays_within(
        caplog: pytest.LogCaptureFixture) -> None:
    """The case the design found: the line that stood in for the block was longer than the room left and
    pushed the supply past the limit. Now neither stands, a warning names R and each section's length."""
    map_chars = next(chars for chars in range(9_000, 9_500) if _room_left(chars) == 20)
    assert 20 < len("\n\n") + len(LEFT_OUT)

    with caplog.at_level(logging.WARNING, logger="lncontextservice.hooks.session_supply_notice"):
        supply = SessionSupplyNotice(_material(map_chars)).text()

    assert LEFT_OUT not in supply and RECENT_HEADER not in supply
    assert len(supply) <= SESSION_SUPPLY_MAX_CHARS
    assert supply.split("\n\n")[1] != text("hook.supply.over_limit", length=len(supply), max=SESSION_SUPPLY_MAX_CHARS)
    assert "both left out, 20 characters left beside" in caplog.text
    assert f"open_work {len(OPEN_WORK_HEADER) + 1 + map_chars}" in caplog.text
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


def test_sections_over_the_limit_are_not_cut_and_are_said_loudly(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="lncontextservice.hooks.session_supply_notice"):
        supply = SessionSupplyNotice(_material(12_000)).text()

    sections = supply.split("\n\n")
    assert sections[0] == FRAME
    assert sections[1] == text("hook.supply.over_limit", length=len(supply), max=SESSION_SUPPLY_MAX_CHARS)
    assert "m" * 12_000 in supply and LEFT_OUT not in supply
    assert f"over its {SESSION_SUPPLY_MAX_CHARS} character limit" in caplog.text
    assert f"open_work {len(OPEN_WORK_HEADER) + 1 + 12_000}" in caplog.text
