"""어댑터 시험의 무대 — 가짜 ``agent`` 호스트와 등록을 수집하는 가짜 ``ctx``.

이 층의 계약은 **호스트가 부르는 모양** 그 자체다: 어떤 시그니처로 불리는가,
무엇을 등록하는가, 사본이 어떻게 나는가. 그래서 무대는 호스트를 흉내 내되
**아무것도 채점하지 않는다** — 판정은 시험이 한다.

★**가짜 ``ctx`` 는 안 쓰는 문까지 다 연다**(커맨드·보조 작업). 그래야 «배선은
셋»이 **증명 가능한 명제**가 된다 — 문이 없으면 «안 썼다»와 «못 썼다»가 같은
얼굴이 된다(``register_tool`` 은 이제 셋째 배선이 실제로 쓰는 문이다).

★**호스트 스텁은 프로세스에 한 번만 꽂는다**: :mod:`lnhermes` 는 기반 클래스를
모듈 최상단에서 물기 때문에 import 보다 먼저 서 있어야 하고(그 자리는 conftest),
한 번 선 뒤에는 시험마다 갈아 끼우지 않는다 — 대신 **답을 바꿀 수 있는 손잡이**를
:class:`AgentStub` 이 쥔다.
"""

from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple


class ContextEngine:
    """호스트 기반 클래스의 대역 — 실물이 무엇을 주는지 우리는 안 가정한다.

    ``__init__`` 이 인자를 안 받는 것만이 우리가 아는 계약이다(어댑터가
    ``super.__init__`` 을 부른다).
    """

    def __init__(self) -> None:
        self.host_base_initialised = True


# The plugin key the stage's manifest names, and the entry a fresh stage holds: an embedding address nobody calls.
PLUGIN_KEY = "ln-context"
STAGE_EMBED_HOST = "http://127.0.0.1:1"


def default_hermes_config() -> Dict[str, Any]:
    return {"plugins": {"entries": {PLUGIN_KEY: {"embed_host": STAGE_EMBED_HOST}}}}


class AgentStub:
    """호스트가 아는 사실 둘을 쥔 손잡이 — 시험이 값을 갈아 끼운다."""

    def __init__(self) -> None:
        self.context_length = 0
        self.context_length_calls: List[Dict[str, str]] = []
        self.cwd: Optional[str] = None
        self.cwd_calls = 0
        # 호스트 조회가 터지는 판을 만드는 손잡이(부재·오류는 어댑터가 «모른다»로
        # 답해야 하는 자리다).
        self.context_length_error: Optional[Exception] = None
        self.cwd_error: Optional[Exception] = None
        # Hermes' config.yaml as ``hermes_cli.config`` hands it over, and the path it names.
        self.config: Dict[str, Any] = default_hermes_config()
        self.config_path = "/stage/hermes/config.yaml"
        self.config_loads = 0

    def load_config_readonly(self) -> Dict[str, Any]:
        self.config_loads += 1
        return self.config

    def get_config_path(self) -> str:
        return self.config_path

    # ------------------------------------------------------------ 호스트 표면

    def get_model_context_length(
        self, model: str = "", base_url: str = "", provider: str = ""
    ) -> int:
        self.context_length_calls.append(
            {"model": model, "base_url": base_url, "provider": provider}
        )
        if self.context_length_error is not None:
            raise self.context_length_error
        return self.context_length

    def resolve_context_cwd(self) -> Optional[str]:
        self.cwd_calls += 1
        if self.cwd_error is not None:
            raise self.cwd_error
        return self.cwd


_STUB = AgentStub()


