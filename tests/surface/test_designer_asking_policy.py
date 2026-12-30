"""설계자가 사람에게 올리는 법의 정책 — 파일의 두 칸과 층, 값마다의 글, 역할 선언의 답.

과녁: 1) 두 칸의 값과 기본값, 코드 기본 → 전역 → 지역의 겹침과 출처, 깨진 파일의 실패 2) 값마다의 글
3) 설계자에게만, 이 문맥에 한 번, 값이 바뀌면 다시 4) 전역 자리를 넘긴 조립과 안 넘긴 조립, 두 여는 자리.
"""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional

import pytest
from stage_definition_stage import lay
from surface_stage import GENERATION, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_of
from lncontext.body.stage_definition import CustomText
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.designer_asking_policy import (
    APPROVAL_TOKENS,
    ASK_TOKENS,
    POLICY_FILE_NAME,
    DesignerAskingPolicy,
)
from lnsettings.layered_policy import MAX_POLICY_BYTES, LayeredPolicyError
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.designer_asking import DESIGNER_ASKING_POLICY, asking_text
from lncontextservice.surface.stage_guides import STAGE_GUIDES

ALWAYS = (
    "Lay each thing you put to the person at once in an open same-stage sibling of the design, with the choices compared, and show "
    "every one still open before you end."
)
ASK = {
    "together_at_end": "Design the rest first, then put all of them to the person together.",
    "each_as_met": "Put each to the person when you meet it and design nothing further until they answer.",
}
APPROVAL = {
    "explicit_only": "Only what the person chose is settled: until then commit no design that settles it.",
    "unless_denied": (
        "Recommend one; when the person's next message after seeing it does not deny it, design on it, writing that it passed "
        "without denial and never as a decision. No message is not an answer. Frontier research and narrowing a decision never "
        "pass so."
    ),
}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


@pytest.fixture
def path(home: Path) -> str:
    return str(home / "store.sqlite3")


@pytest.fixture
def everyone(tmp_path: Path) -> Path:
    """전역 층의 파일 자리 — 쓰기 전에는 없다."""
    return tmp_path / "profile" / POLICY_FILE_NAME


