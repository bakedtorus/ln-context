"""주입 — epoch당 한 번 조립·매 턴 같은 system 문면, 실패해도 턴은 산다.

과녁 열둘: **epoch당 한 번 조립해 같은 바이트를 낸다** · **Hermes warm-up은
스킬 전문을 반드시 싣고 계산 좌표는 관련 요청 뒤 도구가 연다** · **저장소 없는 프로젝트에는 «없다 +
세우는 한 줄»을 낸다**(부재는 상태이지만 침묵은 초기화의 문을 닫는다) · **그 한
줄은 설치기의 조립 함수에서 온다**(빈 표면 서버의 거절과 같은 자리) ·
**부재 고지는 system 계약으로 지속하지 않는다** · **부재 고지도
세션당 한 번이다** · **실행위치를 못 물으면 ``getcwd`` 로
강등하지 않는다**(남의 프로젝트를 연다) · **조립이 실패해도 턴은 살고 일지에 크게
남는다** · **실패한 턴도 첫 턴을 쓴다**(매 턴 발견 스윕을 안 붙인다) · **등록된 훅이
``{"context": …, "target": "system_prompt"}`` 로 낸다** · **훅 바깥의 사고도
턴을 안 깬다** · **사본은 부모의 epoch 문면을 안 물려받는다**.
"""

from __future__ import annotations

import copy
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator, Optional

import pytest
from hook_stage import HookStage
from host_stage import FakeHostContext, agent_stub
from write_stage import CONCEPT, STRUCTURE

from lncontextservice.hooks.session_lineage import SessionLineageFile
from lncontextservice.hooks.supply_request import SupplyScope
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.session_supply_notice import (
    BOUNDARY_NOTE,
    FRAME,
    OPEN_WORK_HEADER,
)
from lninstallbase.installer_names import help_command
from lninstallbase.locations import InstallerLocations
from lncontext.interface_text import NOTICE_CONTEXT_EPOCH_CLEARED, text as catalog_text
from lnhermes import register
from lnhermes.cold_start_supply import ColdStartSupply
from lnhermes.project_founding import (
    ABSENCE_FACT,
    CONSENT_INSTRUCTION,
    LAST_STEP,
    founding_command,
)
from lnhermes.plugin_registration import (
    INJECTION_HOOK,
    INJECTION_TARGET,
    INJECTION_TARGET_KEY,
)
from lnhermes.plugin_skill import PluginSkillError, warm_up_manual
from lnhermes.window_context_engine import WindowContextEngine


@pytest.fixture()
def stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[HookStage]:
    """실 저장소 하나 — 훅 시험과 **같은 무대**를 쓴다(무대가 둘이면 하나가 낡는다)."""
    built = HookStage(tmp_path / "project")
    concept = built.plant("세션 연속 공급", CONCEPT)
    built.plant("어댑터 배선", STRUCTURE, concept)
    try:
        yield built
    finally:
        built.close()


def _engine_at(stage: HookStage, session_id: str) -> WindowContextEngine:
    """호스트가 이 프로젝트에서 도는 판을 세운다."""
    agent_stub().cwd = str(stage.root)
    engine = WindowContextEngine()
    engine.on_session_start(session_id, model="qwen", context_length=8000)
    return engine


# ---------------------------------------------------------------------- 주입


def test_epoch_동안_같은_system_문면을_운반한다(stage: HookStage) -> None:
    """system prompt를 턴 사이에 빼거나 바꾸면 prefix cache가 깨진다."""
    engine = _engine_at(stage, "S-첫턴")

    first = engine.supply_for_turn("S-첫턴")
    second = engine.supply_for_turn("S-첫턴")

    assert first is not None
    assert first == warm_up_manual()
    assert "어댑터 배선" not in first
    assert second == first


def test_물리적인_새_세션은_공급과_기실림_리셋을_함께_연다(
    stage: HookStage,
) -> None:
    """세션보다 오래 사는 표면 장부도 모델의 새 문맥과 같은 출발선에 선다."""
    engine = _engine_at(stage, "S-새epoch")
    ledger = stage.bound_ledger("hermes", "S-새epoch", "hermes:S-새epoch")
    ledger.record(41, 1)

    text = engine.supply_for_turn("S-새epoch", is_first_turn=True)

    assert text is not None
    notices = ledger.refreshed()
    assert len(notices) == 1
    # 「장부에서 본문 N건을 걷었다」는 이제 종류 한 칸과 그 계수다.
    assert notices[0].kind == NOTICE_CONTEXT_EPOCH_CLEARED
    assert notices[0].value("bodies_dropped") == 1
    assert ledger.size() == 0


