"""agy_hook_notices — tell an Antigravity conversation, in its tool answers, that its ln-context hooks do not work.

Antigravity does not put the MCP ``instructions`` in front of its model, and its calls are attributed by ``_meta``, so
neither the ``initialize`` warning nor ``session_unbound`` reaches it.
One :class:`AgyHookNotices` stands for one connection, at the edge of ``McpServer``: it calls the spool
(:func:`~lncontextservice.hooks.agy_response_spool.maybe_spool_agy_jsonrpc_answer`) and puts an
``agy_hook_degraded`` notice first in ``notices``:

* on every answer, until it is repaired: hooks.json names no PreInvocation hook, names ours although it never ran for
  this conversation, or cannot be read while PreInvocation is not observed, or another event is missing (error, logged
  when the state is entered);
* once in the connection: PreInvocation runs although the wiring check cannot confirm its command (warning);
* when an answer meant for the spool is returned whole: on that answer, and once more later, because the host may have
  left the first in a file (warning).

★**A notice told once is settled only by an answer the model reads inline**: one whose text, notices
included, is at most ``SPOOL_THRESHOLD_BYTES`` — a slim envelope counts. On a larger answer the wrapper notice stands
without being settled; an inline answer that a notice would push over the limit leaves without it, and the notice waits.

The standing notice is put in before the spool, so the spool measures the answer that leaves; the notices told once are
put on what the spool returned. Only a call verified as Antigravity's (a non-empty conversation id) is touched.

Module boundary: the wiring is read through :class:`~lncontextservice.surface.hook_wiring_check.HookWiringCheck` and the
marker through ``pre_invocation_observed``; the state is in memory, bounded, and this module writes no file.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from lncontext.body.confrontation import SEVERITY_WARNING
from lncontext.body.notice import Notice
from lncontext.interface_text import NOTICE_AGY_HOOK_DEGRADED, text
from lncontextservice.hooks.agy_response_spool import (
    FAIL_OPEN_WRITE,
    PRE_INVOCATION_ABSENT,
    PRE_INVOCATION_UNREADABLE,
    PRE_INVOCATION_WIRED,
    SPOOL_THRESHOLD_BYTES,
    default_spool_root,
    maybe_spool_agy_jsonrpc_answer,
    pre_invocation_observed,
)
from lncontextservice.surface.context_stamp import rewritten_text
from lncontextservice.surface.hook_wiring_check import HookWiringCheck

logger = logging.getLogger(__name__)

SEVERITY_ERROR = "error"
REASON_NOT_WIRED = "pre_invocation_not_wired"
REASON_NOT_OBSERVED = "pre_invocation_not_observed"
REASON_UNREADABLE = "hooks_unreadable"
REASON_PARTIALLY_MISSING = "hooks_partially_missing"
REASON_UNRECOGNIZED_WRAPPER = "unrecognized_hook_wrapper"

# The conversations one connection remembers; the oldest is dropped past it.
REMEMBERED_SESSIONS_MAX = 64
# An error's text inside a notice — the answer carrying it has to stay small enough to be read inline.
DETAIL_MAX_CHARS = 160


def degraded_notice(reason_tag: str, severity_tag: str, **values: str) -> Notice:
    """The ``agy_hook_degraded`` notice of one reason, its sentence filled from the catalogue."""
    return Notice(kind=NOTICE_AGY_HOOK_DEGRADED, values={
        "reason_tag": reason_tag,
        "notice_text": text(f"notice.agy_hook_degraded.{reason_tag}", **values),
        "severity_tag": severity_tag,
    })


def with_leading_notice(answer: Mapping[str, Any], notice: Notice) -> Dict[str, Any]:
    """*answer* with *notice* first in its surface's ``notices``, and ``notices`` ahead of the result; an answer that
    is not a surface document is returned as it is."""
    def led(surface: Dict[str, Any]) -> Dict[str, Any]:
        standing = surface.get("notices")
        rest = {key: value for key, value in surface.items() if key not in ("ok", "notices")}
        head = {"ok": surface["ok"]} if "ok" in surface else {}
        return {**head, "notices": [notice.as_dict(), *(standing if isinstance(standing, list) else ())], **rest}

    carried = dict(answer)
    result = carried.get("result")
    if isinstance(result, Mapping):
        carried["result"] = rewritten_text(result, led)
    return carried


def _stands_inline(answer: Mapping[str, Any]) -> bool:
    """Whether the host hands this answer to the model itself rather than leaving it in a file."""
    result = answer.get("result")
    blocks = result.get("content") if isinstance(result, Mapping) else None
    first = blocks[0] if isinstance(blocks, list) and blocks else None
    said = first.get("text") if isinstance(first, Mapping) else None
    return isinstance(said, str) and len(said.encode("utf-8")) <= SPOOL_THRESHOLD_BYTES


def _with_notice_inline(answer: Dict[str, Any], notice: Notice) -> Tuple[Dict[str, Any], bool]:
    """*answer* led by *notice* and whether the model reads it there. An inline answer that the notice would push over
    the limit stays as it was; a larger one carries the notice without having delivered it."""
    led = with_leading_notice(answer, notice)
    if led == answer:
        return answer, False
    if _stands_inline(led):
        return led, True
    return (answer if _stands_inline(answer) else led), False


def _short(detail: str) -> str:
    return detail if len(detail) <= DETAIL_MAX_CHARS else detail[:DETAIL_MAX_CHARS - 1] + "…"


class AgyHookNotices:
    """The hook notices of one connection (module doc)."""

    def __init__(self, hook_check: Optional[HookWiringCheck]) -> None:
        self._hook_check = hook_check
        self._lock = threading.Lock()
        self._wrapper_told = False
        # conversation → the reason last logged for it, and the spool failure waiting for its next inline answer.
        self._standing: "OrderedDict[str, str]" = OrderedDict()
        self._waiting: "OrderedDict[str, Notice]" = OrderedDict()

    def delivered(self, message: Mapping[str, Any], answer: Dict[str, Any], agy_session_id: str) -> Dict[str, Any]:
        """*answer* as it leaves for the host: noticed and, when it is large, spooled."""
        session = agy_session_id.strip()
        if not session:
            return answer
        standing, wrapper = self._wiring_notices(session)
        if standing is not None:
            answer = with_leading_notice(answer, standing)
        failures: list[Notice] = []
        params = message.get("params")
        tool_name = str(params.get("name", "")) if isinstance(params, Mapping) else ""

        def failed_open(reason_tag: str, detail: str) -> None:
            values = {"tool_name": tool_name}
            if reason_tag == FAIL_OPEN_WRITE:
                values.update(detail=_short(detail), spool_directory=str(self._spool_root()))
            failures.append(degraded_notice(reason_tag, SEVERITY_WARNING, **values))

        left = maybe_spool_agy_jsonrpc_answer(message, answer, hook_check=self._hook_check, agy_session_id=session,
                                              on_fail_open=failed_open)
        if failures:
            self._remember(self._waiting, session, failures[0])
            left = with_leading_notice(left, failures[0])
        return self._with_notices_told_once(session, left, wrapper)

    def _with_notices_told_once(self, session: str, answer: Dict[str, Any],
                                wrapper: Optional[Notice]) -> Dict[str, Any]:
        """The wrapper notice and the waiting spool failure put on *answer*, each settled once the model reads it."""
        with self._lock:
            if wrapper is not None and not self._wrapper_told:
                answer, self._wrapper_told = _with_notice_inline(answer, wrapper)
            waiting = self._waiting.get(session)
            if waiting is not None:
                led, told = _with_notice_inline(answer, waiting)
                if told:
                    del self._waiting[session]
                    answer = led
        return answer

    def _spool_root(self) -> Path:
        return default_spool_root(None if self._hook_check is None else self._hook_check.home)

    def _remember(self, table: "OrderedDict[str, Any]", session: str, value: Any) -> None:
        with self._lock:
            table[session] = value
            table.move_to_end(session)
            while len(table) > REMEMBERED_SESSIONS_MAX:
                dropped, _ = table.popitem(last=False)
                logger.debug("agy hook notices — conversation %s is no longer remembered", dropped)

    def _wiring_notices(self, session: str) -> Tuple[Optional[Notice], Optional[Notice]]:
        """What the wiring of this moment has to say to *session*: the notice every answer carries, and the one told
        once in the connection."""
        check = self._hook_check
        if check is None:
            return None, None
        state, events, hooks_file, unread = PRE_INVOCATION_UNREADABLE, "every event", str(check.home), ""
        try:
            presence = check.agy_presence()
            state, events = presence.pre_invocation_state, ", ".join(presence.missing_events)
            hooks_file = ", ".join(str(path) for path in presence.read_paths)
            unread = "; ".join(one.reason for one in presence.unread)
        except Exception as failed:  # noqa: BLE001 — a check that cannot run is told, and the call is answered
            unread = f"{type(failed).__name__}: {failed}"
        observed = pre_invocation_observed(session, spool_root=self._spool_root())
        told = {"events": events}
        if state == PRE_INVOCATION_ABSENT:
            reason = REASON_NOT_WIRED
        elif observed and state != PRE_INVOCATION_WIRED:
            self._enter(session, REASON_UNRECOGNIZED_WRAPPER, logging.WARNING, hooks_file, unread or events)
            return None, degraded_notice(REASON_UNRECOGNIZED_WRAPPER, SEVERITY_WARNING, hooks_file=hooks_file,
                                         events=events)
        elif state == PRE_INVOCATION_UNREADABLE:
            reason, told = REASON_UNREADABLE, {"detail": _short(unread)}
        elif not observed:
            reason, told = (REASON_NOT_OBSERVED, {}) if state == PRE_INVOCATION_WIRED else (REASON_NOT_WIRED, told)
        elif events:
            reason = REASON_PARTIALLY_MISSING
        else:
            self._repaired(session)
            return None, None
        self._enter(session, reason, logging.ERROR, hooks_file, unread or events)
        return degraded_notice(reason, SEVERITY_ERROR, hooks_file=hooks_file, installer_command=check.global_command,
                               **told), None

    def _enter(self, session: str, reason: str, level: int, hooks_file: str, detail: str) -> None:
        """Log the state *session* is in when it is entered, not on every answer."""
        with self._lock:
            entered = self._standing.get(session) != reason
        self._remember(self._standing, session, reason)
        if entered:
            logger.log(level, "agy hooks are degraded for conversation %s — %s in %s (%s)", session, reason, hooks_file,
                       detail or "no event missing")

    def _repaired(self, session: str) -> None:
        with self._lock:
            reason = self._standing.pop(session, None)
        if reason is not None:
            logger.info("agy hooks — %s ended for conversation %s", reason, session)


__all__ = [
    "AgyHookNotices",
    "REASON_NOT_OBSERVED",
    "REASON_NOT_WIRED",
    "REASON_PARTIALLY_MISSING",
    "REASON_UNREADABLE",
    "REASON_UNRECOGNIZED_WRAPPER",
    "REMEMBERED_SESSIONS_MAX",
    "SEVERITY_ERROR",
    "degraded_notice",
    "with_leading_notice",
]
