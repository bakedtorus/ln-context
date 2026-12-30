"""post_tool_use — PostToolUse 의 **파일 관측** 처리기(옛 단독 엔트리는 호환으로 남는다).

★**설치기가 세우는 명령은 이제 호스트별 통합 진입점이다**(:mod:`~lncontextservice.hooks.
post_tool_dispatch` — 결속·파일 관측·상기가 한 프로세스). 이 모듈의
:func:`observe_files` 가 그 안의 파일 관측 단계이고, ``main`` 은 옛 배선을 받은
프로젝트가 이행 전까지 도는 호환 진입점이다.

파일 접근 목록의 **공급원**이다. 도구 호출이 끝날 때마다 불려, 파일 도구였으면 그
경로를 저장소 옆 관측 파일에 append 한다(:class:`~lncontextservice.hooks.
observed_paths_file.ObservedPathsFile` · 패치 하나가 파일 여럿을 고치면 줄도 여럿).

★**무대가 둘인데 엔트리는 하나다**: Codex의 훅 봉투는 CC와 동형이라(같은 이름의
``tool_name``·``tool_input``·``cwd``) 이 엔트리가 그대로 선다. 갈리는 것은 그
안의 ``tool_input`` 모양뿐이고, 그것을 아는 자리는 :mod:`~lncontextservice.hooks.
file_tool_table` 하나다. Codex 패치는 성공이 확인될 때만 «씀»이고, 나머지는
«고치려 했다»다. Bash의 제한된 명령 해석은 «읽기 후보»만 낳으며 명령 결과가
성공이어도 읽음을 확정하지 않는다. 호출 식별자는 완료 이벤트의
재전달을 가르고 출처를 표시한다. 인자·응답 전문은 운용 장부에 복제하지 않는다.

★**항목이 아니다 · DB 밖이다**: 파일을 만진 흔적은 결정도 그 해석도 아니라 판 열에
누울 자격이 없고, 백업에 실리면 커밋마다 잡음이 자란다(:mod:`~lncontextservice.hooks.
observed_path`). 그래서 훅이 저장소에 하는 일은 **읽기와 이 파일 append**뿐이다.

★**stdout이 없다**: 이 자리에서 무언가를 내면 도구 호출마다 대화에 한 덩이씩
쌓인다. 관측은 조용히 파일로 가고, 그 재료가 말을 하는 자리는 ``SessionStart`` 다.

★**빨라야 한다**: 이 훅은 모든 도구 호출 뒤에 선다. 그래서 저장소를 열지 않고
(sqlite 연결 0) 파일시스템도 안 두드린다(경로 절대화는 문자열 계산뿐).

설치(``.claude/settings.json`` — 통합 진입점)::

    "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command",
      "command": "ln-context-hook lncontextservice.hooks.claude_post_tool_use"}]}]

Codex(``~/.codex/hooks.json``)는 ``lncontextservice.hooks.codex_post_tool_use`` 를 matcher ``.*`` 로 받는다(:mod:`~lncontextservice.installer.codex_hook_wiring`).

  - stdin = 훅 JSON payload(``tool_name``·``tool_input``·``tool_response``·``cwd``)
  - stdout = 없음
  - 항상 exit 0
"""

from __future__ import annotations

import sys
import time
from dataclasses import replace
from typing import Callable, Optional, Tuple

from lncontextservice.hooks.file_tool_table import observed_from_tool
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.shell_read_candidates import SHELL_TOOL_NAME
from lncontextservice.hooks.supply_request import LOCAL_SOURCE

HOOK_NAME = "post_tool_use"


def handle(site: HookSite, payload: HookPayload, journal: HookJournal) -> bool:
    """옛 단독 진입점의 몸 — 결속 한 번 뒤 파일 관측(통합 진입점은 둘을 따로 부른다)."""
    # ln-context 도구 응답에서 연결 문맥을 읽어 세션과 결속한다.
    # 파일 도구가 아닌 호출이라 아래의 관측과는 무관하다. 응답은
    # 그릇째 넘긴다 — 통합 진입점의 결속 단계와 같은 값이다.
    site.note_tool_response(payload.tool_name(), payload.tool_response_value())
    wrote, _skipped = observe_files(site, payload, journal)
    return wrote