def test_전사를_복원한_resume은_스킬_전문만_복원하고_기실림을_리셋하지_않는다(
    stage: HookStage,
) -> None:
    """엔진은 새로 섰어도 모델 문맥은 기존 epoch의 계속이다."""
    engine = _engine_at(stage, "S-resume")
    ledger = stage.bound_ledger("hermes", "S-resume", "hermes:S-resume")
    ledger.record(41, 1)

    text = engine.supply_for_turn("S-resume", is_first_turn=False)

    assert text == warm_up_manual()
    assert ledger.refreshed() == ()
    assert ledger.size() == 1


def test_제자리_compact는_같은_session_id의_공급을_재무장한다(
    stage: HookStage,
) -> None:
    """session_id가 그대로여도 모델 문맥은 새 epoch다."""
    engine = _engine_at(stage, "S-in-place")
    before = engine.supply_for_turn("S-in-place", is_first_turn=True)
    assert before is not None
    assert engine.supply_for_turn("S-in-place", is_first_turn=False) == before
    ledger = stage.bound_ledger("hermes", "S-in-place", "hermes:S-in-place")
    ledger.record(41, 1)

    engine.on_session_start(
        "S-in-place",
        model="qwen",
        context_length=8000,
        boundary_reason="compression",
        old_session_id="S-in-place",
    )

    after = engine.supply_for_turn("S-in-place", is_first_turn=False)
    assert after is not None
    assert engine.supply_for_turn("S-in-place", is_first_turn=False) == after
    notices = ledger.refreshed()
    assert len(notices) == 1
    # 「장부에서 본문 N건을 걷었다」는 이제 종류 한 칸과 그 계수다.
    assert notices[0].kind == NOTICE_CONTEXT_EPOCH_CLEARED
    assert notices[0].value("bodies_dropped") == 1
    assert ledger.size() == 0


def test_동시_첫_호출도_epoch_공급은_하나만_소비한다(
    stage: HookStage,
) -> None:
    engine = _engine_at(stage, "S-race")

    with ThreadPoolExecutor(max_workers=2) as workers:
        answers = list(
            workers.map(
                lambda _: engine.supply_for_turn(
                    "S-race", is_first_turn=True
                ),
                range(2),
            )
        )

    delivered = [answer for answer in answers if answer is not None]
    assert delivered
    assert len(set(delivered)) == 1
    assert engine.supply_for_turn("S-race", is_first_turn=False) == delivered[0]
    assert stage.journal_text().count("supplied the response boundary") == 1


def test_회전형_compact도_새_session_id를_별도_근거로_삼지_않는다(
    stage: HookStage,
) -> None:
    """회전 여부가 달라도 명시된 compression 경계 하나가 같은 동작을 낸다."""
    engine = _engine_at(stage, "S-parent")
    assert engine.supply_for_turn("S-parent", is_first_turn=True) is not None

    engine.on_session_start(
        "S-child",
        model="qwen",
        context_length=8000,
        boundary_reason="compression",
        old_session_id="S-parent",
    )

    child = engine.supply_for_turn("S-child", is_first_turn=False)
    assert child is not None
    assert engine.supply_for_turn("S-child", is_first_turn=False) == child
    # 명시된 이전·새 ID 와 compression 경계가 함께 왔으므로 계보 간선이 섰다.
    lineage = SessionLineageFile.beside(stage.database_path)
    assert lineage is not None
    walked = lineage.lineage_of(SupplyScope("local", "hermes", "S-child"))
    assert [one.session_id for one in walked.predecessors] == ["S-parent"]
    assert "session lineage S-parent -> S-child" in stage.journal_text()


def test_제자리_compact는_계보를_만들지_않는다(stage: HookStage) -> None:
    """같은 ID 의 compact 는 관측을 유지하고 epoch 만 바꾼다 — 인계 간선이 없다."""
    engine = _engine_at(stage, "S-same")
    assert engine.supply_for_turn("S-same", is_first_turn=True) is not None
    engine.on_session_start(
        "S-same", model="qwen", context_length=8000, boundary_reason="compression",
        old_session_id="S-same",
    )
    assert engine.supply_for_turn("S-same", is_first_turn=False) is not None
    lineage = SessionLineageFile.beside(stage.database_path)
    assert lineage is not None
    assert lineage.lineage_of(SupplyScope("local", "hermes", "S-same")).predecessors == ()


