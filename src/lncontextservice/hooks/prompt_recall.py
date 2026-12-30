"""prompt_recall — the one entry every host's hook calls before a person's turn.

:func:`recall_for_prompt` decides with the pure core (:mod:`~lncontextservice.hooks.prompt_recall_query`) whether the
message is searched at all, and asks the hook's site only then: a message that is not searched makes no request and
opens no store. The site answers with the block to put in (the store is read by words). Any failure ends here as an empty text and an entry in the hook's journal, so the turn always starts.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Mapping

from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.prompt_recall_query import extract_recall_segments

HOOK_NAME = "prompt_recall"
EVENT_NAME = "UserPromptSubmit"


def recall_for_prompt(
    site: HookSite, payload: HookPayload, prompt: str, journal: HookJournal,
) -> str:
    """The text to put before the turn that *prompt* starts, or an empty text; *payload* says whose turn it is."""
    if payload.agent():  # a subagent's turn: the person did not write it.
        return ""
    segments = extract_recall_segments(prompt)
    if not segments:
        return ""
    started = time.monotonic()
    try:
        recalled = site.prompt_recall(segments)
    except Exception as failure:  # noqa: BLE001 — the turn starts without the recall; the journal has the cause.
        journal.failure("the prompt recall failed — the turn starts without it", failure)
        return ""
    journal.note(f"prompt recall — {len(segments)} part(s), {len(recalled)} chars, "
                 f"{(time.monotonic() - started) * 1000:.0f} ms")
    return recalled


def answer_prompt_submit(host: str) -> int:
    """The ``UserPromptSubmit`` command of *host* (Claude Code and Codex share the event, its ``prompt`` field and the
    ``additionalContext`` answer): one JSON object on stdout, ``{}`` when nothing is put in; always exit 0."""
    def answer(site: HookSite, payload: HookPayload, journal: HookJournal) -> bool:
        recalled = recall_for_prompt(site, payload, payload.text("prompt"), journal)
        _print({"hookSpecificOutput": {"hookEventName": EVENT_NAME, "additionalContext": recalled}} if recalled else {})
        return bool(recalled)

    def without_store(payload: HookPayload, journal: HookJournal) -> bool:
        del payload, journal
        _print({})
        return False

    return run_hook(f"{host}_{HOOK_NAME}", answer, without_store=without_store, namespace=host)


def _print(document: Mapping[str, object]) -> None:
    sys.stdout.write(json.dumps(document, ensure_ascii=False) + "\n")


__all__ = ["EVENT_NAME", "HOOK_NAME", "answer_prompt_submit", "recall_for_prompt"]
