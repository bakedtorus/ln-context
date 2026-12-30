"""register — hermes 가 부르는 **진입점 하나**(``plugin.yaml`` 의 entry_point).

기존 배선 셋에 호스트가 지원할 때 종료 상기를 추가한다. 무엇을 안 옮겼고 왜인지는 :mod:`lnhermes` 의 도크가 나른다.

★**셋째 배선(표면 도구의 문)은 등록에서 저장소를 안 문다.** 등록 시점에는 세션이
하나도 없어 «어느 저장소»가 없고, 그 답은 세션 시작에서 정해져 호출 시점에 읽힌다
(:mod:`~lnhermes.surface_doors`). 그래서 이 파일은 여전히 호스트도 저장소도
네트워크도 안 무는 자리로 남는다.

★**훅은 싱글턴을 닫아 넣고 한 번만 등록된다 — 그래서 라우팅이 필요하다.** 호스트는
에이전트마다 엔진을 deepcopy 하는데 훅은 이 자리에서 **한 번** 등록되므로, 아무
장치가 없으면 훅은 싱글턴을 먹이고 압축은 사본 위에서 돈다(상태가 둘로 갈린다).
훅이 이미 받고 있는 ``session_id`` 로 살아 있는 사본을 **정확 일치로만** 되찾는다.
못 찾으면 이 턴은 주입 없이 가고 그 사유를 로그가 말한다 — 등록된
싱글턴이나 다른 세션의 사본으로 떨어지지 않는다(축출 뒤 그 강등은 다른 프로젝트의
좌표를 이 세션에 주입했다). 호출 동안 그 사본은 세션 표에서 보호되고,
쥔 참조는 끝까지 같은 사본이다.

★**주입 실패는 절대 턴을 죽이지 않는다.** 그물이 두 겹인 것은 목적이 다르기
때문이다: 안쪽(:class:`~lnhermes.cold_start_supply.ColdStartSupply`)은 **일지를
남기려고** 삼키고, 이 바깥은 **계약을 지키려고** 삼킨다 — 라우팅이나 사본 해석처럼
조립기 바깥에서 나는 사고까지 호스트의 턴에 튀면 안 된다. 삼키되 조용하지 않다.

★**압축 쪽에는 그물을 안 친다.** 압축 실패를 여기서 삼키면 «압축이 도는데 창이
안 줄어드는» 상태가 정상처럼 보인다(:mod:`~lnhermes.window_context_engine`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from lnhermes import plugin_settings
from lnhermes.prompt_recall import HermesPromptRecall
from lnhermes.surface_doors import register_surface_doors
from lnhermes.window_context_engine import WindowContextEngine
from lnhermes.documentation_reminder import register_reminder

logger = logging.getLogger(__name__)

# 주입을 내는 호스트 훅 이름. 호스트는 이 훅을 **매 턴** 쏘고 ``{"context": …}`` 를
# 돌려받으면 이번 턴의 ``api_messages`` **사본에만** 얹는다(ephemeral). 명시한
# system-prompt 대상은 prompt cache를 위해 epoch 안에서 같은 바이트여야 한다.
INJECTION_HOOK = "pre_llm_call"

# 호스트가 주입 문면을 싣는 칸과 권한. 기본 user-message 운반은 좌표를 사용자
# 요청처럼 보이게 했으므로, 저장소가 있는 warm-up만 system prompt에 둔다.
INJECTION_KEY = "context"
INJECTION_TARGET_KEY = "target"
INJECTION_TARGET = "system_prompt"


def register(ctx: Any) -> None:
    """플러그인 등록 — 컨텍스트 엔진 하나·주입 훅 하나·턴 앞의 회상 하나·표면 도구의 문 한 벌.

    맨 먼저 플러그인 구역을 선언한다 — 키는 manifest의 key, 없으면 name이다.
    """
    plugin_settings.bind_plugin_settings(plugin_settings.plugin_key_of(ctx.manifest))
    engine = WindowContextEngine()
    ctx.register_context_engine(engine)

    def _cold_start_supply(
        user_message: Optional[str] = None,
        session_id: Optional[str] = None,
        **kwargs: Any,
    ) -> Optional[Dict[str, str]]:
        """현 epoch의 좌표를 낸다 — 실패해도 ``None``(턴은 계속된다).

        ``user_message`` 와 대화 본문은 계약상 받되 **안 쓴다**: 주입의 앵커는
        이번 발화가 아니라 저장소의 현재 좌표다(열린 잎의 지도·최근 만진 파일).
        다만 호스트가 이력에서 계산해 준 ``is_first_turn`` boolean은 물리적인 새
        문맥과 resume를 가르는 경계 사실로 쓴다. 발화로
        검색하려면 임베더가 필요하고, 그러면 세션의 첫 턴이 임베딩 서버의 가용성에
        걸린다.
        """
        del user_message
        first_turn_fact = kwargs.get("is_first_turn")
        is_first_turn = (
            first_turn_fact if isinstance(first_turn_fact, bool) else None
        )
        try:
            with WindowContextEngine.registry().hold_exact(session_id) as live:
                if live is None:
                    logger.warning(
                        "lnhermes: session %r has no live instance in the "
                        "session table — this turn gets no injection (no "
                        "other session's instance is used)",
                        session_id,
                    )
                    return None
                text = live.supply_for_turn(
                    session_id or "", is_first_turn=is_first_turn
                )
                if not text:
                    return None
                if not live.supply_targets_system_prompt(session_id or ""):
                    return {INJECTION_KEY: text}
                return {
                    INJECTION_KEY: text,
                    INJECTION_TARGET_KEY: INJECTION_TARGET,
                }
        except Exception:  # noqa: BLE001 — 도크의 그 자리다.
            logger.exception(
                "lnhermes: the injection hook failed — this turn continues "
                "without an injection"
            )
            return None

    ctx.register_hook(INJECTION_HOOK, _cold_start_supply)
    # 턴마다 바뀌는 기억은 따로 등록한다 — system prompt에 두면 warm-up의 prompt cache가 매 턴 깨진다.
    ctx.register_hook(INJECTION_HOOK, HermesPromptRecall())

    doors = register_surface_doors(ctx)
    reminder_enabled = register_reminder(ctx)
    logger.info("lnhermes: documentation reminder enabled=%s", reminder_enabled)
    logger.info(
        "lnhermes: four wirings — context engine (%s) · %s injection and prompt recall · "
        "%d surface tools",
        engine.name,
        INJECTION_HOOK,
        doors,
    )
