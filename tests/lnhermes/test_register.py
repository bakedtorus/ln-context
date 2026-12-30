"""등록 — **배선은 셋**이고, 나머지 문은 열려 있어도 안 쓴다.

과녁: **컨텍스트 엔진 하나 · ``pre_llm_call`` 하나 · 표면 도구 열여섯** ·
**v0.2 가 쓰던 나머지 문(커맨드·보조 작업)은 무대가 열어 두어도 안 쓴다**(그래야
«안 썼다»가 «못 썼다»와 갈린다) · **엔진 이름은 호스트 설정이 고르는 그 이름이다** ·
**등록은 호스트도 저장소도 네트워크도 안 문다**(이 파일 전체가 그 증명이다).
"""

from __future__ import annotations

from host_stage import FakeHostContext

from lnhermes import register
from lnhermes.plugin_registration import INJECTION_HOOK
from lnhermes.surface_doors import TOOLSET, default_catalog
from lnhermes.window_context_engine import ENGINE_NAME


def _registered() -> FakeHostContext:
    ctx = FakeHostContext()
    register(ctx)
    return ctx


def test_배선은_엔진_하나와_턴_훅_둘과_도구들이다() -> None:
    ctx = _registered()

    assert len(ctx.engines) == 1
    assert ctx.hook_names() == [INJECTION_HOOK, INJECTION_HOOK]
    # 명사·컨셉의 전용 문 넷이 더해졌다.
    assert len(ctx.tools) == len(default_catalog()) == 45
    assert ctx.wiring_count() == 1 + 2 + 45


def test_미이식_배선은_문이_열려_있어도_안_쓴다() -> None:
    """intake·원장·``/dump_context``·세션 리뷰는 0.3 에 없다."""
    ctx = _registered()

    # 무대가 문을 실제로 갖고 있어야 이 명제가 의미를 갖는다.
    assert hasattr(ctx, "register_command")
    assert hasattr(ctx, "register_auxiliary_task")

    assert ctx.commands == []
    assert ctx.auxiliary_tasks == []


def test_엔진_이름은_호스트_설정이_고르는_그_이름이다() -> None:
    """이름을 바꾸면 «ln_context 를 쓰라»는 설정이 내장 압축기로 떨어진다."""
    ctx = _registered()

    assert ctx.engines[0].name == ENGINE_NAME == "ln_context"


def test_도구는_표면_전수를_한_toolset_으로_낸다() -> None:
    """MCP의 선언 한 벌을 hermes 함수 정의 꼴로만 옮긴다(문면 두 벌 금지)."""
    ctx = _registered()

    catalog = {spec.name: spec for spec in default_catalog()}
    # A person-only door is never a Hermes session's.
    assert {tool["name"] for tool in ctx.tools} == set(catalog)
    for tool in ctx.tools:
        spec = catalog[tool["name"]]
        assert tool["toolset"] == TOOLSET == "ln_context"
        assert tool["description"] == spec.description
        assert tool["schema"] == {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.shape.json_schema(),
        }
        assert callable(tool["handler"])


def test_지연_도구_설명이_문면과_인자_스키마를_잃지_않는다() -> None:
    """현행 hermes registry가 schema를 그대로 내도 tool_describe 재료가 온전하다."""
    ctx = _registered()

    described = {
        tool["name"]: {
            "description": tool["schema"].get("description", ""),
            "parameters": tool["schema"].get("parameters", {}),
        }
        for tool in ctx.tools
    }

    # 명사·컨셉의 전용 문 넷이 더해졌다.
    assert len(described) == 45
    for spec in default_catalog():
        assert described[spec.name]["description"] == spec.description
        assert described[spec.name]["parameters"] == spec.shape.json_schema()


def test_주입_훅은_세션_없이도_턴을_안_깬다() -> None:
    """등록 직후·세션 시작 전에 훅이 와도(순서는 호스트가 정한다) 조용히 ``None``."""
    ctx = _registered()

    answered = ctx.hook(INJECTION_HOOK)(
        user_message="안녕", session_id=None, extra="호스트가 더 준 것"
    )

    assert answered is None
