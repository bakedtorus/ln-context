"""새 세션 첫 공급의 밀린 일 절.

- startup 공급에만 절이 서고, clear·compact 공급에는 없다.
- 절은 맨 위 concept 묶음과 할 수 있는 일 앞 세 줄이고 글자 예산 안이다.
- 대기가 없으면 절이 없다 · wire를 지나도 절이 그대로 온다 · 주입 평문에 실린다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT, GENERATION, STRUCTURE

from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
from lncontextservice.hooks.supply_material import SupplyMaterial
from lncontextservice.hooks.waiting_work_section import waiting_work_section
from lncontextservice.hooks.warm_supply import OPEN_WORK_MAX_CHARS, WarmSupply
from lncontext.body.role_table import UNDECLARED
from lncontext.interface_text import text
from lncontextservice.surface.session_state import SessionKey

KEY = SessionKey("claude", "S-waiting")


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _site(stage: HookStage) -> HookSite:
    found = HookSite.beneath(str(stage.root), KEY)
    assert found is not None
    return found


def _material(site: HookSite, reason: str) -> SupplyMaterial:
    return WarmSupply(site, site.journal("시험")).assemble(site.supply_request(reason))


def test_only_the_startup_supply_carries_the_section(stage: HookStage) -> None:
    concept = stage.plant("밀린 컨셉", CONCEPT)
    stage.plant("밀린 구조", STRUCTURE, concept)
    site = _site(stage)
    startup = _material(site, "startup")
    header = text("hook.supply.waiting_work_header")
    assert startup.waiting_work.startswith(header)
    assert "밀린 컨셉 — waiting 2 · ready 2 · blocked 0" in startup.waiting_work
    assert text("hook.supply.waiting_work_ready_header") in startup.waiting_work
    assert startup.waiting_work in SessionSupplyNotice(startup).text()
    for reason in ("clear", "compact"):
        assert _material(site, reason).waiting_work == "", reason
    carried = SupplyMaterial.from_wire(startup.as_wire())
    assert carried.waiting_work == startup.waiting_work


def test_no_waiting_work_means_no_section(stage: HookStage) -> None:
    site = _site(stage)
    assert _material(site, "startup").waiting_work == ""


def test_the_section_stays_within_its_budget_and_shows_three_ready_rows(stage: HookStage) -> None:
    # 같은 stage 자식은 여덟까지라 마흔 컨셉을 세대 다섯으로 나눈다.
    generations = [stage.plant(f"세대 {k}", GENERATION) for k in range(5)]
    for one in range(40):
        stage.plant(f"컨셉 {one:02d} " + "긴 요지 " * 6, CONCEPT, generations[one // 8])
    ctx = stage.write.ctx
    section = waiting_work_section(ctx, UNDECLARED, 1200)
    assert len(section) <= 1200
    assert text("hook.supply.waiting_work_omitted", count=1).split(" ", 1)[1] in section
    ready = section.split(text("hook.supply.waiting_work_ready_header"), 1)[1].strip().splitlines()
    assert len(ready) == 3
    assert len(waiting_work_section(ctx, UNDECLARED, OPEN_WORK_MAX_CHARS)) <= OPEN_WORK_MAX_CHARS