@pytest.fixture
def stage(path: str, everyone: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(path, declared_roles=(), global_asking_policy=everyone)
    try:
        yield built
    finally:
        built.close()


def _set(place: Path, **values: Any) -> None:
    place.parent.mkdir(parents=True, exist_ok=True)
    place.write_text(json.dumps(values), encoding="utf-8")


def _beside(path: str) -> Path:
    return Path(path).parent / POLICY_FILE_NAME


def _declared(stage: SurfaceStage, *names: str) -> Dict[str, Any]:
    answer = stage.write.declare_roles({"role_names": list(names)})
    assert answer["ok"], answer
    return dict(answer["result"])


def _row(stage: SurfaceStage, *names: str) -> Optional[Mapping[str, Any]]:
    return _declared(stage, *names).get(DESIGNER_ASKING_POLICY)


def _new_context(stage: SurfaceStage, path: str, at: float) -> None:
    stage.number_of("a generation", GENERATION, ROOT_NODE_NO)
    CompactionMark.beside(path).stamp(at)


# ------------------------------------------------------------ 파일의 두 칸과 층


def test_without_a_file_the_defaults_of_the_code_stand(path: str, everyone: Path) -> None:
    for policy in (DesignerAskingPolicy.beside(path), DesignerAskingPolicy.beside(path, everyone)):
        assert (policy.ask_when, policy.approval_when) == ("together_at_end", "explicit_only")
        assert dict(policy.sources) == {"ask_when": "code", "approval_when": "code"}


@pytest.mark.parametrize("ask, approval", list(product(ASK_TOKENS, APPROVAL_TOKENS)))
def test_each_value_is_read_from_the_file_beside_the_store(path: str, ask: str, approval: str) -> None:
    _set(_beside(path), ask_when=ask, approval_when=approval)
    policy = DesignerAskingPolicy.beside(path)
    assert (policy.ask_when, policy.approval_when) == (ask, approval)
    assert set(policy.sources.values()) == {"local"}


def test_the_later_layer_wins_key_by_key(path: str, everyone: Path) -> None:
    _set(everyone, ask_when="each_as_met", approval_when="unless_denied")
    policy = DesignerAskingPolicy.beside(path, everyone)
    assert (policy.ask_when, policy.approval_when) == ("each_as_met", "unless_denied")
    assert set(policy.sources.values()) == {"global"}

    _set(_beside(path), approval_when="explicit_only")
    policy = DesignerAskingPolicy.beside(path, everyone)
    assert (policy.ask_when, policy.approval_when) == ("each_as_met", "explicit_only")
    assert dict(policy.sources) == {"ask_when": "global", "approval_when": "local"}
    # 전역 자리를 넘기지 않으면 그 층이 없다.
    assert DesignerAskingPolicy.beside(path).ask_when == "together_at_end"


@pytest.mark.parametrize("database", [None, "", ":memory:"])
def test_a_store_that_is_no_file_has_no_local_layer(
    database: Optional[str], everyone: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    _set(tmp_path / POLICY_FILE_NAME, ask_when="each_as_met")
    assert DesignerAskingPolicy.beside(database).ask_when == "together_at_end"
    _set(everyone, ask_when="each_as_met")
    assert DesignerAskingPolicy.beside(database, everyone).sources["ask_when"] == "global"


BROKEN = [
    ("{broken", "unreadable"),
    ("[]", "not a JSON object"),
    ('{"typo": 1}', "unknown fields ['typo']"),
    ('{"ask_when": "never"}', "ask_when must be one of"),
    ('{"approval_when": 1}', "approval_when must be one of"),
    ('{"ask_when": ["each_as_met"]}', "ask_when must be one of"),
    (" " * (MAX_POLICY_BYTES + 1), "byte limit"),
]


@pytest.mark.parametrize("raw, why", BROKEN)
@pytest.mark.parametrize("layer", ["global", "local"])
def test_a_broken_file_fails_naming_its_layer_and_its_path(
    path: str, everyone: Path, layer: str, raw: str, why: str,
) -> None:
    place = everyone if layer == "global" else _beside(path)
    place.parent.mkdir(parents=True, exist_ok=True)
    place.write_text(raw, encoding="utf-8")
    with pytest.raises(LayeredPolicyError) as refused:
        DesignerAskingPolicy.beside(path, everyone)
    said = str(refused.value)
    assert said.startswith(f"{layer} designer asking policy {place}: ") and why in said


# ------------------------------------------------------------ 값마다의 글


@pytest.mark.parametrize("ask, approval", list(product(ASK_TOKENS, APPROVAL_TOKENS)))
def test_the_text_is_the_standing_sentence_and_those_of_the_two_values(ask: str, approval: str) -> None:
    said = asking_text(DesignerAskingPolicy(ask_when=ask, approval_when=approval))
    assert said == f"{ALWAYS} {ASK[ask]} {APPROVAL[approval]}"


# ------------------------------------------------------------ 역할 선언의 답


def test_a_designer_is_told_once_in_a_context_and_again_after_compaction(stage: SurfaceStage, path: str) -> None:
    assert _row(stage, "designer") == {
        "ask_when": "together_at_end", "approval_when": "explicit_only",
        "text": f"{ALWAYS} {ASK['together_at_end']} {APPROVAL['explicit_only']}",
    }
    assert _row(stage, "designer") is None
    assert _row(stage, "implementer") is None and _row(stage, "designer") is None

    _new_context(stage, path, 2_000_000_000.0)
    assert _row(stage, "designer") is not None


def test_a_changed_value_is_told_at_the_next_declaration_without_a_restart(stage: SurfaceStage, path: str) -> None:
    assert _row(stage, "designer") is not None
    _set(_beside(path), approval_when="unless_denied")
    row = _row(stage, "designer")
    assert row is not None and row["approval_when"] == "unless_denied" and APPROVAL["unless_denied"] in row["text"]
    assert _row(stage, "designer") is None


def test_no_other_role_and_no_empty_declaration_is_told(stage: SurfaceStage) -> None:
    for names in ((), ("implementer",), ("reviewer",), ("implementer", "reviewer")):
        assert DESIGNER_ASKING_POLICY not in _declared(stage, *names)
    assert _row(stage, "reviewer", "designer") is not None


@pytest.mark.parametrize("name", ["project", "research"])
def test_a_store_of_a_template_tells_its_designer_the_same(tmp_path: Path, name: str) -> None:
    definition = template_of(name).definition
    stage = SurfaceStage(str(tmp_path / f"{name}.sqlite3"), initial_definition=definition, declared_roles=())
    try:
        told: List[str] = []
        for role in definition.roles:
            stage.new_reading_context()
            row = _row(stage, role.name)
            if row is not None:
                told.append(role.name)
                assert str(row["text"]).startswith(ALWAYS)
        assert told == [role.name for role in definition.roles if role.orders_work]
    finally:
        stage.close()


def test_a_stage_with_a_text_of_its_own_still_brings_it_and_its_base_is_not_changed(stage: SurfaceStage, path: str) -> None:
    from dataclasses import replace

    from lncontextservice.surface.stage_guides import digest_of, followed_template

    base = digest_of(followed_template(stage.assembly.process_definition(), ids.CONCEPT_ID))
    lay(path, lambda one: replace(one, custom_texts={ids.CONCEPT_ID: CustomText("우리의 글", base)}))
    result = _declared(stage, "designer")
    assert str(result[DESIGNER_ASKING_POLICY]["text"]).startswith(ALWAYS)
    _set(_beside(path), ask_when="each_as_met")
    _new_context(stage, path, 2_000_000_000.0)
    again = _declared(stage, "designer")
    own = next(row for row in again[STAGE_GUIDES] if row["text"] == "우리의 글")
    assert "base_changed_flag" not in own and again[DESIGNER_ASKING_POLICY]["ask_when"] == "each_as_met"


def test_a_broken_file_ends_a_designer_s_declaration_with_nothing_changed(stage: SurfaceStage, path: str) -> None:
    _declared(stage, "implementer")
    _beside(path).write_text('{"ask_when": "never"}', encoding="utf-8")
    with pytest.raises(LayeredPolicyError, match="local designer asking policy"):
        stage.write.declare_roles({"role_names": ["designer"]})
    refused = stage.write.create_draft(
        {"summary_text": "세대", "body_text": "본문", "stage_name": GENERATION, "parent_no": ROOT_NODE_NO})
    assert refused["ok"] is False
    # 설계하지 않는 역할의 선언은 그 파일을 읽지 않는다.
    assert _declared(stage, "reviewer")["role_names"] == ["reviewer"]
    _beside(path).unlink()
    assert _row(stage, "designer") is not None


# ------------------------------------------------------------ 전역 층의 자리


def test_the_global_file_given_to_the_assembly_is_read_and_the_store_s_wins(
    stage: SurfaceStage, path: str, everyone: Path,
) -> None:
    _set(everyone, ask_when="each_as_met", approval_when="unless_denied")
    row = _row(stage, "designer")
    assert row is not None and (row["ask_when"], row["approval_when"]) == ("each_as_met", "unless_denied")
    _set(_beside(path), ask_when="together_at_end")
    row = _row(stage, "designer")
    assert row is not None and (row["ask_when"], row["approval_when"]) == ("together_at_end", "unless_denied")


def test_an_assembly_given_no_global_file_reads_none(
    path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hermes 의 조립이 서는 꼴 — 프로필 홈에 파일이 있어도 읽지 않는다."""
    monkeypatch.setenv("LN_CONTEXT_PROFILE_HOME", str(tmp_path / "profile"))
    _set(tmp_path / "profile" / POLICY_FILE_NAME, ask_when="each_as_met")
    stage = SurfaceStage(path, declared_roles=())
    try:
        row = _row(stage, "designer")
        assert row is not None and row["ask_when"] == "together_at_end"
    finally:
        stage.close()


def test_the_direct_server_reads_the_place_once_and_hands_it_to_both_openings() -> None:
    """직접 서버와 그 저장소의 소유자가 같은 자리를 한 번씩 읽어 넘긴다 — 소스로 본다.

    선 저장소는 소유자 프로세스가 연다: 소유자가 프로필 홈에서 그 자리를 한 번 읽어 열기에 넘긴다.
    늦게 찾는 저장소의 부재 상태는 직접 서버가 한 번 읽어 넘긴다.
    """
    src = Path(__file__).resolve().parents[2] / "src/lncontextservice"
    source = (src / "surface/mcp_server.py").read_text(encoding="utf-8")
    assert source.count("global_asking_policy = global_policy_path(profile_home_from_environment())") == 1
    assert source.count("global_asking_policy=global_asking_policy,") == 1
    owner = (src / "access/direct_owner_service.py").read_text(encoding="utf-8")
    assert owner.count("global_policy_path(profile_home)") == 1
