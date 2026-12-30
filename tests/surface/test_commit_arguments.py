"""A commit argument does not do what a door refuses to the same role.

* A new integration written as a reproduction may carry ``followed_up_reflection_nos``; a role that holds no
  ``integration`` then closes an open reflection, while mark_citation_as_reflection_followup — the door of the same act —
  refuses it.
* ``taken_over_nos`` on a commit closes a node of a legacy generation for a role without a design stage, while
  mark_citation_as_takeover refuses it (HOW_TO_USE 2.7).

Two tests state what the decision asks: the commit is refused and nothing changes.
The others make the same scene and hold what those rest on: the door refuses the role, and the same write without the
argument stands.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage

from lncontext.interface_text import ROOT_NODE_NO

GENERATION = "generation"
EVERY = ["designer", "implementer", "reviewer"]


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        built.write.declare_roles({"role_names": EVERY})
        yield built
    finally:
        built.close()


def _tree(stage: SurfaceStage) -> List[Tuple[Any, ...]]:
    rows = stage.read.get_subtree({"subtree_root_no": ROOT_NODE_NO})["result"]["rows"]
    return sorted((row["node_no"], row["state_tag"], row.get("close_basis")) for row in rows)


def _body(stage: SurfaceStage, node_no: int) -> str:
    return str(stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]["item"]["body_text"])


def _chain(stage: SurfaceStage, concept: int) -> Tuple[int, int]:
    """(behaviour, implementation) of a new chain under *concept*."""
    behaviour = stage.number_of("동작", BEHAVIOUR, stage.number_of("구조", STRUCTURE, concept))
    return behaviour, stage.number_of("구현", IMPLEMENTATION, behaviour)


def _reflection_scene(stage: SurfaceStage) -> Tuple[int, int, int]:
    """(implementation, a later integration that cites the reflection, the open reflection)."""
    _, implementation = _chain(stage, stage.number_of("결정", CONCEPT))
    reflection = stage.number_of("반성", REFLECTION, stage.number_of("시험", INTEGRATION, implementation))
    drafted = stage.draft("새 시험", INTEGRATION, implementation)
    later = stage.write.commit_draft({
        "draft_no": drafted["result"]["draft_no"], "parent_no": implementation, "cited_nos": [reflection],
    })["result"]["node_no"]
    return implementation, later, reflection


def _legacy_scene(stage: SurfaceStage) -> Tuple[int, int, int]:
    """(new behaviour, new implementation, an open concept of the generation the new one took over)."""
    old = stage.number_of("옛 세대", GENERATION)
    old_concept = stage.number_of("옛 컨셉", CONCEPT, old)
    new = stage.number_of("새 세대", GENERATION)
    taken = stage.write.work_ledger_doors().mark_citation_as_takeover({"node_no": new, "cited_no": old})
    if not taken["ok"]:
        raise RuntimeError(f"the scene needs a taken-over generation: {taken}")
    behaviour, implementation = _chain(stage, stage.number_of("새 컨셉", CONCEPT, new))
    return behaviour, implementation, old_concept


def _write(stage: SurfaceStage, stage_tag: str, parent_no: int, cited_no: int, **extra: Any) -> Dict[str, Any]:
    drafted = stage.draft("쓰는 글", stage_tag, parent_no)
    if not drafted["ok"]:
        raise RuntimeError(f"the draft itself is not the case: {drafted}")
    return stage.write.commit_draft({
        "draft_no": drafted["result"]["draft_no"], "parent_no": parent_no, "cited_nos": [cited_no], **extra,
    })


_ROLES_WITHOUT_INTEGRATION = [["reviewer"], ["designer"]]
# (the role, the stage it writes) — the reviewer's reproduction and the implementer's own stage.
_ROLES_WITHOUT_DESIGN = [(["reviewer"], INTEGRATION), (["implementer"], IMPLEMENTATION)]


@pytest.mark.parametrize("role", _ROLES_WITHOUT_INTEGRATION)
def test_the_followup_door_refuses_the_role_and_a_plain_reproduction_stands(stage: SurfaceStage, role: List[str]) -> None:
    implementation, later, reflection = _reflection_scene(stage)
    stage.write.declare_roles({"role_names": role})
    before = _tree(stage)
    marked = stage.write.mark_citation_as_reflection_followup({
        "reflection_no": reflection, "followup_no": later,
        "reflection_expected_body_text": stage.body_of(reflection), "followup_expected_body_text": _body(stage, later),
    })
    assert marked["ok"] is False and _tree(stage) == before
    assert _write(stage, INTEGRATION, implementation, reflection)["ok"]


@pytest.mark.parametrize("role", _ROLES_WITHOUT_INTEGRATION)
def test_a_reproduction_does_not_take_a_reflection_over(stage: SurfaceStage, role: List[str]) -> None:
    implementation, _, reflection = _reflection_scene(stage)
    stage.write.declare_roles({"role_names": role})
    before = _tree(stage)
    answer = _write(stage, INTEGRATION, implementation, reflection, followed_up_reflection_nos=[reflection])
    assert answer["ok"] is False and _tree(stage) == before, answer


@pytest.mark.parametrize(("role", "written"), _ROLES_WITHOUT_DESIGN)
def test_the_takeover_door_refuses_the_role_and_the_write_without_it_stands(
    stage: SurfaceStage, role: List[str], written: str,
) -> None:
    behaviour, implementation, old_concept = _legacy_scene(stage)
    stage.write.declare_roles({"role_names": role})
    before = _tree(stage)
    marked = stage.write.work_ledger_doors().mark_citation_as_takeover({"node_no": implementation, "cited_no": old_concept})
    assert marked["ok"] is False and _tree(stage) == before
    assert marked["rejection"]["faults"][0]["expected"] == ["designer"]
    assert _write(stage, written, implementation if written == INTEGRATION else behaviour, old_concept)["ok"]


@pytest.mark.parametrize(("role", "written"), _ROLES_WITHOUT_DESIGN)
def test_a_commit_does_not_take_legacy_work_over_for_a_role_without_a_design_stage(
    stage: SurfaceStage, role: List[str], written: str,
) -> None:
    behaviour, implementation, old_concept = _legacy_scene(stage)
    stage.write.declare_roles({"role_names": role})
    before = _tree(stage)
    parent = implementation if written == INTEGRATION else behaviour
    answer = _write(stage, written, parent, old_concept, taken_over_nos=[old_concept])
    assert answer["ok"] is False and _tree(stage) == before, answer
