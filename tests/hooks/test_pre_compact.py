"""PreCompact 훅 — 압축기에게 «무엇을 남기고 무엇을 접을지»를 평문으로 지시한다.

과녁 여섯: **경계는 앵커로 지시된다**(시각을 계산해 주면 압축기의 좌표계와 갈려
겉돈다) · **경계 이후는 원형 보존·이전은 번호 지칭으로 접기** · **도구 호출 산출은
상시 접기** · **등재가 없던 세션은 그 항이 조건절로 후퇴한다**(실패가 아니다) ·
**열린 일은 보존 재료로 동반하되 완료 판정은 안 싣는다** · **지도가 비어도 경계
지시는 나간다**(자매 화행과 갈리는 자리 — 재료가 가장 날것인 세션에서 지시가
사라지면 안 된다).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT, STRUCTURE

from lncontextservice.hooks import pre_compact
from lncontextservice.hooks.preservation_notice import (
    NO_MATERIAL_NOTE,
    REGISTRATION_ANCHORS,
)


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _run(stage: HookStage, trigger: str = "manual") -> int:
    return pre_compact.run_hook(
        pre_compact.HOOK_NAME,
        pre_compact.handle,
        stage.payload(hook_event_name="PreCompact", trigger=trigger),
    )


def test_등재류_도구_이름이_경계의_앵커로_나간다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """이름은 대화 안에 문자 그대로 있다 — 좌표계가 하나다."""
    stage.plant("concept", CONCEPT)

    assert _run(stage) == 0

    written = capsys.readouterr().out
    for anchor in REGISTRATION_ANCHORS:
        assert anchor in written
    assert "mcp__" in written  # 전사에서 보이는 다른 꼴도 함께 말한다.


def test_지금_문과_옛_문이_함께_앵커로_선다() -> None:
    """이름이 갈린 뒤에도 옛 전사의 경계를 잃지 않는다.

    앵커는 대화 안에 문자 그대로 있는 것이라, 은퇴한 이름을 지우면 그 이름으로
    적힌 옛 대화에서 «마지막 문서화»가 사라진다.
    """
    for standing in (
        "commit_draft",
        "modify_and_commit_draft",
        "commit_draft_as_verdict",
        "modify_and_commit_draft_as_verdict",
        "supersede_node_by_newer_leaf",
        "export_to_backup",
    ):
        assert standing in REGISTRATION_ANCHORS
    for retired in (
        "register_reserved_item",
        "register_edited_item",
        "register_item",
        "supersede_with_existing",
        "export_backup",
    ):
        assert retired in REGISTRATION_ANCHORS


def test_이후는_원형_보존_이전은_번호_지칭(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    stage.plant("concept", CONCEPT)

    _run(stage)

    written = capsys.readouterr().out
    assert "after" in written and "verbatim" in written
    assert "node numbers that were committed" in written


def test_도구_호출의_산출은_상시로_접는다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """복원 가능하므로 경계와 무관하게 접힌다."""
    stage.plant("concept", CONCEPT)

    _run(stage)

    assert "fold it every time" in capsys.readouterr().out


def test_등재가_없던_세션은_조건절로_후퇴한다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """훅은 전사를 안 읽으므로 경계 부재를 미리 모른다 — 압축기가 판정한다."""
    stage.plant("concept", CONCEPT)

    _run(stage)

    written = capsys.readouterr().out
    assert "no commit-class call in this conversation" in written
    assert "skip this point" in written


def test_열린_일은_동반하되_완료_판정은_없다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    concept = stage.plant("세션 연속 공급", CONCEPT)
    stage.plant("주입 골격", STRUCTURE, concept)

    _run(stage)

    written = capsys.readouterr().out
    assert "주입 골격" in written
    assert "done" not in written
    assert "Never mark anything absent from the list as finished" in written


def test_지도가_비어도_경계_지시는_나간다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """자매 화행과 갈리는 자리 — 여기서 함께 삼키면 지시가 통째로 사라진다."""
    assert _run(stage) == 0

    written = capsys.readouterr().out
    assert REGISTRATION_ANCHORS[0] in written
    assert NO_MATERIAL_NOTE in written


def test_평문이다_JSON이_아니다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    """실측: 요약문 안에 들어가는 채널은 평문 stdout 하나다."""
    stage.plant("concept", CONCEPT)

    _run(stage)

    written = capsys.readouterr().out.strip()
    assert written
    with pytest.raises(ValueError):
        json.loads(written)


def test_저장소가_없으면_출력_없이_나간다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()

    code = pre_compact.run_hook(
        pre_compact.HOOK_NAME,
        pre_compact.handle,
        json.dumps({"cwd": str(bare), "trigger": "auto"}),
    )

    assert code == 0
    assert capsys.readouterr().out == ""


def test_trigger는_일지에_남는다(stage: HookStage) -> None:
    """``auto`` 가 같은 꼴로 오는지는 아직 안 재 봤다 — 관측이 그 답을 낸다."""
    stage.plant("concept", CONCEPT)

    _run(stage, trigger="auto")

    assert "trigger='auto'" in stage.journal_text()
