"""session_start — Claude Code **SessionStart** 훅 엔트리와 공급 본체.

조립기(:class:`~lncontextservice.hooks.warm_supply.WarmSupply`)를 불러 공급 본문을
한 번만 만든다. Claude Code 엔트리는 그 결과를 stdout 평문으로
내고, Codex 엔트리(:mod:`lncontextservice.hooks.codex_session_start`)는 같은
본문을 공식 ``hookSpecificOutput`` JSON 봉투에 싣는다. 첫 warm-up과
컴팩션 후 재공급은 여전히 **같은 이 공급 본체**를 지난다 —
골격 하나에 호스트 봉투 여럿.

★**``resume`` 은 주입하지 않는다**: 재개는 전사를 복원하므로 옛 주입까지 되살아
난다. 다시 넣으면 같은 문구가 겹겹이 쌓인다 — 주입은 휘발이 아니라 **대화로 굳는
다**(계승 무대 실측).

★**모르는 source는 주입한다**: 보류의 근거는 «중복»이라는 관측 하나뿐이고, 그
관측이 없는 값을 보류하면 «주입이 왜 안 뜨지»가 조용히 생긴다. 모르는 값은 일지에
크게 남고(아래) 공급은 그대로 간다 — 잘못 실으면 한 번 더 실리는 비용이고, 잘못
빼면 세션이 좌표를 잃는다.

★**source를 언제나 일지에 남긴다 — 이것이 실측 항목이다.** «컴팩션 직후 어느
훅이 어느 source로 오는가»는 이 무대에서 아직 안 재 본 것이다(계승 무대에서는
``startup``·``clear`` 만 관측됐다). 그 답은 추론이 아니라 관측으로만 서므로, 이
훅은 부를 때마다 받은 값을 ``.ln_context/hooks.log.<slot>`` 에 적는다. 주입한 판정도 함께
적어 «왔는데 안 실은 것»과 «오지도 않은 것»이 갈린다.

★**공급하는 SessionStart는 본문 장부의 새 노출 세대다**: startup·clear·compact
모두 모델 문맥을 새로 여는 같은 epoch라 재공급 직전에 저장소 옆 표식을 찍는다.
resume은 전사를 복원하므로 공급도 표식도 없다. MCP 서버는 다음 예약·검색 진입에서
그 표식을 읽어
``already_shown_nos`` 를 낳는 «이미 건넨 본문» 장부와 지도 산문 장부를 함께
비운다. 주입과 장부 리셋이 같은 기점을 물어야 «모델은 잊었는데 서버만 이미
보여 줬다고 아는» 어긋남이 생기지 않는다.

★**SessionStart는 상기 칸의 초기화 지점이다**: source와 무관하게 — resume
포함 — 이 세션 키의 계수와 조회·기록 표식을 되돌린다(:func:`~lncontextservice.hooks.
reminder_hook.start_session`). 그 실패는 일지에 남고 공급을 막지 않는다.

★**MCP 문면 상한이 모자라면 공급 앞에 경고 한 문단을 싣는다**(Claude Code 엔트리만):
Claude Code 는 MCP 설명서와 도구 설명을 환경 변수 하나의 값에서 자르므로, 이 세션이
실제로 받은 값을 경계에서 읽어 :mod:`~lncontextservice.hooks.description_cap_notice` 에
넘긴다. 공급 본문이 비어도 경고는 선다 — 재료가 없는 저장소에서도 설명서는 잘린다.
``resume`` 은 공급과 같은 이유로 보류한다. 그 계산의 실패는 일지에 남고 공급을 막지
않는다. Codex 엔트리와 공용 :func:`supply_text` 에는 싣지 않는다.

설치(Claude Code ``.claude/settings.json``)::

    "SessionStart": [{"hooks": [{"type": "command",
      "command": "PYTHONPATH=<repo>/src <python3> -m lncontextservice.hooks.session_start"}]}]

  - stdin = CC 훅 JSON payload(``source``·``cwd``)
  - stdout = 주입 평문(있을 때) — ★평문이다. JSON을 내면 중괄호가 대화에 눕는다.
  - 항상 exit 0
"""

from __future__ import annotations

import sys
import time
from typing import FrozenSet

from lncontextservice.hooks import reminder_hook
from lncontextservice.hooks.description_cap_notice import description_cap_notice
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
from lncontextservice.surface.session_state import EPOCH_SOURCE_CLEAR
from lncontextservice.mcp_description_cap import (
    CAP_REQUIRED,
    CAP_VARIABLE,
    effective_description_cap,
)

HOOK_NAME = "session_start"

# 관측된 source 값들 — 계승 무대에서 실제로 온 것 둘 + 컴팩션 자리의 후보.
SOURCE_STARTUP = "startup"
SOURCE_CLEAR = EPOCH_SOURCE_CLEAR
SOURCE_COMPACT = "compact"
SOURCE_RESUME = "resume"

# 보류는 **하나뿐**이다(모듈 도크) — 목록이 «주입할 것»이 아니라 «보류할 것»인
# 이유가 그것이다: 모르는 값이 늘어도 공급이 조용히 멈추지 않는다.
WITHHELD_SOURCES: FrozenSet[str] = frozenset({SOURCE_RESUME})