def test_모르는_context_경계는_중복_공급으로_추정하지_않는다(
    stage: HookStage, caplog: pytest.LogCaptureFixture
) -> None:
    engine = _engine_at(stage, "S-unknown")
    assert engine.supply_for_turn("S-unknown", is_first_turn=True) is not None

    with caplog.at_level("WARNING"):
        engine.on_session_start(
            "S-unknown",
            model="qwen",
            context_length=8000,
            boundary_reason="낯선경계",
        )

    assert engine.supply_for_turn("S-unknown", is_first_turn=True) is None
    assert "unknown context boundary cause" in caplog.text


def test_Hermes_system_문면은_스킬_전문을_싣고_계산_좌표를_감춘다(
    stage: HookStage,
) -> None:
    """좌표+금지문은 실측상 새므로 관련 요청 뒤 도구만 좌표를 연다."""
    engine = _engine_at(stage, "S-문면")

    text = engine.supply_for_turn("S-문면")

    assert text is not None
    assert text == warm_up_manual()
    assert FRAME not in text
    assert OPEN_WORK_HEADER not in text
    assert BOUNDARY_NOTE not in text
    assert "어댑터 배선" not in text
    assert "metadata:" not in text
    assert 'tool_call(name="retrieve_nodes"' in text
    assert "For greetings, unrelated requests and casual conversation, answer only the user." in text
    assert "hierarchy(todo)" not in text


def test_스킬_계약을_못_읽으면_좌표만_주입하지_않는다(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """계약 없는 지도는 사용자의 인사를 작업 시작으로 바꾸므로 fail-closed다."""
    monkeypatch.setattr(
        "lnhermes.cold_start_supply.warm_up_manual",
        lambda: (_ for _ in ()).throw(PluginSkillError("표식 손상")),
    )
    engine = _engine_at(stage, "S-계약손상")

    text = engine.supply_for_turn("S-계약손상", is_first_turn=True)

    assert text is None
    assert (
        "injection assembly failed context_epoch=session_start"
        in stage.journal_text()
    )
    assert "PluginSkillError" in stage.journal_text()


def _bare_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_id: str
) -> tuple[WindowContextEngine, Path]:
    """저장소가 없는 프로젝트에서 도는 세션 하나."""
    bare = tmp_path / "bare"
    bare.mkdir()
    agent_stub().cwd = str(bare)
    engine = WindowContextEngine()
    engine.on_session_start(session_id, model="qwen", context_length=8000)
    return engine, bare


def test_저장소가_없으면_없다와_세우는_한_줄을_낸다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """부재를 로그에만 남기면 그 프로젝트는 **누구도 초기화 못 하는** 자리가 된다.

    문면은 넷이다: 사실 · **이번 답변에서 물으라는 지시**(사용자 동의 선행) ·
    실행 가능한 명령 한 줄 · **«실행이 끝이다» 한 절 + 배선 매뉴얼 문패**.

    ★조건절(«필요해지면»)은 안 쓴다: 실측에서 그 문면은 정상 배달되고도 침묵을
    낳았다 — «지금은 아직 그때가 아니다»가 언제나 참이라 무기한 유예가 된다.

    ★종결 절이 없으면 그 자리를 발견 statement 의 «못박아라» 안내가 차지한다:
    실측에서 설치를 마친 에이전트가 «마지막 한 걸음»이라며 mcp_servers 못박기
    항목을 지어내 설정 승인 문턱까지 갔다. 그 처방은 **부정 절을 늘리는 것이
    아니라 설명서를 주는 것**이다 — 문면은 짧게 닫고 상세는 매뉴얼이 진다.
    """
    engine, bare = _bare_engine(tmp_path, monkeypatch, "S-빈터")

    text = engine.supply_for_turn("S-빈터")

    assert text is not None
    assert ABSENCE_FACT in text
    # 세션의 자리를 아는 안내는 그 자리를 이름하고, 명령은 그 자리로 들어간다.
    assert catalog_text("hook.founding.consent_instruction_at", location=str(bare)) in text
    assert CONSENT_INSTRUCTION not in text
    # 시점이 문면에 박혀 있고(유예의 문을 안 연다), 물을 문장이 그대로 실리고,
    # 실행은 동의 뒤에 온다.
    assert "At the end of this reply" in text
    assert "should one be set up there?" in text
    assert "If the user agrees" in text
    assert "when you need it" not in text
    assert founding_command(str(bare)) in text
    # 넷째 줄 — «다음 걸음은 없다» 한 절(발명 방지)과 설명서로 가는 문패 하나.
    assert LAST_STEP in text
    assert "with no further wiring" in text
    assert help_command("agents") in text  # 설명서 문패는 설치기 도움말의 agents 주제다
    # 설명은 매뉴얼의 몫이다 — 문면에 부정 절을 쌓지 않는다.
    assert "do not create" not in text
    assert not (bare / ".ln_context").exists()  # 빈 저장소를 만들지도 않는다


