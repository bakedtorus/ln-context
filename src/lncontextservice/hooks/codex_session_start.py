"""codex_session_start — Codex ``SessionStart`` JSON 봉투 어댑터.

좌표 재료와 ``compact`` 표식은 공통 supply_text에서 가져온다. 매뉴얼은
좌표와 별도로 앞에 한 번 싣고, ``resume``에서는 전사를 복원한다.
공식 stdout 계약::

    {"hookSpecificOutput": {
      "hookEventName": "SessionStart",
      "additionalContext": "..."
    }}

★봉투를 전용 엔트리로 갈라 두는 이유: 공급 문면은
``[ln_context]``로 시작한다. Codex 0.151.0이 이 평문을 JSON 배열
후보로 오판해 ``invalid session start JSON output``으로 거절한 실측이
있다. 문면을 왜곡해 회피하지 않고 호스트 봉투를 명시해, Claude
Code의 평문 도크와 Codex의 JSON 도크가 각자 제 계약을 진다.
"""

from __future__ import annotations

import json
import sys

from lncontextservice.hooks import reminder_hook, session_start
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.plugin_skill import warm_up_manual

HOOK_NAME = "codex_session_start"
# 저장소가 없는 자리에서도 돈다(매뉴얼을 싣는다) — launcher 의 fast fail 이 이 모듈을 거르지 않게 하는 표식.
# main 이 run_hook 에 without_store 를 주는 것과 한 쌍이다.
RUNS_WITHOUT_STORE = True
EVENT_NAME = "SessionStart"


def handle(
    site: HookSite | None, payload: HookPayload, journal: HookJournal
) -> bool:
    """상기 칸을 되돌리고 공용 공급 본문을 Codex ``SessionStart`` JSON으로 낸다."""
    if site:
        reminder_hook.start_session("codex", site, payload)
    if payload.source() in session_start.WITHHELD_SOURCES:
        journal.note("Codex SessionStart resume — manual restored from transcript")
        return False
    manual = warm_up_manual()
    coordinates = ""
    if site:
        try:
            coordinates = session_start.supply_text(site, payload, journal)
        except Exception as failure:  # noqa: BLE001 — 좌표 장애가 매뉴얼을 막지 않는다.
            journal.failure("coordinate supply failed; manual is still supplied", failure)
    text = manual + (f"\n\n{coordinates}" if coordinates else "")
    envelope = {
        "hookSpecificOutput": {
            "hookEventName": EVENT_NAME,
            "additionalContext": text,
        }
    }
    sys.stdout.write(json.dumps(envelope, ensure_ascii=False))
    sys.stdout.write("\n")
    journal.note(
        f"Codex {EVENT_NAME} — hookSpecificOutput JSON envelope of "
        f"{len(text)} characters"
    )
    return True


def main() -> int:
    """훅 실패를 턴에 튀지 않는 공용 exit-0 골격을 통과한다."""
    return run_hook(
        HOOK_NAME, handle,
        without_store=lambda payload, journal: handle(None, payload, journal),
        namespace="codex",
    )


if __name__ == "__main__":
    raise SystemExit(main())