# 이미 본 값들 — 이 집합 밖의 값이 오면 일지가 «처음 보는 source»라고 말한다.
KNOWN_SOURCES: FrozenSet[str] = frozenset(
    {SOURCE_STARTUP, SOURCE_CLEAR, SOURCE_COMPACT, SOURCE_RESUME}
)


def handle(
    site: HookSite, payload: HookPayload, journal: HookJournal
) -> bool:
    """Claude Code 도크 — 상기 칸을 되돌리고 (모자라면) 상한 경고와 공급 본체를 stdout 평문으로 낸다."""
    reminder_hook.start_session("claude", site, payload)
    notice = _description_cap_notice(payload, journal)
    text = supply_text(site, payload, journal)
    parts = [part for part in (notice, text) if part]
    if not parts:
        return False
    sys.stdout.write("\n\n".join(parts))
    sys.stdout.write("\n")
    return True


def _description_cap_notice(payload: HookPayload, journal: HookJournal) -> str:
    """이 세션의 MCP 문면 상한이 모자라면 경고 한 문단 — 프로세스 환경은 여기서 읽는다.

    ★지연 import: 환경을 읽는 유일한 자리(:mod:`~lncontextservice.surface.
    server_environment`)와 설치기 명령의 조립 자리(:mod:`~lninstallbase.
    locations`)는 이 갈래에서만 문다 — 보류된 source 는 둘 다 안 연다.
    """
    source = payload.source()
    if source in WITHHELD_SOURCES:
        return ""
    try:
        from lncontextservice.surface.server_environment import process_environment

        environ = process_environment()
        cap = effective_description_cap(environ)
        if cap.is_sufficient():
            return ""
        from lninstallbase.locations import InstallerLocations

        notice = description_cap_notice(
            environ, InstallerLocations.from_runtime().global_command()
        )
    except Exception as failure:  # noqa: BLE001 — 공급을 막지 않는 경계다(모듈 도크).
        journal.failure(
            f"SessionStart source={source!r} — the MCP description cap could "
            "not be checked (the supply continues)",
            failure,
        )
        return ""
    journal.note(
        f"SessionStart source={source!r} — {CAP_VARIABLE} is {cap.state} "
        f"(raw {cap.raw_value!r}, effective {cap.effective_characters}); "
        f"ln-context needs {CAP_REQUIRED} — warned the session that the "
        "manual and tool descriptions arrive cut"
    )
    return notice


def supply_text(
    site: HookSite, payload: HookPayload, journal: HookJournal
) -> str:
    """source를 재고 호스트 독립적인 주입 본문 하나를 돌려준다."""
    source = payload.source()
    if source not in KNOWN_SOURCES:
        journal.note(
            f"first sighting of SessionStart source={source!r} — the supply "
            "goes ahead (the only ground for withholding is a duplicate)"
        )
    if source in WITHHELD_SOURCES:
        journal.note(
            f"SessionStart source={source!r} — withheld (the transcript is "
            "restored, so this would duplicate)"
        )
        return ""
    _mark_context_epoch(site, journal, time.time(), source)
    # 공급 요청은 이 자리의 신뢰된 세션 키와 이유로 선다 — 키를 모르면 범위
    # 없는 요청이고 조립기가 «범위 미확인» 구획으로 답한다.
    request = site.supply_request(source)
    text = SessionSupplyNotice(site.supply(journal, request)).text()
    if not text:
        journal.note(
            f"SessionStart source={source!r} — stayed silent, no material to "
            "carry"
        )
        return ""
    journal.note(
        f"SessionStart source={source!r} — supplied {len(text)} characters"
    )
    return text


def _mark_context_epoch(
    site: HookSite, journal: HookJournal, now: float, source: str
) -> bool:
    """재공급과 같은 경계에 노출 세대 표식을 찍는다 — 실패해도 공급은 계속 간다."""
    if site.mark_context_epoch(now, source):
        journal.note(
            f"SessionStart source={source!r} — context epoch announced "
            "(reset point for the already-shown ledger of create_draft and "
            "retrieve_nodes)"
        )
        return True
    journal.note(
        f"SessionStart source={source!r} — the context epoch could not be "
        "announced (the supply continues, but the already-shown ledger of "
        "create_draft and retrieve_nodes may not be cleared)"
        + _session_note(site)
    )
    return False


def _session_note(site: HookSite) -> str:
    """알림이 안 선 이유가 세션 키 결손이면 그 사실을 일지 문장에 잇는다."""
    session = getattr(site, "session", None)
    if session is None:
        return ""
    key = session()
    if key.is_known():
        return ""
    return (
        f" — no session key (namespace {key.namespace!r} · session "
        f"{key.session_id!r}); session tracking needs both"
    )


def main() -> int:
    """**항상 exit 0** — 규율은 :func:`~lncontextservice.hooks.hook_entry.run_hook` 이 진다."""
    return run_hook(HOOK_NAME, handle, namespace="claude")


if __name__ == "__main__":
    sys.exit(main())
