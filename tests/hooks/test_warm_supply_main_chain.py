"""The main work chain of the resupply after a compaction.

the warm supply chooses the session's chain from the revision column by the caller key; a chain
that cannot be read leaves its notice and the other sections; a startup supply does not choose.

the section's three forms, its place right after FRAME, and the wire's round trip, an old wire included.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, Optional

import pytest
from hook_stage import HookStage
from write_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, STOREHOUSE, STRUCTURE

from lncontext.interface_text import text
from lncontextservice.hooks import warm_supply
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.main_chain_section import INDENT
from lncontextservice.hooks.session_supply_notice import FRAME, OPEN_WORK_HEADER, SessionSupplyNotice
from lncontextservice.hooks.supply_material import SupplyMaterial
from lncontextservice.hooks.warm_supply import WarmSupply
from lncontextservice.surface.session_state import SessionKey

KEY = SessionKey("claude", "S-chain")
ME = KEY.text()


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _plant(stage: HookStage, gist: str, tag: str, parent: Optional[int] = None, caller: str = ME) -> int:
    planted = stage.write.plant(gist, tag, parent, caller_key=caller)
    stage.write.ctx.commit()
    return planted


def _site(stage: HookStage) -> HookSite:
    found = HookSite.beneath(str(stage.root), KEY)
    assert found is not None
    return found


def _supply(stage: HookStage, reason: str = "compact") -> SupplyMaterial:
    site = _site(stage)
    return WarmSupply(site, site.journal("시험")).assemble(site.supply_request(reason))


def _chain(stage: HookStage) -> dict[str, int]:
    concept = _plant(stage, "웜공급 컨셉", CONCEPT)
    structure = _plant(stage, "웜공급 구조", STRUCTURE, concept)
    behaviour = _plant(stage, "웜공급 동작", BEHAVIOUR, structure)
    implementation = _plant(stage, "웜공급 구현", IMPLEMENTATION, behaviour)
    _plant(stage, "남의 컨셉", CONCEPT, caller="claude:someone-else")
    return {CONCEPT: concept, STRUCTURE: structure, BEHAVIOUR: behaviour, IMPLEMENTATION: implementation}


# ------------------------------------------------------------


def test_the_supply_chooses_the_chain_this_session_wrote(stage: HookStage) -> None:
    nodes = _chain(stage)

    material = _supply(stage)

    for no in nodes.values():
        assert f"[{no}] " in material.main_work_chain
    assert material.main_work_chain.splitlines()[-1] == text(
        "hook.supply.main_chain_read", tool_node_nos=[nodes[IMPLEMENTATION]], end_no=nodes[IMPLEMENTATION])
    assert "this session's writes" in material.boundary
    journal = stage.journal_text()
    assert (f"main work chain — concept {nodes[CONCEPT]}, end {nodes[IMPLEMENTATION]}, "
            f"tool node_nos [{nodes[IMPLEMENTATION]}], written 4") in journal


def test_a_chain_that_cannot_be_read_leaves_its_notice_and_the_rest(stage: HookStage,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    _chain(stage)

    def unreadable(*_: object) -> None:
        raise OSError("disk I/O error")

    monkeypatch.setattr(warm_supply, "choose_main_work_chain", unreadable)
    material = _supply(stage)

    assert material.main_work_chain == ""
    assert text("hook.warm_supply.main_chain_unreadable", error="disk I/O error") in material.notes
    assert material.has_open_work() and "the store's writes" in material.boundary
    assert "the main work chain of local/claude:S-chain could not be read" in stage.journal_text()


@pytest.mark.parametrize("reason", ["startup", "clear"])
def test_a_first_supply_does_not_choose(stage: HookStage, monkeypatch: pytest.MonkeyPatch, reason: str) -> None:
    _chain(stage)

    def must_not_choose(*_: object) -> None:
        raise AssertionError("a first supply chose a main work chain")

    monkeypatch.setattr(warm_supply, "choose_main_work_chain", must_not_choose)
    material = _supply(stage, reason)

    assert material.main_work_chain == "" and material.notes == ()


# ------------------------------------------------------------


def test_the_chain_form_has_its_header_its_indented_path_and_the_read_line(stage: HookStage) -> None:
    nodes = _chain(stage)

    lines = _supply(stage).main_work_chain.splitlines()

    assert lines[0].startswith(f"Main work chain of this session — concept [{nodes[CONCEPT]}] holds 4 of its last 4 "
                               "writes (last written ")
    assert lines[0].endswith(f"); it ends at [{nodes[IMPLEMENTATION]}]:")
    path = lines[1:-1]
    assert [line[:len(line) - len(line.lstrip())] for line in path] == [INDENT * depth for depth in range(len(path))]
    assert path[-4:] == [f"{INDENT * (len(path) - 4 + depth)}[{no}] {name} — {gist}" for depth, (no, name, gist) in
                         enumerate(zip(nodes.values(), ("concept", "structure", "behaviour", "implementation"),
                                       ("웜공급 컨셉", "웜공급 구조", "웜공급 동작", "웜공급 구현")))]


def test_a_session_without_writes_and_one_outside_a_concept_say_so(stage: HookStage) -> None:
    _plant(stage, "남의 컨셉", CONCEPT, caller="claude:someone-else")
    assert _supply(stage).main_work_chain == text("hook.supply.main_chain_no_writes")

    _plant(stage, "창고의 생각", STOREHOUSE)
    assert _supply(stage).main_work_chain == text("hook.supply.main_chain_no_concept", window=1)


def test_the_section_stands_right_after_the_frame(stage: HookStage) -> None:
    _chain(stage)

    notice = SessionSupplyNotice(_supply(stage)).text()

    sections = notice.split("\n\n")
    assert sections[0] == FRAME
    assert sections[1].startswith("Main work chain of this session")
    assert sections[2].startswith(OPEN_WORK_HEADER)


def test_the_wire_carries_the_section_and_an_old_wire_has_none() -> None:
    material = SupplyMaterial(open_work="지도", main_work_chain="사슬 절")

    wire = material.as_wire()
    assert SupplyMaterial.from_wire(wire).main_work_chain == "사슬 절"
    del wire["main_work_chain"]
    assert SupplyMaterial.from_wire(wire).main_work_chain == ""
    assert not SupplyMaterial(main_work_chain="사슬 절").is_empty()
