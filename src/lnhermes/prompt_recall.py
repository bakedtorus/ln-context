"""prompt_recall — Hermes's prompt recall: a second ``pre_llm_call`` handler beside the warm-up.

Design: the design.

Its answer carries ``context`` and no ``target``, so Hermes adds the text to the user message of that turn's API copy
only. The system prompt the warm-up handler keeps byte for byte (:mod:`~lnhermes.cold_start_supply`) stays as it was,
and so does its prompt cache.

Hermes may call the hook again for the same turn, also after another turn's call. The first call's answer is kept for
each (session, turn) and given again, and a call that comes while the first is still searching waits for that answer, so
one turn searches once and carries one text. A delegated child agent
(``platform`` is ``subagent``) gets its coordinates from its parent: it is refused before the kept answers are looked
at, so it never gets its parent's. Nothing raised here reaches the turn.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.prompt_recall import HOOK_NAME, recall_for_prompt
from lnhermes.documentation_reminder import hook_site_of
from lnhermes.session_registry import MAX_TRACKED_SESSIONS
from lnhermes.window_context_engine import WindowContextEngine

logger = logging.getLogger(__name__)

SUBAGENT_PLATFORM = "subagent"
# The answers kept: a few turns for every session the registry tracks.
MAX_KEPT_TURNS = MAX_TRACKED_SESSIONS * 4


@dataclass
class _InFlight:
    """A search that is running: *done* is set once *result* stands."""

    done: threading.Event = field(default_factory=threading.Event)
    result: str = ""


class HermesPromptRecall:
    """The handler and the answers of the turns it was called for lately."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._answered: "OrderedDict[Tuple[str, str], str]" = OrderedDict()
        self._inflight: Dict[Tuple[str, str], _InFlight] = {}

    def __call__(
        self, user_message: Any = None, session_id: Any = None, turn_id: Any = None, platform: Any = None,
        **facts: Any,
    ) -> Optional[Dict[str, str]]:
        """``{"context": text}`` for the turn, or ``None``; the host's other *facts* are not used."""
        del facts
        if not isinstance(user_message, str) or not user_message.strip():
            return None
        if not isinstance(session_id, str) or not session_id:
            return None
        if platform == SUBAGENT_PLATFORM:
            return None
        if not isinstance(turn_id, str) or not turn_id:
            return _answer(self._recalled_or_empty(session_id, user_message))
        turn = (session_id, turn_id)
        with self._lock:
            kept = self._answered.get(turn)
            if kept is not None:
                self._answered.move_to_end(turn)
                return _answer(kept)
            running = self._inflight.get(turn)
            if running is None:
                mine = self._inflight[turn] = _InFlight()
        if running is not None:
            running.done.wait()
            return _answer(running.result)
        try:
            mine.result = self._recalled_or_empty(session_id, user_message)
        finally:  # whatever ended the search, the waiting calls go on.
            with self._lock:
                self._answered[turn] = mine.result
                while len(self._answered) > MAX_KEPT_TURNS:
                    self._answered.popitem(last=False)
                del self._inflight[turn]
            mine.done.set()
        return _answer(mine.result)

    def _recalled_or_empty(self, session_id: str, user_message: str) -> str:
        try:
            return self._recalled(session_id, user_message)
        except Exception:  # noqa: BLE001 — the turn goes on without the recall.
            logger.exception("lnhermes: the prompt recall failed — this turn continues without it")
            return ""

    @staticmethod
    def _recalled(session_id: str, user_message: str) -> str:
        with WindowContextEngine.registry().hold_exact(session_id) as live:
            if live is None:
                logger.warning("lnhermes: session %r has no live instance — its turn gets no prompt recall", session_id)
                return ""
            store = live.store_for_call()
        if not store.found():
            return ""
        site = hook_site_of(store, session_id)
        return recall_for_prompt(site, HookPayload({}), user_message, site.journal(HOOK_NAME))


def _answer(recalled: str) -> Optional[Dict[str, str]]:
    return {"context": recalled} if recalled else None


__all__ = ["HermesPromptRecall", "MAX_KEPT_TURNS", "SUBAGENT_PLATFORM"]
