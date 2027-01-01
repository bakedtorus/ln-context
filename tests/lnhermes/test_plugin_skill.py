"""플러그인 스킬 — 설명서 정본 전체가 모든 warm-up에 실린다."""

from __future__ import annotations

from pathlib import Path

import pytest

from stage_definition_stage import in_names

from lncontextservice.plugin_skill import (
    role_guidance,
    MANUAL_MAX_CHARS,
    RUNTIME_END,
    RUNTIME_MAX_CHARS,
    RUNTIME_START,
    PluginSkillError,
    extract_runtime_contract,
    skill_text,
    warm_up_manual,
    mcp_instructions,
    references_directory,
    HERMES_RESOURCE,
    MCP_GUIDANCE_RESOURCE,
)


def test_common_manual_excludes_metadata_and_other_host_instructions() -> None:
    full = skill_text()
    manual = warm_up_manual()
    assert "name: ln-context-plugin" in full
    assert "requires_toolsets: [ln_context]" in full
    expected = full.split("\n---\n", 1)[1]
    expected = expected.replace(RUNTIME_START, "").replace(RUNTIME_END, "").strip()
    assert manual == expected
    for internal in ("metadata:", "Hermes", "tool_call(", "SessionStart", "epoch", RUNTIME_START, RUNTIME_END):
        assert internal not in manual


def test_hermes_receives_common_manual_and_its_own_access_guide() -> None:
    from lnhermes.plugin_skill import warm_up_manual as hermes_manual
    common = warm_up_manual()
    specific = hermes_manual()
    assert specific.startswith(common + "\n\n")
    assert specific.count(common) == 1
    assert 'tool_call(name="retrieve_nodes"' in specific
    assert "Session Search" in specific
    assert "SessionStart" not in specific and "MCP" not in specific


def test_unused_host_guide_cannot_break_common_manual(monkeypatch: pytest.MonkeyPatch) -> None:
    from lncontextservice import plugin_skill
    original = plugin_skill._resource_text
    def read(resource: str) -> str:
        if resource == HERMES_RESOURCE:
            raise PluginSkillError("missing Hermes guide")
        return original(resource)
    monkeypatch.setattr(plugin_skill, "_resource_text", read)
    assert warm_up_manual()
    assert mcp_instructions("session-start")
    with pytest.raises(PluginSkillError, match="missing Hermes guide"):
        warm_up_manual("hermes")


@pytest.mark.parametrize(
    "damaged",
    [
        "계약 없음",
        f"{RUNTIME_START}\n본문",
        f"본문\n{RUNTIME_END}",
        f"{RUNTIME_START}\n{RUNTIME_END}",
        f"{RUNTIME_START}\na\n{RUNTIME_END}\n{RUNTIME_END}",
    ],
)
def test_표식이나_본문이_손상되면_강등하지_않는다(damaged: str) -> None:
    with pytest.raises(PluginSkillError):
        extract_runtime_contract(damaged)


def test_실행_계약은_warm_up_예산을_넘을_수_없다() -> None:
    damaged = (
        f"{RUNTIME_START}\n"
        + ("가" * (RUNTIME_MAX_CHARS + 1))
        + f"\n{RUNTIME_END}"
    )

    with pytest.raises(PluginSkillError, match="warm-up budget"):
        extract_runtime_contract(damaged)


def test_스킬_전문은_warm_up_예산을_넘을_수_없다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oversized = (
        f"{RUNTIME_START}\n계약\n{RUNTIME_END}\n"
        + ("가" * (MANUAL_MAX_CHARS + 1))
    )
    monkeypatch.setattr("lncontextservice.plugin_skill.skill_text", lambda: oversized)

    with pytest.raises(
        PluginSkillError, match="skill text is over the warm-up budget"
    ):
        warm_up_manual()


def test_manual_transport_typo_is_refused() -> None:
    with pytest.raises(PluginSkillError, match="unknown manual transport"):
        mcp_instructions("session-strat")


@pytest.mark.parametrize("guidance", ["", "x" * 513])
def test_hook_guidance_is_validated(monkeypatch: pytest.MonkeyPatch, guidance: str) -> None:
    from lncontextservice import plugin_skill
    original = plugin_skill._resource_text
    monkeypatch.setattr(plugin_skill, "_resource_text", lambda resource:
                        guidance if resource == MCP_GUIDANCE_RESOURCE else original(resource))
    with pytest.raises(PluginSkillError):
        mcp_instructions("session-start")


def test_guide_and_common_manual_have_separate_consumers() -> None:
    from lncontextservice.plugin_skill import _resource_text
    guidance = _resource_text(MCP_GUIDANCE_RESOURCE).strip()
    assert mcp_instructions("session-start").startswith(guidance + "\nManual file:")
    assert guidance not in warm_up_manual()


