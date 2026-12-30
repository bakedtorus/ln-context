"""post_tool_dispatch — 호스트당 하나뿐인 PostToolUse 명령의 공통 조립기.

도구 호출마다 파이썬 프로세스가 둘(파일 관측·상기) 뜨던 것을 하나로 모은다.
입력 읽기·payload 해석·저장소 발견·접속 해소를 **한 번** 하고, 세 처리기를 순서대로
부른다 — 문맥 결속 → 파일 관측 → 상기 상태. 처리기의 소유자(장부·정책·접수 키)는
그대로이고 이 모듈은 순서·예외 경계·시간 예산·진단만 진다.

★**앞 단계의 성공은 뒤 단계의 조건이 아니다**: 결속이 실패해도 파일 관측을 하고,
파일 관측이 예외를 내도 상기를 시도하며, 상기가 실패해도 이미 적은 관측은
되돌리지 않는다. 각 단계는 제 상한과 전체 잔여 중 작은 창을 받는다.

★**PostToolUse 에서는 stdout 이 비어 있다**: 상기 JSON 과 실행 전 준비 요청은 이
이벤트의 출력이 아니다(그것은 PreToolUse·Stop 의 몫). 그래서 이 진입점은 관측
결과만 남기고 나간다 — 판정이 출력을 요구하는 값이면 그것은 계약 위반이라 진단한다.

★**언제나 exit 0**, 단 OS 강제 종료·호스트 timeout 까지 보장한다고 말하지 않는다.
"""

from __future__ import annotations

import json
import sys
from typing import Callable, Optional

from lnportableio.file_lock import reconfigure_stdio_utf8
from lncontextservice.hooks import post_tool_use, reminder_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite, site_from_payload_cwd
from lncontextservice.hooks.post_tool_budget import (
    BIND_BUDGET_SECONDS,
    FILES_BUDGET_SECONDS,
    REMINDER_BUDGET_SECONDS,
    StageClock,
)

HOOK_NAME = "post_tool_use"
EVENT = "PostToolUse"

# PostToolUse 에서 출력을 요구하는 판정들 — 여기 나타나면 계약 위반이다(진단만).
OUTPUT_DECISIONS = frozenset({
    "prepare_required", "remind", "remind_conversation", "remind_delegation", "remind_with_delegation",
})

SiteResolver = Callable[[str, str], Optional[HookSite]]


def dispatch(
    host: str,
    raw: Optional[str] = None,
    clock: Optional[StageClock] = None,
    resolve_site: Optional[SiteResolver] = None,
    *, default_shell: str = "",
) -> int:
    """stdin → payload → 자리 → 결속·관측·상기. **언제나 0.**

    *raw*·*clock*·*resolve_site* 는 시험의 주입점이다. 기본 해소기는 *host* 를
    세션 키의 이름공간으로 넘긴다. *default_shell* 은 Codex 진입점이
    ``--default-shell`` 로 받은 방언이다 — 셸이 빠진 Codex ``Bash``/``exec_command``
    에만 채워, 파일 관측과 상기가 같은 입력을 읽는다.
    """
    clock = clock or StageClock()
    if resolve_site is None:
        resolve_site = lambda cwd, session: site_from_payload_cwd(  # noqa: E731
            cwd, session, namespace=host
        )
    journal = HookJournal.beside(None, HOOK_NAME)
    if raw is None:
        reconfigure_stdio_utf8()
    try:
        text = sys.stdin.read() if raw is None else raw
    except Exception as unreadable:  # noqa: BLE001 — exit-0 경계
        journal.failure("stdin could not be read — leaving without a payload", unreadable)
        return 0
    try:
        payload = HookPayload.parse(text)
        if host == "codex":
            payload = payload.with_default_shell(default_shell)
    except Exception as unparsable:  # noqa: BLE001 — exit-0 경계
        # 원문은 싣지 않는다 — 도구 응답 안의 것이 진단 출력으로 새는 자리다.
        journal.failure(
            f"the hook payload could not be parsed — {len(text)} chars, "
            f"{type(unparsable).__name__}", unparsable,
        )
        return 0
    if payload.event() != EVENT:
        journal.note(f"unexpected event for the PostToolUse entry — {payload.event()!r}; nothing done")
        return 0
    if not payload.cwd():
        # 프로세스 cwd 로 대신 귀속시키지 않는다 — 남의 프로젝트에 적게 된다.
        journal.note("unidentified: missing cwd")
        return 0
    try:
        site = resolve_site(payload.cwd(), payload.session())
    except Exception as unresolvable:  # noqa: BLE001 — exit-0 경계
        journal.failure("the store site could not be resolved", unresolvable)
        return 0
    if site is None:
        return 0  # 저장소 없는 프로젝트 — 정상이라 조용하다.
    sited = site.journal(HOOK_NAME)
    run_stages(host, site, payload, sited, clock)
    return 0


def run_stages(
    host: str, site: HookSite, payload: HookPayload, journal: HookJournal,
    clock: StageClock,
) -> None:
    """세 단계 — 각각 제 예외 경계와 창을 가진다."""
    outcomes: list[dict[str, object]] = []

    def stage(name: str, budget: float, body: Callable[[Callable[[], float]], object]) -> None:
        window = clock.stage(budget)
        started = clock.elapsed_ms()
        if window.expired():
            outcomes.append({"stage": name, "outcome": "deadline", "elapsed_ms": 0})
            return
        try:
            result = body(window.remaining)
            outcome = "ok" if result is None else str(result)
        except Exception as failure:  # noqa: BLE001 — 단계 경계: 다음 단계는 계속된다
            outcome = f"error:{type(failure).__name__}"
        outcomes.append({
            "stage": name, "outcome": outcome,
            "elapsed_ms": clock.elapsed_ms() - started,
        })

    def bind(remaining: Callable[[], float]) -> object:
        # 결속의 종류(bound·idempotent·conflict·unidentified)가 진단에 남는다.
        # 응답 칸의 값을 그릇째 넘긴다 — 사전·글로 접으면 Claude Code 의 내용 블록 열이
        # 빈 값이 된다. 그릇은 읽는 쪽이 벗긴다.
        return site.note_tool_response(
            payload.tool_name(), payload.tool_response_value(),
            timeout_seconds=remaining(),
        )

    def files(remaining: Callable[[], float]) -> object:
        wrote, skipped = post_tool_use.observe_files(site, payload, journal, remaining)
        if skipped:
            return f"partial:skipped={skipped}"
        return "wrote" if wrote else "none"

    def reminder(remaining: Callable[[], float]) -> object:
        decision = reminder_hook.apply_state(host, site, payload, timeout_seconds=remaining())
        if decision in OUTPUT_DECISIONS:
            # 이 이벤트에서는 출력이 없다 — 값이 왔다는 사실만 남긴다.
            return f"contract:{decision}"
        return decision or "none"

    stage("bind", BIND_BUDGET_SECONDS, bind)
    stage("files", FILES_BUDGET_SECONDS, files)
    stage("reminder", REMINDER_BUDGET_SECONDS, reminder)
    journal.note(json.dumps({
        "host": host, "event": EVENT, "session": payload.session(),
        "request": payload.reminder_request(host), "call": payload.tool_use(),
        "stages": outcomes, "elapsed_ms": clock.elapsed_ms(),
    }, ensure_ascii=False))
