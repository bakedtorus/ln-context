"""Hermes 도구 관측과 종료 연장을 공통 상기 칸에 잇는다.

호스트 사건의 대응: 플러그인 훅 ``on_session_start``(새 세션에 한 번) → start,
``pre_tool_call`` → pre, ``post_tool_call`` → post, ``turn_stop`` 미들웨어 → stop.
``on_session_end`` 는 이름과 달리 ``run_conversation`` 한 번의 끝마다 발화하고
그 턴의 Stop 판단은 이미 ``turn_stop`` 이 했으므로 상기는 거기에 붙지 않는다 — 붙이면
조용한 Stop 이 한 턴에 두 번 센다. 세션 키는 hermes 이름공간을 단 키다.

hermes 의 자식 에이전트는 제 ``session_id`` 를 가지므로 부모 칸과 섞이지 않는다. 맡긴
결과가 부모에게 도착하는 순간은 플러그인 훅 ``subagent_stop``(자식 하나가 끝날 때, 동기·
배경 위임 둘 다 ``parent_session_id``·``child_session_id`` 를 싣는다)이다 → end: 부모 칸에
맡긴 결과의 미기록 표식을 세우고, 부모의 Stop 이 그 표식으로 재촉한다.
``delegate_task`` 의 ``post_tool_call`` 은 배경 위임에서 출발 확인뿐이라 표식을
세우지 않는다.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, FrozenSet

from lncontextservice.hooks.documentation_reminder import (
    DECISION_PREPARATION_UNAVAILABLE,
    DECISION_PREPARE_REQUIRED,
    DECISION_UNIDENTIFIED,
    EVENT_END,
    EVENT_POST,
    EVENT_PRE,
    EVENT_START,
    EVENT_STOP,
    TOOL_LN_CONTEXT,
    TOOL_OTHER,
    TOOL_RECORD,
)
from lncontextservice.hooks.reminder_hook import notice_of
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.surface.session_state import SessionKey
from lncontextservice.surface.tool_catalog import default_catalog
from lncontextservice.caller_names import HERMES_NAMESPACE
from lncontext.interface_text import text
from lncontextservice.hooks.reminder_tools import record_outcome, write_intent
from lnhermes.session_store import SessionStore
from lnhermes.window_context_engine import WindowContextEngine

logger = logging.getLogger(__name__)
CONTRACT = "hermes.turn_stop.v1"


@lru_cache(maxsize=1)
def _surface_tools() -> FrozenSet[str]:
    """이 플러그인이 호스트에 세운 ln-context 문 이름들 — 등록과 같은 카탈로그다."""
    return frozenset(spec.name for spec in default_catalog())


def _tool_kind(event: str, tool: Any, result: Any) -> str:
    if not isinstance(tool, str) or tool not in _surface_tools():
        return TOOL_OTHER
    if event == EVENT_POST and record_outcome(tool, result, native=True) == "record":
        return TOOL_RECORD
    return TOOL_LN_CONTEXT


def hook_site_of(store: SessionStore, session_id: str) -> HookSite:
    """세션의 저장소 → 상기 상태를 만질 자리(저장소 옆 파일). 세션 키는 hermes 이름공간을 단다."""
    return HookSite(store.paths()[0], SessionKey(HERMES_NAMESPACE, session_id))


class HermesReminder:
    def dispatch(self, event: str, **facts: Any) -> dict[str, str] | None:
        session_id = facts.get("session_id", "")
        if not isinstance(session_id, str) or not session_id:
            logger.warning("lnhermes reminder: unidentified")
            return None
        try:
            # 명시 세션은 정확 일치만 — 못 찾으면 다른 사본의 저장소로 가지 않고
            # 이 호출의 상기를 내지 않는다.
            with WindowContextEngine.registry().hold_exact(session_id) as live:
                if live is None:
                    logger.warning(
                        "lnhermes reminder: session %r has no live instance in "
                        "the session table — no documentation reminder is "
                        "given or recorded for this call",
                        session_id,
                    )
                    return None
                store = live.store_for_call()
            if not store.found():
                return None
            site = hook_site_of(store, session_id)
            if event == EVENT_STOP and (
                facts.get("contract_version") != CONTRACT
                or facts.get("can_continue") is not True
            ):
                return None
            if event == EVENT_STOP and facts.get("actor_kind") != "main":
                site.journal("documentation_reminder").note(
                    "child_reminder_not_enabled"
                )
                return None
            return self._apply(event, site, session_id, facts)
        except Exception as error:
            logger.warning(
                "lnhermes reminder: state_unavailable (%s)", type(error).__name__
            )
        return None

    def _apply(
        self, event: str, site: HookSite, session_id: str, facts: dict[str, Any]
    ) -> dict[str, str] | None:
        policy = site.reminder_policy()
        tool = facts.get("tool_name", "")
        inputs = facts.get("args")
        writing = write_intent(tool, inputs if isinstance(inputs, dict) else {})
        kind = _tool_kind(event, tool, facts.get("result"))
        active = facts.get("plugin_stop_active")
        session = SessionKey(HERMES_NAMESPACE, session_id).text()
        write_pre = event == EVENT_PRE and writing and kind == TOOL_OTHER
        # 준비 정책이 켜진 쓰기는 세션 칸을 읽거나 적지 못하면 막는다.
        gated = write_pre and policy.preparation != "off"
        detail = ""
        if event == EVENT_END:
            child = facts.get("child_session_id")
            if not isinstance(child, str) or not child:
                logger.error(
                    "lnhermes reminder: subagent_stop without child_session_id — the "
                    "delegated result is not marked on the parent session"
                )
                return None
            answer = site.reminder_state().apply(session, EVENT_END, policy=policy, agent=child)
            site.journal("documentation_reminder").note(json.dumps({
                "host": HERMES_NAMESPACE, "session": session, "event": event,
                "decision": answer.decision, **({"detail": answer.note} if answer.note else {}),
            }))
            return None
        try:
            answer = site.reminder_state().apply(
                session,
                event,
                tool=kind,
                writing=writing,
                active=active if type(active) is bool else None,
                interrupted=facts.get("interrupted") is True,
                policy=policy,
            )
            result, detail = answer.decision, answer.note
        except Exception as error:
            if not gated:
                raise
            result, detail = DECISION_PREPARATION_UNAVAILABLE, type(error).__name__
            logger.error(
                "lnhermes reminder: preparation check unavailable (%s) — the "
                "write is blocked", detail,
            )
        if gated and result == DECISION_UNIDENTIFIED:
            result = DECISION_PREPARATION_UNAVAILABLE
        note: dict[str, Any] = {
            "host": HERMES_NAMESPACE,
            "session": session,
            "event": event,
            "decision": result,
        }
        if detail:
            note["detail"] = detail
        if event == EVENT_START:
            # 실효 정책과 각 값의 층 — 이 자리는 전역 층 없이 코드 기본·지역만 읽는다.
            note["policy"] = policy.effective()
        site.journal("documentation_reminder").note(json.dumps(note))
        if result == DECISION_PREPARATION_UNAVAILABLE:
            return {
                "action": "block",
                "message": text("hook.preparation.unavailable"),
            }
        if result == DECISION_PREPARE_REQUIRED:
            return {
                "action": "block",
                "message": text("hook.preparation." + policy.preparation),
            }
        notice = notice_of(result)
        if notice is not None:
            return {
                "action": "continue",
                "reason_id": "ln_context.documentation",
                "text": notice,
            }
        return None

    def start(self, **facts: Any) -> None:
        """호스트 플러그인 훅 ``on_session_start`` — 새 세션에 한 번, 칸을 되돌린다."""
        self.dispatch(EVENT_START, **facts)

    def pre(self, **facts: Any) -> dict[str, str] | None:
        return self.dispatch(EVENT_PRE, **facts)

    def post(self, **facts: Any) -> None:
        self.dispatch(EVENT_POST, **facts)

    def stop(self, **facts: Any) -> dict[str, str] | None:
        return self.dispatch(EVENT_STOP, **facts)

    def child_stop(self, **facts: Any) -> None:
        """호스트 플러그인 훅 ``subagent_stop`` — 자식의 결과가 부모 세션에 도착했다."""
        parent = facts.pop("parent_session_id", None)
        facts.pop("session_id", None)
        self.dispatch(EVENT_END, session_id=parent if isinstance(parent, str) else "", **facts)


def register_reminder(ctx: Any) -> bool:
    # Capability belongs to the host context, not a plugin-owned feature flag.
    supports = getattr(ctx, "supports_middleware", None)
    if not callable(supports) or not supports("turn_stop", CONTRACT):
        logger.warning("lnhermes: stop_reminder_unsupported")
        return False
    reminder = HermesReminder()
    ctx.register_hook("on_session_start", reminder.start)
    ctx.register_hook("pre_tool_call", reminder.pre)
    ctx.register_hook("post_tool_call", reminder.post)
    ctx.register_hook("subagent_stop", reminder.child_stop)
    ctx.register_middleware("turn_stop", reminder.stop)
    return True
