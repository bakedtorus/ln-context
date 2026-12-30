"""안내 문구의 상담과 정의의 template — 역할 선언은 상담 고지를 싣지 않는다."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from stage_definition_stage import lay
from surface_stage import GENERATION, SurfaceStage, notices_of

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import DEFAULT_TEMPLATE, template_guides, template_names, template_of, templates
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.refusal_manual import MANUAL_KEY, case_paragraph
from lncontextservice.surface.tool_catalog import build_catalog


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture
def path(project: Path) -> str:
    return str(project / ".ln_context" / "store.sqlite3")


@pytest.fixture
def stage(path: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(path, declared_roles=())
    try:
        yield built
    finally:
        built.close()


def _declare(stage: SurfaceStage, *names: str) -> Dict[str, Any]:
    answer = stage.write.declare_roles({"role_names": list(names)})
    assert answer["ok"], answer
    return dict(answer)


def _with(value: str) -> Any:
    return lambda definition: replace(definition, consultation=value)


# ------------------------------------------------------------ 고지는 걷혔다

_RETIRED_NOTICE = "guidance_consultation_due"


@pytest.mark.parametrize("consultation", ["none", "kept", "edited"])
def test_declare_roles_carries_no_consultation_notice_in_any_context(
    stage: SurfaceStage, path: str, consultation: str,
) -> None:
    """상담은 설치기의 실행 끝이 한 번 묻는다 — 역할 선언의 답은 칸이 무엇이든, 새 context 뒤에도 고지를 싣지 않는다."""
    if consultation != "none":
        lay(path, _with(consultation))
    for roles in (("designer",), ("implementer",), ("designer",)):
        answer = _declare(stage, *roles)
        assert notices_of(answer, _RETIRED_NOTICE) == ()
        assert "consultation_due" not in answer["result"]
    stage.number_of("a generation", GENERATION, ROOT_NODE_NO)
    CompactionMark.beside(path).stamp(2_000_000_000.0)
    assert notices_of(_declare(stage, "designer"), _RETIRED_NOTICE) == ()


def test_the_notice_kind_is_gone_from_the_vocabulary() -> None:
    from lncontext import interface_text

    assert _RETIRED_NOTICE not in interface_text.NOTICE_KIND_TOKENS
    assert not hasattr(interface_text, "NOTICE_GUIDANCE_CONSULTATION_DUE")


# ------------------------------------------------------------ template


def test_the_templates_are_the_files_and_every_one_passes_the_apply_s_check() -> None:
    assert template_names() == ("software_design", "project", "research")
    for one in templates():
        assert one.definition.chain_faults() == () and one.title
        assert one.definition.consultation == "none"
        written = {stage for role in one.definition.roles for stage in role.writes}
        in_use = {stage.stage_id for stage in one.definition.stages[1:] if stage.retirement is None}
        assert in_use <= written | {ids.POTENTIAL_PROBLEM_REFLECTION_ID}, one.name
        assert any(role.orders_work for role in one.definition.roles), one.name
        for guide in one.guides.values():
            assert set(_ids_in(guide)) <= set(one.definition.stage_ids()), one.name


def _ids_in(guide: str) -> List[str]:
    from lncontextservice.surface.stage_guides import named_stages

    return list(named_stages(guide))


def test_the_default_template_is_the_product_s_definition_letter_for_letter() -> None:
    assert template_of(DEFAULT_TEMPLATE).definition.canonical_text() == PRODUCT_DEFINITION.canonical_text()


def test_no_two_templates_give_one_id_to_two_stages() -> None:
    seen: Dict[str, str] = {}
    for one in templates():
        for stage in one.definition.stages:
            assert seen.setdefault(stage.stage_id, stage.name) == stage.name
    assert set(template_guides()) & set(PRODUCT_DEFINITION.stage_ids()) == set()


def _of(name: str) -> StageDefinition:
    return template_of(name).definition


@pytest.mark.parametrize("name, chain", [
    ("project", ["goal", "plan", "execution", "check", "retrospective"]),
    ("research", ["question", "method", "observation", "conclusion"]),
])
def test_a_store_of_a_template_works_in_its_own_stages_and_texts(tmp_path: Path, name: str, chain: List[str]) -> None:
    stage = SurfaceStage(str(tmp_path / f"{name}.sqlite3"), initial_definition=_of(name), declared_roles=())
    try:
        division = _of(name).stages[1].name
        with stage.another_writer():
            parent = stage.number_of("첫 구분", division, ROOT_NODE_NO)
            top = parent
            for one in chain[:-1]:
                parent = stage.number_of(one, one, parent)
                top = parent if one == chain[0] else top
            closed = stage.plant(chain[-1], chain[-1], parent, verdict="done")
        assert closed["ok"], closed
        assert stage.read.get_unresolved_leaves({"subtree_root_no": top})["result"]["empty_flag"] is True
        first_role = _of(name).roles[0].name
        stage.new_reading_context()  # 재료를 누인 호출자에게 보인 글은 이 문맥의 것이 아니다
        guides = stage.write.declare_roles({"role_names": [first_role]})["result"]["stage_guides"]
        own = next(row for row in guides if chain[0] in row["stage_names"])
        assert own["source_tag"] == "follows" and own["text"].startswith(("A goal is", "A question is"))
        assert not any("**" in row["text"] for row in guides)
    finally:
        stage.close()


@pytest.mark.parametrize("name, designs, others", [
    ("project", ["goal", "plan"], ["execution", "check", "retrospective"]),
    ("research", ["question", "method"], ["observation", "conclusion"]),
])
def test_an_over_long_body_is_divided_in_the_designs_of_a_template_only(
    tmp_path: Path, name: str, designs: List[str], others: List[str],
) -> None:
    """어느 stage 가 설계자의 것인지는 그 저장소의 정의가 정한다."""
    stage = SurfaceStage(str(tmp_path / f"{name}.sqlite3"), initial_definition=_of(name), declared_roles=())
    try:
        specs = {spec.name: spec for spec in build_catalog(stage.assembly)}
        for one, case in [(tag, "body_too_long") for tag in designs] + [(tag, "arg_too_long") for tag in others]:
            answer = specs["create_draft"].call({
                "summary_text": "넘는 본문", "body_text": "가" * 901, "stage_name": one, "parent_no": ROOT_NODE_NO})
            [fault] = answer["rejection"]["faults"]
            assert fault[MANUAL_KEY] == case_paragraph(case), one
    finally:
        stage.close()


def test_a_template_that_is_not_there_names_the_ones_that_are() -> None:
    with pytest.raises(KeyError, match="software_design, project, research"):
        template_of("novel")
