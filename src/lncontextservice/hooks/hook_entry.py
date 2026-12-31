"""hook_entry — 훅 엔트리 셋이 공유하는 **exit-0 골격**.

관측 훅은 흐름을 바꾸지 않는다. 종료 상기는 정상 반환으로 후속 작업을 요청한다.
어느 쪽도 프로세스 오류로 사용자 턴을 실패시키지 않는다 — **무슨 일이 있어도 exit 0.**

★**보호는 handle 밖까지 덮는다**: payload 파싱·저장소 발견·일지 자리 해석까지
전부 이 골격 안이다. 계승 무대에서 정확히 이 자리가 한 번 새서(저장소 자리 해석이
try 밖에 있었다) traceback + 비0 종료가 그대로 턴에 튄 적이 있다.

★**삼키되 조용하지 않다**: 삼킨 예외는 사슬의 고리마다 종류, 메시지, 프레임으로
:class:`~lncontextservice.hooks.hook_journal.HookJournal` 에 간다. 저장소를 못 찾아 일지 자리가 없으면 stderr가
받는다 — 조용한 폴백보다 시끄러운 실패가 낫다.

★**저장소 부재는 실패가 아니라 상태다**: 훅은 전역 설정으로도 물릴 수 있어
«.ln_context/가 없는 프로젝트»에서 도는 것이 정상이다. 그때 할 일은 아무것도 안
하고 나가기 하나이고, 그 사실은 일지에 **적지 않는다** — 정상 상태를 매 도구
호출마다 적으면 그 파일이 곧 잡음이 된다.
"""

from __future__ import annotations

import logging
import sys
from typing import Callable, Optional

from lnportableio.file_lock import reconfigure_stdio_utf8
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite, site_from_payload_cwd

logger = logging.getLogger(__name__)

# 훅 하나가 하는 일 — 자리와 payload를 받아 «무엇을 했나»를 답한다(시험 seam).
HookHandler = Callable[[HookSite, HookPayload, HookJournal], bool]
# payload 로 자리를 정하는 일 — ``cwd`` 하나로 못 정하는 호스트의 엔트리가 제 것을 준다.
SiteResolver = Callable[[HookPayload, HookJournal], Optional[HookSite]]


def run_hook(
    name: str, handle: HookHandler, raw: Optional[str] = None,
    without_store: Optional[Callable[[HookPayload, HookJournal], bool]] = None,
    namespace: str = "",
    parse_payload: Callable[[str], HookPayload] = HookPayload.parse,
    use_process_cwd: bool = True,
    resolve_site: Optional[SiteResolver] = None,
) -> int:
    """stdin → payload → 자리 → *handle*. **언제나 0을 돌려준다.**

    *raw* 를 주면 stdin을 안 읽는다(시험의 주입점). 안 주면 stdin 전량을 읽는데,
    읽기 자체가 실패해도(파이프가 닫힌 자리) 그 실패는 여기서 끝난다.
    *namespace* 는 이 엔트리가 서는 호스트의 이름(``claude``·``codex``)이다 —
    세션 키의 반쪽이라 엔트리가 스스로 말한다. *resolve_site* 를 주면 자리는 그것이 정하고(*use_process_cwd* 는 쓰지
    않는다), 안 주면 payload 의 ``cwd`` 에서 찾는다.
    """
    journal = HookJournal.beside(None, name)
    if raw is None:
        # 실 stdin 을 읽는 자리에서만 — 시험이 raw 로 주입할 때는 그 스트림이
        # 시험 하네스의 것이라 건드리지 않는다.
        reconfigure_stdio_utf8()
    try:
        text = sys.stdin.read() if raw is None else raw
    except Exception as unreadable:  # noqa: BLE001 — 도크의 그 자리다.
        journal.failure(
            "stdin could not be read — leaving without a payload", unreadable
        )
        return 0
    try:
        payload = parse_payload(text)
    except Exception as unparsable:  # noqa: BLE001 — 도크의 그 자리다.
        # 원문 조각은 싣지 않는다 — 도구 응답 안의 것이 진단으로 샐 수 있다.
        journal.failure(
            f"the hook payload could not be parsed — {len(text)} chars, "
            f"{type(unparsable).__name__}",
            unparsable,
        )
        return 0
    try:
        site = None
        if resolve_site is not None:
            site = resolve_site(payload, journal)
        elif payload.cwd() or use_process_cwd:
            site = site_from_payload_cwd(payload.cwd(), payload.session(), namespace=namespace)
    except Exception as unresolvable:  # noqa: BLE001 — 도크의 그 자리다.
        journal.failure("the store site could not be resolved", unresolvable)
        return 0
    if site is None:
        if without_store is not None:
            try:
                without_store(payload, journal)
            except Exception as failure:  # noqa: BLE001 — 같은 exit-0 경계.
                journal.failure("the hook without a store failed", failure)
        return 0  # 저장소 없는 프로젝트 — 정상이라 조용하다(모듈 도크).
    sited = site.journal(name)
    try:
        handle(site, payload, sited)
    except Exception as failure:  # noqa: BLE001 — 도크의 그 자리다.
        sited.failure(
            f"the hook body failed — the session and compaction continue "
            f"(event={payload.event()!r})",
            failure,
        )
    return 0
