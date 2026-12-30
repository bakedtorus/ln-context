"""commits take no relation answers; the draft still shows what is near.

Every case runs through the real assembly's unwrapped write surface (``assembly.write``, not the stage's helper that
fills reviewer answers), and each defence builds its abnormal call inside the test:

* every stage — generation, concept, structure, behaviour, implementation, integration, reflection, idea and probe —
  commits a draft that showed nodes, with no relation answer;
* ``relation_tag_by_no`` and ``replacement_reason_by_no`` on any of the four commit doors are undeclared arguments,
  and the same draft then commits without them;
* the draft answer keeps its confrontation lists and carries no ``relation_answer_nos``;
* a reflection draft still needs ``decision_fit_by_no`` for each upstream decision it showed;
* an older store's ``related_link`` rows stay readable through ``get_links_around_nodes`` and survive the backup round
  trip (:class:`~lncontext.archive.store_archive.StoreArchive`).
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

import pytest
from surface_stage import (BEHAVIOUR, CONCEPT, GENERATION, IMPLEMENTATION, INTEGRATION, REFLECTION, STOREHOUSE,
                           STRUCTURE, SurfaceStage, index_nos)

from lncontext.archive.store_archive import StoreArchive
from lncontext.body.schema import install_schema
from lncontext.interface_text import REFUSAL_FIX_ARGUMENT
from lncontext.store.sqlite_database import open_database

PROBE = "probe"
COMMIT_DOORS = ("commit_draft", "modify_and_commit_draft", "commit_draft_as_verdict",
                "modify_and_commit_draft_as_verdict")
RETIRED = (("relation_tag_by_no", {"1": "unrelated"}), ("relation_tag_by_no", {}),
           ("replacement_reason_by_no", {"1": 2}))


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "answers.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _parent_for(stage: SurfaceStage, stage_tag: str) -> Optional[int]:
    """A parent under which *stage_tag* stands, with a sibling of the same stage already there (so the draft shows
    a near node); ``None`` lets the stage place it (the root or the default generation)."""
    if stage_tag in (GENERATION, STOREHOUSE, PROBE, CONCEPT):
        stage.number_of(f"이웃 {stage_tag}", stage_tag)
        return None
    concept = stage.number_of("이웃 컨셉", CONCEPT)
    ladder = {STRUCTURE: (), BEHAVIOUR: (STRUCTURE,), IMPLEMENTATION: (STRUCTURE, BEHAVIOUR),
              INTEGRATION: (STRUCTURE, BEHAVIOUR, IMPLEMENTATION),
              REFLECTION: (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION)}[stage_tag]
    parent = stage.ladder(concept, ladder)[-1] if ladder else concept
    stage.number_of(f"이웃 {stage_tag}", stage_tag, parent)
    return parent


def _shown(result: Dict[str, Any]) -> list[int]:
    report = result["similarity_report"]
    rows = [row["node_no"] for row in report.get("similar_nodes", ())]
    grouped = [row["node_no"] for group in report.get("nodes_by_parent", ()) for row in group.get("members", ())]
    return sorted({*index_nos(report.get("similar_nos", [])), *index_nos(report.get("sibling_nos", [])), *rows,
                   *grouped})


@pytest.mark.parametrize("stage_tag", [GENERATION, CONCEPT, STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION,
                                       REFLECTION, STOREHOUSE, PROBE])
def test_every_stage_commits_a_draft_that_showed_nodes_without_answers(stage: SurfaceStage, stage_tag: str) -> None:
    parent = _parent_for(stage, stage_tag)
    opened = stage.draft(f"새 {stage_tag}", stage_tag, parent)
    assert opened["ok"], opened
    result = opened["result"]
    assert "relation_answer_nos" not in result
    assert _shown(result), result["similarity_report"]
    arguments = dict(result["commit_calls"]["commit_draft"]["arguments"])
    assert "relation_tag_by_no" not in result["commit_calls"]["commit_draft"].get("required_argument_names", ())
    if stage_tag == REFLECTION:
        # The reviewer's own answers stay required; none is a relation answer.
        decisions = result["similarity_report"].get("decision_fit_nos", [])
        arguments["decision_fit_by_no"] = {str(one): "fits" for one in index_nos(decisions)}
        arguments["decision_relevance_tag"] = "outside_decision"
    committed = stage.assembly.write().commit_draft(arguments)
    assert committed["ok"], committed
    assert "related_nos" not in committed["result"]


@pytest.mark.parametrize("door", COMMIT_DOORS)
@pytest.mark.parametrize("name, value", RETIRED, ids=["relation", "relation-empty", "reasons"])
def test_a_retired_argument_is_undeclared_on_every_commit_door(stage: SurfaceStage, door: str, name: str,
                                                               value: Dict[str, Any]) -> None:
    verdict = door.endswith("_as_verdict")
    concept = stage.number_of("문 컨셉", CONCEPT)
    stage_tag, parent = (REFLECTION, stage.ladder(concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION))[-1]) \
        if verdict else (STRUCTURE, concept)
    stage.number_of("형제", stage_tag, parent)
    opened = stage.draft("새 것", stage_tag, parent)
    assert opened["ok"], opened
    arguments = dict(opened["result"]["commit_calls"][door]["arguments"])
    if door.startswith("modify"):
        arguments.update({"summary_text": "새 것", "body_text": "새 것의 본문", "stage_name": stage_tag})
    if verdict:
        decisions = opened["result"]["similarity_report"].get("decision_fit_nos", [])
        arguments["decision_fit_by_no"] = {str(one): "fits" for one in index_nos(decisions)}
    raw = stage.assembly.write()
    refused = getattr(raw, door)({**arguments, name: value})
    assert refused["ok"] is False, refused
    (fault,) = refused["rejection"]["faults"]
    assert (fault["code"], fault["argument_name"], fault["actual"]) == (REFUSAL_FIX_ARGUMENT, name, [name])
    committed = getattr(raw, door)(arguments)
    assert committed["ok"], committed


def test_a_reflection_draft_still_needs_its_decision_fit(stage: SurfaceStage) -> None:
    concept = stage.number_of("적합 컨셉", CONCEPT)
    integration = stage.ladder(concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION))[-1]
    opened = stage.draft("리뷰", REFLECTION, integration)
    result = opened["result"]
    door = result["commit_calls"]["commit_draft"]
    assert "decision_fit_by_no" in door["required_argument_names"]
    decisions = index_nos(result["similarity_report"]["decision_fit_nos"])
    assert concept in decisions
    raw = stage.assembly.write()
    refused = raw.commit_draft({**door["arguments"], "decision_relevance_tag": "outside_decision"})
    assert refused["ok"] is False
    assert {one.get("reason_tag") for one in refused["rejection"]["faults"]} == {"decision_fit_unanswered"}
    committed = raw.commit_draft({**door["arguments"], "decision_relevance_tag": "outside_decision",
                                  "decision_fit_by_no": {str(one): "fits" for one in decisions}})
    assert committed["ok"], committed


def test_an_older_store_s_related_links_are_read_and_kept_by_the_backup(stage: SurfaceStage, tmp_path: Path) -> None:
    older = stage.number_of("앞 컨셉", CONCEPT)
    newer = stage.number_of("닿는 컨셉", CONCEPT)
    stage.stamp_related_link(newer, older)
    for seed in (newer, older):
        around = stage.read.get_links_around_nodes({"seed_nos": [seed], "radius_max": 1})
        assert around["ok"], around
        edges = {(edge["kind_tag"], edge["from_no"], edge["to_no"]) for edge in around["result"]["edges"]}
        assert ("related", newer, older) in edges

    database_path = stage.assembly.database_path()
    assert database_path is not None
    directory = tmp_path / "archive"
    with closing(sqlite3.connect(database_path)) as source:
        before = source.execute("SELECT from_no, to_no, target_ordinal FROM related_link ORDER BY seq").fetchall()
        assert before == [(newer, older, 1)]
        StoreArchive(source).export_to(directory)
    assert (directory / "related_link.jsonl").is_file()
    restored = open_database(str(tmp_path / "restored.sqlite3"))
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(directory)
        after = restored.execute("SELECT from_no, to_no, target_ordinal FROM related_link ORDER BY seq").fetchall()
    finally:
        restored.close()
    assert after == before
