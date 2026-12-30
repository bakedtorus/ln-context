"""호스트만 아는 사실을 묻는 자리 — ``agent.*`` lazy import 둘.

어댑터가 호스트에게 묻는 것은 딱 두 가지다: «이 모델의 창은 몇 토큰인가»와 «지금
어느 프로젝트에서 도는가». 둘 다 호스트의 런타임 상태라 우리가 계산할 수 없다.

★**lazy import 인 이유는 버전 차이다.** 기반 클래스(:class:`agent.context_engine.
ContextEngine`)는 없으면 플러그인이 아예 못 서므로 모듈 최상단에서 물지만, 이 둘은
호스트 판마다 있다 없다 한다. 최상단에서 물면 «모듈 하나가 없어서 플러그인 전체가
안 뜬다»가 되고, 그때 잃는 것은 창 재작성까지 전부다. 그래서 부를 때 물고, 없으면
**모른다고 답한다**.

★**모르는 것은 0(또는 빈 문자열)이고, 그 사실은 로그로 뜬다.** 창 크기를 못 물었을
때 그럴듯한 기본값(예: 131072)을 지어내면 그 값으로 예산이 서고, 예산이 실제 창의
두 배면 압축은 **발동조차 안 한다** — 그 무동작은 로그에도 «정상»으로 보인다(규칙
13). 0 은 :meth:`~lncontext.window.window_config.WindowConfig.needs_compression` 이
«잴 것이 없다»로 읽는 정직한 값이다.

★**실행위치를 못 물으면 ``os.getcwd`` 로 강등하지 않는다** — 앞 세대 실측
: 호스트가 위치를 못박지 않은 자리(워커·데몬)에서 프로세스의 cwd 는
프로젝트가 아니다. 거기서 getcwd 로 내려앉으면 **엉뚱한 저장소**를 열어 남의
프로젝트 좌표를 주입한다. 모르면 모르는 것이다.
"""

from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)


def resolve_context_length(model: str, base_url: str, provider: str) -> int:
    """이 모델의 창 크기(토큰) — 못 물으면 **0**(모르는 것은 0이다)."""
    if not model:
        return 0
    try:
        from agent.model_metadata import (  # type: ignore[import-not-found]
            get_model_context_length,
        )
    except Exception as absent:  # noqa: BLE001 — 부재도 형태 불문 한 갈래다.
        logger.warning(
            "lnhermes: agent.model_metadata could not be asked — the window "
            "size stays unresolved (compaction does not fire until the "
            "window size is known) · %s",
            absent,
        )
        return 0
    try:
        resolved = get_model_context_length(
            model=model, base_url=base_url, provider=provider
        )
    except Exception:  # noqa: BLE001 — 호스트 조회 실패는 우리 몫이 아니다.
        logger.exception(
            "lnhermes: the window size lookup failed (model=%s) — leaving it "
            "unresolved",
            model,
        )
        return 0
    if not isinstance(resolved, int) or resolved <= 0:
        logger.warning(
            "lnhermes: the host gave an unusable window size (%r) — leaving it "
            "unresolved",
            resolved,
        )
        return 0
    return resolved


def resolve_host_cwd() -> str:
    """호스트가 못박은 실행위치 — 없으면 **빈 문자열**(getcwd 강등 없음).

    ★**hermes-webui 무대는 그 턴 스레드의 env 를 먼저 읽는다**:
    webui 는 세션 workspace 를 턴 스레드의 thread-local env 와 process
    전역 ``os.environ`` 두 자리에 넣는데, 전역 쪽은 다른 세션의 턴이 바꾸고 첫
    에이전트 생성의 hermes ``cli`` import 가 서버 cwd 로 덮는다.
    스레드 쪽은 그 세션의 것이다. 상대 경로는 호스트가 자리를 말한 것이 아니므로
    없음이다.
    """
    chosen = _webui_turn_cwd()
    source = "hermes-webui turn env"
    if not chosen:
        chosen = _agent_context_cwd()
        source = "agent.runtime_cwd"
    if not chosen:
        return ""
    if not os.path.isabs(chosen):
        logger.error(
            "lnhermes: the host gave a relative working directory (%r from %s) "
            "— it does not say where this session stands, so the working "
            "directory stays unresolved",
            chosen,
            source,
        )
        return ""
    logger.debug("lnhermes: working directory %s (from %s)", chosen, source)
    return chosen


# webui 가 턴 스레드에 env 를 넣는 모듈과 그 칸 — webui 의 api/config.py
# (_set_thread_env · _thread_ctx). 이미 실린 것만 읽고 import 하지 않는다: 다른
# 호스트에서 ``api`` 라는 흔한 이름을 물면 남의 모듈이 실린다.
_WEBUI_CONFIG_MODULE = "api.config"
_WEBUI_THREAD_CONTEXT = "_thread_ctx"


def _webui_turn_cwd() -> str:
    """hermes-webui 가 이 턴 스레드에 넣은 TERMINAL_CWD — 없으면 빈 문자열."""
    module = sys.modules.get(_WEBUI_CONFIG_MODULE)
    if module is None:
        return ""
    try:
        context = getattr(module, _WEBUI_THREAD_CONTEXT, None)
        env = getattr(context, "env", None) if context is not None else None
        value = env.get("TERMINAL_CWD") if isinstance(env, dict) else None
    except Exception:  # noqa: BLE001 — 남의 모듈 읽기 실패는 다음 갈래로 간다.
        logger.exception(
            "lnhermes: the hermes-webui turn env could not be read — asking "
            "agent.runtime_cwd instead"
        )
        return ""
    return str(value).strip() if value else ""


def _agent_context_cwd() -> str:
    """hermes-agent 가 답하는 실행위치(세션 contextvar · TERMINAL_CWD)."""
    try:
        from agent.runtime_cwd import (  # type: ignore[import-not-found]
            resolve_context_cwd,
        )
    except Exception as absent:  # noqa: BLE001 — 위와 같은 자리.
        logger.warning(
            "lnhermes: agent.runtime_cwd could not be asked — the working "
            "directory stays unresolved (injection skipped) · %s",
            absent,
        )
        return ""
    try:
        resolved = resolve_context_cwd()
    except Exception:  # noqa: BLE001 — 호스트 조회 실패는 우리 몫이 아니다.
        logger.exception(
            "lnhermes: the working directory lookup failed — injection skipped"
        )
        return ""
    return str(resolved) if resolved else ""
