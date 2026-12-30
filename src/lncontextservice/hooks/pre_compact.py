"""pre_compact — Claude Code **PreCompact** 훅 엔트리 (보존 지시).

압축기에게 «무엇을 남기고 무엇을 접을지»를 평문으로 말한다(:class:`~lncontext.
hooks.preservation_notice.PreservationNotice`). 이 무대에서는 창을 우리가 다시 쓸
수 없으므로 «문서화 경계 prune»이 **지시**로 번역된다.

★**저장소 옆 압축 표식과는 다른 일이다.** :mod:`~lncontextservice.surface.
cc_precompact_hook` 은 «압축이 있었다»를 파일로 찍어 서버의 본문 장부를 비운다.
이쪽은 «요약에 무엇을 남겨라»를 말한다. 둘은 같은 이벤트에 서지만 소비자가 다르고
(서버 ⊥ 압축기) 실패의 뜻도 다르므로, 한 프로세스에 합치면 한쪽의 실패가 다른
쪽을 조용히 끈다. 배선은 같은 ``PreCompact`` 배열에 **둘 다** 선다.

★**평문만 낸다**: 실측으로 요약문 안에 들어가는 채널은 평문 stdout 하나이고,
``hookSpecificOutput.additionalContext`` 로 내면 JSON이 원문 텍스트로 눕기만 한다.

★**압축을 막지 않는다**: 저장소가 없으면 출력 없이 exit 0이고, 본문이 실패해도
지시만 사라질 뿐 압축은 그대로 간다(은 *숨기지 말라*이지 *막으라*가 아니다).

설치(``.claude/settings.json``)::

    "PreCompact": [{"matcher": "*", "hooks": [{"type": "command",
      "command": "PYTHONPATH=<repo>/src <python3> -m lncontextservice.hooks.pre_compact"}]}]

  - stdin = CC 훅 JSON payload(``cwd``·``trigger``)
  - stdout = 보존 지시 평문
  - 항상 exit 0
"""

from __future__ import annotations

import sys

from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.preservation_notice import PreservationNotice

HOOK_NAME = "pre_compact"


def handle(
    site: HookSite, payload: HookPayload, journal: HookJournal
) -> bool:
    """보존 지시를 stdout으로 낸다 — 냈으면 참(시험 seam)."""
    text = PreservationNotice(site.supply(journal, site.supply_request("compact"))).text()
    if not text:
        return False
    sys.stdout.write(text)
    sys.stdout.write("\n")
    journal.note(
        f"PreCompact trigger={payload.trigger()!r} — preservation "
        f"instruction of {len(text)} characters"
    )
    return True


def main() -> int:
    """**항상 exit 0** — 규율은 :func:`~lncontextservice.hooks.hook_entry.run_hook` 이 진다."""
    return run_hook(HOOK_NAME, handle, namespace="claude")


if __name__ == "__main__":
    sys.exit(main())
