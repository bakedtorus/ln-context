"""The design against the design: does a Hermes session on a store whose
body limit is raised see that limit in the tool it is given?

The design holds that within one server lifetime the shape, the description, the index and the quotes use the
same value, and the design names the Hermes surface registration as one of the places that read it. The
Hermes plugin registers its tools once per process from the store-less catalog; this test builds a store whose
body_limit.json says 3000, registers the plugin's tools into a recording host context, and compares what the host
was given for create_draft with the limit that store's assembly holds.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from surface_stage import SurfaceStage

from lncontextservice.body_limit_policy import BODY_LIMIT_FILE_NAME
from lncontextservice.surface.surface_settings import SurfaceSettings
from lnhermes.surface_doors import SurfaceDoors

RAISED = 3000


class RecordingHost:
    """A host plugin context that keeps what register_tool was given."""

    def __init__(self) -> None:
        self.registered: List[Dict[str, Any]] = []

    def register_tool(self, **given: Any) -> None:
        self.registered.append(given)


@pytest.mark.xfail(strict=True, reason="the once-per-process registration states no store's number")
def test_a_hermes_session_on_a_raised_store_is_given_that_stores_limit(tmp_path: Path) -> None:
    database = tmp_path / "raised.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    (database.parent / BODY_LIMIT_FILE_NAME).write_text(json.dumps({"body_max_chars": RAISED}), encoding="utf-8")
    stage = SurfaceStage(str(database), settings=SurfaceSettings(retrieve_candidate_floor=-1.0))
    try:
        store_limit = stage.assembly.surface_settings().body_max_chars()
    finally:
        stage.close()
    assert store_limit == RAISED

    host = RecordingHost()
    SurfaceDoors().register_all(host)
    given = {one["name"]: one for one in host.registered}
    create_draft = given["create_draft"]
    advertised = create_draft["schema"]["parameters"]["properties"]["body_text"]["maxLength"]
    flat = " ".join(str(create_draft["description"]).split())

    assert advertised == store_limit
    assert f"standing on its own, {store_limit} characters at most" in flat