def observe_files(
    site: HookSite, payload: HookPayload, journal: HookJournal,
    remaining: Optional[Callable[[], float]] = None,
) -> Tuple[bool, int]:
    """파일 도구면 관측 줄들 — (하나라도 적었나, 시한에 밀려 못 보낸 수).

    ``remaining`` 은 통합 진입점의 단계 창이다 — 파일마다 예산을
    새로 시작하지 않고 남은 시간이 없으면 나머지는 미시도로 세어 일지에 남긴다.

    줄이 여럿인 것은 Codex의 ``apply_patch`` 가 파일 여럿을 한 호출로 고치기
    때문이다. 그 자리에서 **하나도 못 읽었으면 조용히 넘기지 않는다** — 형식이
    바뀌는 날 «왜 목록이 비지» 대신 일지의 그 줄이 답해야 한다.

    ``tool_response`` 를 함께 넘기는 것은 그 갈래의 행위 값이 응답에 달렸기
    때문이다. 응답을 못 꺼낸 자리는 일지에 안 남는다 — 그것은 관측 불가가 아니라
    **아는 데까지 적은 것**이고, 목록에 «고치려 했다»로 이미 서 있다.
    """
    observed, unreadable = observed_from_tool(
        payload.tool_name(),
        payload.tool_input(),
        payload.tool_response(),
        payload.execution_cwd(),
        time.time(),
        shell_outcome=payload.shell_outcome(),
    )
    if unreadable is not None:
        metadata = (
            f", {payload.shell_metadata_diagnostic()}"
            if payload.tool_name() == SHELL_TOOL_NAME
            else ""
        )
        journal.note(
            f"{unreadable} (session={payload.session()!r}, "
            f"turn={payload.turn()!r}, call={payload.tool_use()!r}{metadata})"
        )
    if not observed:
        return False, 0  # 파일 도구가 아니거나 경로가 없다 — 정상이라 조용하다.
    sink = site.observed_paths()
    wrote = False
    skipped = 0
    for index, one in enumerate(observed):
        if remaining is not None and remaining() <= 0.0:
            skipped = len(observed) - index
            journal.note(
                f"file observation budget exhausted — {skipped} of "
                f"{len(observed)} observation(s) not attempted "
                f"(session={payload.session()!r}, call={payload.tool_use()!r})"
            )
            break
        if (
            payload.session()
            or payload.tool_use()
            or payload.tool_name() == SHELL_TOOL_NAME
        ):
            one = replace(
                one,
                session_id=payload.session(),
                turn_id=payload.turn(),
                tool_use_id=payload.tool_use(),
                tool_name=payload.tool_name(),
            )
        # 귀속 키의 반쪽 — 이 자리가 쥔 호스트를 찍는다; 출처 이름공간은 로컬이다.
        key = site.session()
        if key.is_known() and key.session_id == one.session_id:
            one = replace(
                one, host=key.namespace,
                source_namespace=LOCAL_SOURCE,
            )
        failure = (
            sink.append(one) if remaining is None
            else sink.append(one, timeout_seconds=remaining())
        )
        if failure is not None:
            journal.note(failure)
            continue
        wrote = True
    if payload.tool_name() == SHELL_TOOL_NAME:
        journal.note(
            f"Bash candidates={len(observed)}, stored={wrote}, "
            f"command_outcome={payload.shell_outcome()}, "
            f"{payload.shell_metadata_diagnostic()}, "
            f"session={payload.session()!r}, turn={payload.turn()!r}, "
            f"call={payload.tool_use()!r}"
        )
    return wrote, skipped


def main() -> int:
    """**항상 exit 0** — 규율은 :func:`~lncontextservice.hooks.hook_entry.run_hook` 이 진다."""
    return run_hook(HOOK_NAME, handle)


if __name__ == "__main__":
    sys.exit(main())