def test_부재_고지의_명령은_설치기의_조립_함수에서_온다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """★재타이핑이면 조립기를 갈아도 문면이 안 바뀐다 — 그 실패를 여기서 잡는다."""
    stamp = "SENTINEL_한_줄 -m 설치기 project"
    monkeypatch.setattr(
        InstallerLocations, "project_command", lambda self: stamp
    )
    engine, _ = _bare_engine(tmp_path, monkeypatch, "S-표식")

    text = engine.supply_for_turn("S-표식")

    assert text is not None
    assert stamp in text


def test_부재_고지는_지도의_화행을_안_빌린다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """지도=정보 ⊥ 부재 고지=조건부 지시.

    한 문면에 «세워라»와 «이건 힌트다»가 같이 서면 받는 쪽이 어느 쪽으로도 못
    읽는다 — 그래서 부재 고지는 지도의 머리글·꼬리글을 쓰지 않는다.
    """
    engine, _ = _bare_engine(tmp_path, monkeypatch, "S-화행")

    text = engine.supply_for_turn("S-화행")

    assert text is not None
    assert FRAME not in text
    assert warm_up_manual() not in text
    assert "힌트" not in text


def test_부재_고지도_세션당_한_번이다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """첫 턴 장부는 부재에도 그대로 — 매 턴 넣으면 창이 같은 말로 찬다.

    ★**억제를 지는 것은 이 장부이지 문면이 아니다**: 문면이 조건절로 자기를
    억제하면 무기한 유예가 되므로(위 시험의 그 실측), 문면은 한 번을 분명히
    말하고 «매번 조르지 않기»는 여기서 닫힌다.
    """
    engine, _ = _bare_engine(tmp_path, monkeypatch, "S-한번")

    first = engine.supply_for_turn("S-한번")
    second = engine.supply_for_turn("S-한번")

    assert first is not None
    assert second is None


