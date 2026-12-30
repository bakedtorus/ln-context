"""What the person agreed to is what is applied.

the agent shows what changes and how many nodes it touches, and the apply is refused when the file or the
store changed in between. The design makes the confirmation from the file and the definition's revision, so nodes
written after the preview are not seen.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.surface.stage_definition_doors import StageDefinitionDoors

TOUCHED = "open_nodes_on_retired_stages"

pytestmark = pytest.mark.ids_in_text


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "store.sqlite3")


@pytest.fixture
def stage(path: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(path, initial_definition=replace(PRODUCT_DEFINITION))
    try:
        yield built
    finally:
        built.close()


@pytest.fixture
def doors(stage: SurfaceStage, path: str) -> StageDefinitionDoors:
    return StageDefinitionDoors(lambda: attach_body_context(path), lambda: 1234.5)


def _retiring_probe(doors: StageDefinitionDoors) -> Dict[str, Any]:
    document: Dict[str, Any] = copy.deepcopy(doors.export()["document"])
    for one in document["stages"]:
        if one["id"] == ids.PROBE_ID:
            one["retired"] = {"decision_no": 1, "goes_to": None}
    return document


def test_the_preview_shows_how_many_open_nodes_the_change_touches(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    stage.number_of("관측", "probe", ROOT_NODE_NO)
    seen = doors.preview(_retiring_probe(doors))
    assert seen["affected"][TOUCHED] == {"probe": 1}


def test_an_untouched_store_is_applied_with_the_value_the_preview_gave(doors: StageDefinitionDoors) -> None:
    seen = doors.preview(_retiring_probe(doors))
    assert doors.apply(seen["document"], seen["confirmation"], "린")["ok"]


def test_nodes_written_after_the_preview_refuse_the_apply(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    seen = doors.preview(_retiring_probe(doors))
    assert TOUCHED not in seen["affected"]
    for word in ("하나", "둘"):
        stage.number_of(f"뒤에 쓴 관측 {word}", "probe", ROOT_NODE_NO)
    answer = doors.apply(seen["document"], seen["confirmation"], "린")
    assert answer["ok"] is False, "two open nodes are on a stage whose retirement was agreed to with none"


def test_nodes_written_on_a_stage_the_change_does_not_touch_leave_the_agreement(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    """what the person agreed to is the change and the open nodes it touches, not the rest of the store."""
    seen = doors.preview(_retiring_probe(doors))
    stage.number_of("그 사이에 쓴 생각", "idea", ROOT_NODE_NO)
    answer = doors.apply(seen["document"], seen["confirmation"], "린")
    assert answer["ok"], "a write on another stage changed what was agreed to"


def test_a_node_written_on_the_touched_stage_is_seen_by_the_next_preview(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    first = doors.preview(_retiring_probe(doors))
    stage.number_of("뒤에 쓴 관측", "probe", ROOT_NODE_NO)
    revision = doors.export()["revision_no"]
    refused = doors.apply(first["document"], first["confirmation"], "린")
    assert refused["ok"] is False and doors.export()["revision_no"] == revision
    second = doors.preview(refused.get("document", first["document"]))
    assert second["affected"][TOUCHED] == {"probe": 1} and second["confirmation"] != first["confirmation"]
    assert doors.apply(second["document"], second["confirmation"], "린")["ok"]