def test_host_supplement_counts_against_output_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    from lncontextservice import plugin_skill
    original = plugin_skill._resource_text
    monkeypatch.setattr(plugin_skill, "_resource_text", lambda resource:
                        "x" * MANUAL_MAX_CHARS if resource == HERMES_RESOURCE else original(resource))
    with pytest.raises(PluginSkillError, match="over the warm-up budget"):
        warm_up_manual("hermes")


def test_broken_frontmatter_is_not_injected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("lncontextservice.plugin_skill.skill_text", lambda:
                        f"---\nname: broken\n{RUNTIME_START}\ncontract\n{RUNTIME_END}")
    with pytest.raises(PluginSkillError, match="frontmatter is not closed"):
        warm_up_manual()


def test_work_by_role_carries_logical_ladder_and_closing_procedure() -> None:
    """역할 지침이 논리 구현·논리 증명과 잘못되거나 추월된 concept·설계를 닫는 순서를 나른다 — 그 글은 역할을
    선언할 때 나가는 역할 지침에 있다: 앞의 것은 구현자 항목에, 닫는 순서는 설계자 항목에."""
    guidance = " ".join(in_names(role_guidance()).split())
    role = guidance.split("**Implementer and tester**", 1)[1] + guidance.split("**Designer**", 1)[1]
    designer = guidance.split("**Designer**", 1)[1].split("**Implementer and tester**", 1)[0]
    # 첫째 — implementation은 논리 구현, integration은 논리 증명이기도 하다.
    assert (
        "`implementation` is also logical implementation, and `integration` logical proof"
        in role
    )
    assert "`implementation` (the propositions the conclusion rests on)" in role
    assert "`integration` (their proof from nodes, code and tests) → `reflection`" in role
    assert "Never park such a finding in an `idea`" in role
    # 둘째 — 잘못되거나 추월된 concept·설계는 사슬로 닫고 새 node로 supersede한다.
    assert "When a concept or design proves wrong or newer work overtakes it, close it" in role
    assert "citing the newer same-stage node; references/shared-work.md" in role
    # 재검토 사슬은 integration으로도 닫힌다 — 근거의 층이 둘이다.
    assert "end in an integration or reflection" in role
    assert "as a new node citing it" in role
    assert "supersede the old node with it before writing under it (references/changing-records.md)" in role
    # 셋째 — 추월된 열린 설계 leaf도 설계자의 안건이다.
    assert (
        "An open design leaf overtaken by newer work is on your agenda too: have its "
        "chain written as above, then supersede it." in designer
    )


def test_implementer_leaves_problem_cases_and_reviewer_turns_them_into_reflections() -> None:
    """구현자는 문제 케이스를 integration에 두고 reflection을 쓰지 않으며, 리뷰어가 그
    케이스와 리뷰 중 찾은 문제를 reflection으로 정리한다."""
    guidance = " ".join(in_names(role_guidance()).split())
    reviewer = guidance.split("**Reviewer**", 1)[1].split("**Designer**", 1)[0]
    implementer = guidance.split("**Implementer and tester**", 1)[1]
    assert "as an `integration` under your work, state in it that it is a problem" in implementer
    assert "Write no reflection (the reviewer does)" in implementer
    assert "do not change the design yourself" in implementer
    assert "Fix within this work a defect your own change made." in implementer
    assert "with `commit_draft` (no verdict)" not in implementer
    assert (
        "Cases marked as problems in the reviewed chain's `integration` nodes, and problems "
        "found in review, go into reflections; design changes are raised from those."
        in reviewer
    )
    assert len(warm_up_manual("hermes")) <= 12_000


def test_the_references_directory_is_the_absolute_place_of_the_topic_files() -> None:
    """the directory is beside the manual, and the manual itself does not name it."""
    directory = Path(references_directory())
    assert directory.is_absolute()
    for topic in ("writing-nodes.md", "changing-records.md"):
        assert (directory / topic).is_file()
    assert str(directory) not in warm_up_manual()


@pytest.mark.parametrize("standing", ["absent", "file"])
def test_a_references_directory_that_cannot_be_read_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, standing: str
) -> None:
    from lncontextservice import plugin_skill
    place = tmp_path / plugin_skill.REFERENCES_RESOURCE
    if standing == "file":
        place.parent.mkdir(parents=True)
        place.write_text("a file where the directory should be", encoding="utf-8")
    monkeypatch.setattr(plugin_skill, "files", lambda _package: tmp_path)
    with pytest.raises(PluginSkillError, match="references directory could not be read"):
        references_directory()
