"""cc_precompact_hook — Claude Code **PreCompact** 훅 엔트리 (0.3).

호스트가 대화를 접기 직전에 그 사실을 **그 세션의 epoch** 로 알린다 — 저장소 옆
세션 운용 파일에 적는다. 그것이 이
자리가 지금 하는 일의 전부다.

왜 필요한가: 대면은 «이번 수명에 이미 건넨 본문»을 다시 싣지 않는데(:class:`
~lncontextservice.surface.delivered_bodies.DeliveredBodies`), 그 «수명»의 전제가 «행위자의
컨텍스트가 이어져 있다»는 것이다. 호스트가 컨텍스트를 접으면 그 전제가 깨져 서버의
기억과 행위자가 실제로 쥔 것이 어긋난다. 압축은 **관측 가능한 사건**이므로 그 어긋
남은 추측이 아니라 신호로 닫힌다.

★**훅은 MCP 클라이언트가 아니다.** stdin으로 payload를 받고 stdout에 평문을 내는
단발 프로세스라 서버에게 직접 말할 창구가 없다. 그래서 신호는 파일로 가고, 서버는
표면 진입에서 제 세션의 미소비 epoch 를 확인한다 — 만료 판정자가 «표면 진입 확인
단독»으로 선 것과 같은 결이라 데몬도 폴링도 늘지 않는다. 세션은 payload 의
``session_id`` 로 안다 — 없으면 알리지 않고 그 사실을 stderr 에 남긴다.

★**압축을 막지 않는다**: 무슨 일이 있어도 exit 0이고 stdout은 비어 있다. 알림을
못 하면 그 사실이 stderr로 loud하게 뜨고 압축은 그대로 진행된다 — 규칙 13은
*숨기지 말라*이지 *막으라*가 아니다.

★**지금은 epoch 알림만 한다.** 계승 0.2의 이 자리는 «무엇을 남길지»를 stdout 평문으로
지시했다(실측: 이 채널만 요약문 안에 들어간다). 그 지시를 0.3의 항목 체계로 다시
세우는 것은 훅 인테이크 국면의 일이고, 이 파일은 그때 그 자리를 여기 붙일 수 있게
형태만 잡아 둔다.

저장소를 찾는 자리는 하나다: payload의 ``cwd`` 아래 ``.ln_context/store.sqlite3``
— 프로젝트 층 규약이다. env로 저장소를 못박는 갈래는 없다(:mod:`~lncontext.
surface.store_discovery` 모듈 도크): 이 훅은 호스트가 그 대화의 자리를 payload로
말해 주는 자리라, 못박기를 두면 «어느 프로젝트의 압축인가»를 호스트가 아는데도
배선이 덮어쓰게 된다.

설치(프로젝트의 ``.claude/settings.json`` — **2단계 설치기가 세운다**:
:mod:`~lncontextservice.installer.claude_hook_wiring`)::

    "PreCompact": [{"matcher": "*", "hooks": [{"type": "command",
      "command": "PYTHONPATH=<repo>/src <python3> -m "
                 "lncontextservice.surface.cc_precompact_hook", "timeout": 10}]}]

  그 파일이 사용자의 것이라는 사실은 **안 고칠 이유가 아니다** — 우리 그룹만
  얹고 남의 이벤트·그룹·최상위 칸은 한 글자도 안 건드리며, 우리 자리에 다른
  값이 서 있으면 덮지 않고 차이를 보고한다.

  - stdin = CC가 넘기는 훅 JSON payload(``cwd``·``trigger``)
  - stdout = 비어 있음 (지금 국면)
  - 항상 exit 0
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Optional

if TYPE_CHECKING:
    from lncontextservice.hooks.hook_site import HookSite

PROJECT_STORE = Path(".ln_context") / "store.sqlite3"


def database_path(payload: Mapping[str, Any]) -> Optional[str]:
    """알림이 갈 저장소 — 못 찾으면 ``None``(그 사실을 부르는 쪽이 말한다)."""
    cwd = str(payload.get("cwd") or "").strip()
    if not cwd:
        return None
    return str(Path(cwd) / PROJECT_STORE)


def handle(payload: Mapping[str, Any], now: float) -> bool:
    """압축을 그 세션의 epoch 로 알린다 — 알렸으면 참(시험 seam).

    **예외를 밖으로 내보내지 않는다**: 여기서 새면 압축이 훅의 실패로 늦어진다.
    """
    try:
        path = database_path(payload)
        if path is None:
            sys.stderr.write(
                "cc_precompact_hook: no store found — the payload carries "
                "no cwd; this compaction is not reported to the server "
                "(bodies already sent may not be sent again)\n"
            )
            return False
        site = _site(payload)
        trigger = str(payload.get("trigger") or "")
        if site is None:
            # 저장소의 자리는 발견이 정한다(redirect 를 지날 수도 있다) — 짐작한 경로를 말하지 않는다.
            sys.stderr.write(
                f"cc_precompact_hook: no store found from {payload.get('cwd')} — this "
                "compaction is not reported (bodies already sent may not be "
                "sent again)\n"
            )
            return False
        # 세션별 epoch 다: 저장소 옆 세션 운용 파일에 알린다. 옛 전역 표식은 더 찍지 않는다.
        if not site.mark_context_epoch(now, f"precompact:{trigger}"):
            sys.stderr.write(
                "cc_precompact_hook: the context epoch could not be announced "
                f"(session {str(payload.get('session_id') or '')!r}); bodies "
                "already sent may not be sent again\n"
            )
            return False
        sys.stderr.write(
            "cc_precompact_hook: context epoch announced to the session state beside the store\n"
        )
        return True
    except Exception as failure:  # noqa: BLE001 — 도크의 그 자리다.
        sys.stderr.write(
            f"cc_precompact_hook: marking failed — {failure} "
            "(compaction proceeds)\n"
        )
        return False


def _site(payload: Mapping[str, Any]) -> Optional["HookSite"]:
    """cwd 의 프로젝트가 선 자리 — 저장소 옆. 없으면 ``None``.

    판정은 훅 자리 해소기와 같은 한 함수다(:func:`~lncontextservice.hooks.hook_site.
    site_from_payload_cwd`). 이 엔트리는 Claude Code 의 것이라 이름공간이 ``claude`` 다.
    """
    from lncontextservice.hooks.hook_site import site_from_payload_cwd

    cwd = str(payload.get("cwd") or "").strip()
    return site_from_payload_cwd(
        cwd, str(payload.get("session_id") or ""), namespace="claude"
    )


def main() -> int:
    """stdin payload를 :func:`handle` 로 흘린다 — **항상 exit 0**."""
    payload: Mapping[str, Any] = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
    except Exception as unparsable:  # noqa: BLE001 — payload 없이도 간다.
        sys.stderr.write(
            f"cc_precompact_hook: payload could not be read — {unparsable}; "
            "without a cwd there is no store to mark\n"
        )
    handle(payload, time.time())
    return 0


if __name__ == "__main__":
    sys.exit(main())
