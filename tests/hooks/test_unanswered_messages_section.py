"""세션 공급의 «답하지 않은 대화» 절 — 좌표만, 본문 없음, 읽지 못한 프로젝트는 사유와 함께."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "surface"))

from lncontextservice.access.project_registry import ProjectRegistry, RegistryEntry  # noqa: E402
from lncontext.body.body_assembly import attach_body_context  # noqa: E402
from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice  # noqa: E402
from lncontextservice.hooks.supply_material import SupplyMaterial  # noqa: E402
from lncontextservice.hooks.unanswered_messages_section import unanswered_messages_section  # noqa: E402
from lncontextservice.installer.project_registry_step import project_registry_step  # noqa: E402
from lncontextservice.installer.store_label_step import store_label_step  # noqa: E402
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME  # noqa: E402
from lncontext.store.store_qualification import STORE_FILE_NAME  # noqa: E402
from surface_stage import SurfaceStage  # noqa: E402
from test_project_message_doors import bound_tools  # noqa: E402

BODY = "이 글은 절에 실리면 안 됩니다"


def _store(root: Path) -> str:
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    return str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME)


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Tuple[SurfaceStage, SurfaceStage, Path]]:
    home = tmp_path / "runtime"
    monkeypatch.setenv("LN_CONTEXT_RUNTIME_HOME", str(home))
    alpha = SurfaceStage(_store(tmp_path / "alpha"))
    beta = SurfaceStage(_store(tmp_path / "beta"))
    try:
        for name in ("alpha", "beta"):
            store_label_step(tmp_path / name)
            project_registry_step(tmp_path / name, home)
        yield alpha, beta, home
    finally:
        alpha.close()
        beta.close()


def _send(stage: SurfaceStage, project: str, body: str) -> Dict[str, Any]:
    answer = bound_tools(stage, "turns")["send_project_message"].call({"project_text": project, "body_text": body})
    assert answer["ok"], answer
    return dict(answer["result"])


def _section(stage: SurfaceStage, home: Path) -> str:
    database = stage.assembly.database_path()
    assert database is not None
    ctx = attach_body_context(database)
    try:
        return unanswered_messages_section(ctx.store_identity().store_id, ctx.project_messages(), home)
    finally:
        ctx.rollback()
        ctx.close()


def test_the_section_names_the_thread_and_carries_no_body(two: Tuple[SurfaceStage, SurfaceStage, Path]) -> None:
    alpha, beta, home = two
    thread = _send(beta, "alpha", BODY)["thread_id"]

    section = _section(alpha, home)

    assert thread in section and "beta#" in section and "their last turn 1" in section
    assert BODY not in section
    assert _section(beta, home) == ""


def test_an_unreadable_project_is_named_with_its_reason(two: Tuple[SurfaceStage, SurfaceStage, Path]) -> None:
    alpha, _, home = two
    registry = ProjectRegistry(home)
    registry.replace_entries((*registry.entries(), RegistryEntry(
        store_id="a" * 32, mode="direct", name="far", registered_at=1.0, registered_from="/somewhere",
        store_directory="/somewhere/.ln_context")))

    section = _section(alpha, home)

    assert "far could not be read (project_registry_stale)" in section


def test_the_supply_notice_carries_the_section() -> None:
    notice = SessionSupplyNotice(SupplyMaterial(unanswered_messages="UNANSWERED-SECTION")).text()

    assert "UNANSWERED-SECTION" in notice
    assert SupplyMaterial.from_wire(SupplyMaterial(unanswered_messages="x").as_wire()).unanswered_messages == "x"