def install_agent_stub() -> AgentStub:
    """``agent`` 패키지를 ``sys.modules`` 에 꽂는다 — **한 번만**, 멱등."""
    if "agent" not in sys.modules:
        agent = ModuleType("agent")
        agent.__path__ = []  # type: ignore[attr-defined]  # 패키지 흉내
        context_engine = ModuleType("agent.context_engine")
        context_engine.ContextEngine = ContextEngine  # type: ignore[attr-defined]
        model_metadata = ModuleType("agent.model_metadata")
        model_metadata.get_model_context_length = (  # type: ignore[attr-defined]
            _STUB.get_model_context_length
        )
        runtime_cwd = ModuleType("agent.runtime_cwd")
        runtime_cwd.resolve_context_cwd = (  # type: ignore[attr-defined]
            _STUB.resolve_context_cwd
        )
        agent.context_engine = context_engine  # type: ignore[attr-defined]
        agent.model_metadata = model_metadata  # type: ignore[attr-defined]
        agent.runtime_cwd = runtime_cwd  # type: ignore[attr-defined]
        sys.modules["agent"] = agent
        sys.modules["agent.context_engine"] = context_engine
        sys.modules["agent.model_metadata"] = model_metadata
        sys.modules["agent.runtime_cwd"] = runtime_cwd
    if "hermes_cli" not in sys.modules:
        hermes_cli = ModuleType("hermes_cli")
        hermes_cli.__path__ = []  # type: ignore[attr-defined]  # 패키지 흉내
        config = ModuleType("hermes_cli.config")
        config.load_config_readonly = lambda: _STUB.load_config_readonly()  # type: ignore[attr-defined]
        config.get_config_path = lambda: _STUB.get_config_path()  # type: ignore[attr-defined]
        hermes_cli.config = config  # type: ignore[attr-defined]
        sys.modules["hermes_cli"] = hermes_cli
        sys.modules["hermes_cli.config"] = config
    return _STUB


def agent_stub() -> AgentStub:
    """꽂혀 있는 손잡이 — 시험은 매번 이것을 초기화해서 쓴다."""
    return _STUB


def reset_agent_stub() -> AgentStub:
    """손잡이를 처음 상태로 — 시험 사이에 답이 새지 않게."""
    _STUB.context_length = 0
    _STUB.context_length_calls.clear()
    _STUB.context_length_error = None
    _STUB.cwd = None
    _STUB.cwd_calls = 0
    _STUB.cwd_error = None
    _STUB.config = default_hermes_config()
    _STUB.config_path = "/stage/hermes/config.yaml"
    _STUB.config_loads = 0
    return _STUB


class FakeHostContext:
    """등록을 수집하는 가짜 ``ctx`` — 호스트가 여는 문을 **전부** 연다."""

    # Hermes hands each plugin's context its manifest; the plugin's settings area is filed under its key.
    manifest = SimpleNamespace(key=PLUGIN_KEY, name=PLUGIN_KEY)

    def __init__(self) -> None:
        self.engines: List[Any] = []
        self.hooks: List[Tuple[str, Any]] = []
        self.commands: List[Tuple[Any, ...]] = []
        self.tools: List[Dict[str, Any]] = []
        self.auxiliary_tasks: List[Dict[str, Any]] = []

    # ------------------------------------------------------------ 등록의 문들

    def register_context_engine(self, engine: Any) -> None:
        self.engines.append(engine)

    def register_hook(self, name: str, handler: Any) -> None:
        self.hooks.append((name, handler))

    def register_command(self, name: str, **fields: Any) -> None:
        self.commands.append((name, fields))

    def register_tool(self, **fields: Any) -> None:
        self.tools.append(fields)

    def register_auxiliary_task(self, **fields: Any) -> None:
        self.auxiliary_tasks.append(fields)

    # ------------------------------------------------------------------ 조회

    def hook_names(self) -> List[str]:
        return [name for name, _ in self.hooks]

    def hook(self, name: str, order: int = 0) -> Any:
        """이 이름으로 *order* 번째에 등록된 핸들러 — 없으면 시험이 그 자리에서 진다.

        ``pre_llm_call`` 에는 warm-up(0)과 턴 앞의 회상(1)이 등록된 차례로 선다.
        """
        found = [handler for hook, handler in self.hooks if hook == name]
        assert len(found) > order, f"{name} 훅이 {len(found)}개 등록됐다"
        return found[order]

    def wiring_count(self) -> int:
        """이 ctx 가 받은 배선 전부의 수 — «딱 둘»의 분모다."""
        return (
            len(self.engines)
            + len(self.hooks)
            + len(self.commands)
            + len(self.tools)
            + len(self.auxiliary_tasks)
        )