def test_실행위치를_못_물으면_getcwd로_강등하지_않는다(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """앞 세대 실측: 위치가 안 못박힌 자리에서 프로세스 cwd 는 프로젝트가 아니다."""
    stub = agent_stub()
    stub.cwd = None
    monkeypatch.setattr(os, "getcwd", lambda: str(stage.root))
    engine = WindowContextEngine()
    engine.on_session_start("S-무위치", model="qwen", context_length=8000)

    assert engine.supply_for_turn("S-무위치") is None
    # 호스트에게 묻기는 했다 — 그리고 묻는 자리는 **셋**이다: 세션 시작이
    # «어느 저장소에 붙나»를 정할 때(:mod:`~lnhermes.session_store`) 한 번,
    # 턴이 세션의 자리를 따라갈 때 한 번, 첫 턴의 주입 조립이 제
    # 자리를 찾을 때 한 번. 셋 다 같은 답(None)을 받고 같은 규율로 강등을 거부한다.
    assert stub.cwd_calls == 3


def test_조립이_실패해도_턴은_살고_일지에_크게_남는다(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Exploding:
        def __init__(self, *_: object, **__: object) -> None:
            pass

        def text(self) -> str:
            raise RuntimeError("응답 경계를 못 세웠다")

    monkeypatch.setattr(
        "lnhermes.cold_start_supply.HermesWarmUpNotice", Exploding
    )
    engine = _engine_at(stage, "S-사고")

    assert engine.supply_for_turn("S-사고") is None
    assert (
        "pre_llm_call injection assembly failed" in stage.journal_text()
    )
    assert "RuntimeError" in stage.journal_text()


def test_실패한_턴도_첫_턴을_쓴다() -> None:
    """성공했을 때만 표시하면 저장소 없는 프로젝트에서 **매 턴 발견 스윕**이 붙는다."""
    asked = []

    def cwd() -> str:
        asked.append(1)
        return ""

    supply = ColdStartSupply(cwd_resolver=cwd)

    assert supply.text_for("S") is None
    assert supply.text_for("S") is None
    assert len(asked) == 1


def test_첫_턴_장부도_상한을_넘으면_오래된_것부터_잊는다() -> None:
    asked = []

    def cwd() -> str:
        asked.append(1)
        return ""

    supply = ColdStartSupply(cwd_resolver=cwd, cap=2)
    for session in ("A", "B", "C"):
        supply.text_for(session)

    supply.text_for("C")  # 아직 장부에 있다 — 다시 안 쓴다.
    supply.text_for("A")  # 축출됐다 — 새 첫 턴이 된다.

    assert supply.claimed() == 2
    assert len(asked) == 4


def test_세션_없이_와도_한_세션으로_접힌다() -> None:
    """``session_id`` 가 안 오는 자리에서도 매 턴 주입되지 않는다."""
    asked = []

    def cwd() -> str:
        asked.append(1)
        return ""

    supply = ColdStartSupply(cwd_resolver=cwd)
    supply.text_for("")
    supply.text_for("")

    assert len(asked) == 1


def test_주입은_네트워크를_안_문다(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """지도는 그래프 계산이고 목록은 파일이다 — 임베더의 좌석이 없다."""

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("주입이 네트워크를 열었다")

    engine = _engine_at(stage, "S-무네트워크")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)

    assert engine.supply_for_turn("S-무네트워크") is not None


def test_사본은_부모의_epoch_문면을_안_물려받는다(stage: HookStage) -> None:
    """사본은 부모 문면 재사용이 아니라 제 epoch 조립에서 시작한다."""
    parent = _engine_at(stage, "S-장부")
    assert parent.supply_for_turn("S-장부") is not None

    child = copy.deepcopy(parent)

    assert parent.supply_for_turn("S-장부") is not None
    assert child.supply_for_turn("S-장부") is not None


# ------------------------------------------------------------------ 등록된 훅


def test_등록된_훅이_system_prompt_대상으로_매_턴_같이_낸다(
    stage: HookStage,
) -> None:
    ctx = FakeHostContext()
    register(ctx)
    engine = ctx.engines[0]
    agent_stub().cwd = str(stage.root)
    engine.on_session_start("S-훅", model="qwen", context_length=8000)
    hook = ctx.hook(INJECTION_HOOK)

    answered = hook(
        user_message="뭐 하고 있었지",
        session_id="S-훅",
        is_first_turn=True,
    )
    again = hook(
        user_message="다음", session_id="S-훅", is_first_turn=False
    )

    assert answered is not None
    assert answered["context"] == warm_up_manual()
    assert "어댑터 배선" not in answered["context"]
    assert answered[INJECTION_TARGET_KEY] == INJECTION_TARGET
    assert again == answered


def test_등록된_훅은_호스트의_resume_사실을_엔진에_전달한다(
    stage: HookStage,
) -> None:
    ctx = FakeHostContext()
    register(ctx)
    engine = ctx.engines[0]
    agent_stub().cwd = str(stage.root)
    engine.on_session_start("S-재개", model="qwen", context_length=8000)

    answered = ctx.hook(INJECTION_HOOK)(
        user_message="계속하자",
        session_id="S-재개",
        is_first_turn=False,
    )

    assert answered is not None
    assert answered["context"] == warm_up_manual()
    assert answered[INJECTION_TARGET_KEY] == INJECTION_TARGET


def test_훅_바깥의_사고도_턴을_안_깬다(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """라우팅처럼 조립기 **밖**에서 나는 사고까지 호스트의 턴에 튀면 안 된다."""
    ctx = FakeHostContext()
    register(ctx)

    def explode(_: Optional[str] = None) -> None:
        raise RuntimeError("세션 표가 깨졌다")

    monkeypatch.setattr(
        WindowContextEngine.registry(), "hold_exact", explode
    )

    assert ctx.hook(INJECTION_HOOK)(session_id="S-사고") is None


def test_주입_자리는_저장소_발견을_훅과_같은_길로_한다(stage: HookStage) -> None:
    """발견이 갈리면 훅이 적은 관측을 주입이 못 본다 — 같은 문을 쓴다."""
    found = HookSite.beneath(str(stage.root))

    assert found is not None
    assert found.database_path() == stage.database_path
