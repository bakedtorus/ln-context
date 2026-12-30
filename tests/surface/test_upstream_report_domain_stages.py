"""get_upstream_report on a store whose stages are named otherwise — the real assembly, an injected chain.

The stage axis the report selects on is the store's transition table, not the default chain's names: a
컨셉·구조설계·동작설계 store reports a 동작설계 node's upstream, and a node off the work axis is refused with the
store's work axis as ``expected``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from stage_definition_stage import definition_of
from surface_stage import SurfaceStage

from lncontext.body.stage_definition import StageDefinition
from lncontext.interface_text import REASON_NOT_WORK_STAGE, REFUSAL_FIX_ARGUMENT, ROOT_NODE_NO

WORK = ("컨셉", "구조설계", "동작설계", "구현", "통합", "반성")


def _domain() -> StageDefinition:
    return definition_of(
        ("프로젝트", "세대", *WORK, "창고"),
        {
            "프로젝트": ("세대", "창고"),
            "세대": ("컨셉",),
            "컨셉": ("구조설계",),
            "구조설계": ("동작설계",),
            "동작설계": ("구현",),
            "구현": ("통합",),
            "통합": ("반성",),
            "반성": (),
            "창고": ("창고",),
        },
    )


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "vault.sqlite3"), initial_definition=_domain())
    try:
        yield built
    finally:
        built.close()


def _entries(answer: Dict[str, Any]) -> List[int]:
    return [item["node_no"] for item in answer["result"]["items"] if item["item_tag"] == "entry"]


def test_a_behaviour_node_of_a_named_domain_reports_its_upstream(stage: SurfaceStage) -> None:
    generation = stage.number_of("세대 1", "세대", ROOT_NODE_NO)
    concept = stage.number_of("컨셉 하나", "컨셉", generation)
    structure = stage.number_of("구조 하나", "구조설계", concept)
    behaviour = stage.number_of("동작 하나", "동작설계", structure)

    answer = stage.read.get_upstream_report({"node_no": behaviour})

    assert answer["ok"], answer
    assert _entries(answer) == [behaviour, structure, concept]


def test_a_node_off_the_work_axis_is_refused_with_the_store_s_axis(stage: SurfaceStage) -> None:
    storehouse = stage.number_of("창고 하나", "창고", ROOT_NODE_NO)

    refused = stage.read.get_upstream_report({"node_no": storehouse})

    assert not refused["ok"], refused
    (fault,) = refused["rejection"]["faults"]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["reason_tag"] == REASON_NOT_WORK_STAGE
    assert fault["actual"] == "창고"
    assert fault["expected"] == list(WORK)
