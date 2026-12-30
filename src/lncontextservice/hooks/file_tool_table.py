"""file_tool_table — 호스트 도구 이름 → **어느 칸이 경로이고 무엇을 한 것인가**.

``PostToolUse`` payload는 도구마다 다른 모양의 ``tool_input`` 을 나른다. 그 모양을
아는 자리를 표 하나로 모은다 — 훅 본문이 ``if tool == "Read"`` 를 늘어놓기 시작하면
도구가 늘 때마다 고칠 자리가 흩어지고, 빠뜨린 하나는 조용히 관측되지 않는다.

★**Bash는 제한된 리터럴 해석기의 후보를 받는다**. 지원표의 단순
명령만 해석하며 복합 구문·확장·리다이렉션·목록 검색은 보류한다. 명령 결과와
파일 접근의 확실성은 별개라 종료 0도 후보를 읽음으로 바꾸지 않는다.

★**행위는 도구가 아니라 결과로 적는다**: ``Edit``·``Write``·``MultiEdit``·
``NotebookEdit`` 는 전부 «씀»이고 ``Read`` 는 «읽음»이다. 소비처가 묻는 것은
«이 파일을 어디까지 했나»이지 «무슨 도구를 썼나»가 아니다.

★**표의 도구와 ``apply_patch`` 는 답을 얻는 자리가 갈린다**: :data:`FILE_TOOLS` 의
CC 도구들은 경로를 **구조화된 칸**으로 주고, 그 도구가 성공하면 그 일이 실제로
일어난 것이라 응답을 안 보고 ``read``·``write`` 로 **결과**를 적는다.
``apply_patch`` 는 그렇지 않다 — 패치를 걸었다는 것까지는 ``tool_input`` 이 말하고
**붙었는지 튕겼는지는 ``tool_response`` 만 안다.** 그래서 그 갈래는 응답을 함께
받아, 성공이 **확인된** 패치만 :data:`~lncontextservice.hooks.observed_path.OP_WRITE` 로
올리고 나머지는 전부 :data:`~lncontextservice.hooks.observed_path.OP_TRIED_TO_PATCH` 로
남긴다 — 실패·무변경뿐 아니라 **모르는 응답·응답 없음**도 그쪽이다(실패를 «성공으로» 올리지 않는다 · 모르면 시도로 남으므로 거짓이 안 생긴다).
튕긴 패치가 목록에 남는 것은 옳다: 고치려다 실패했으면 그 일이 안 끝난 것이고,
이 목록의 쓰임은 «어디서 하다 말았나»의 좌표다.

★**칸이 없는 무대가 하나 있다 — Codex의 ``apply_patch``.** 그쪽은 편집을 구조화된
칸으로 주지 않고 패치 전문 문자열 하나로 주고, 성패도 응답 문자열로만 준다. 그
문자열들을 읽는 일은 «형식을 읽는 일»이라 성질이 달라 별도 모듈에 산다 —
입력의 형식은 :mod:`~lncontextservice.hooks.patch_file_headers` 가, 출력의 문면은
:mod:`~lncontextservice.hooks.patch_apply_outcome` 이 소유한다(둘이 갈린 이유는 뒤
모듈의 도크에 있다: 입력은 도구가 강제하는 계약이고 출력은 사람 읽으라고 지은
문장이다). 여기서는 그 둘을 **얇게 부르기만** 한다. 훅 본문이 표와 해석기들을
각각 부르게 하지 않는 것은 이 모듈의 존재 이유 그대로다: 훅 본문이 도구 이름으로
갈래를 트기 시작하면 고칠 자리가 다시 흩어진다. 의존은 이 방향 하나뿐이라
(해석기들은 이 표를 모른다) 어느 쪽을 통째로 빼도 지울 것은 import 하나와 아래
분기 한 줄이고, ``FILE_TOOLS`` 는 그대로 선다.

★**답은 여럿이고, «못 읽었다»가 함께 온다**: 패치 하나가 파일 여럿을 고치므로
관측도 여럿이다. 그리고 헤더를 하나도 못 찾은 패치는 «만진 파일이 없다»가 아니라
**«이 꼴은 우리가 못 읽는다»**이므로, 조용히 빈 답으로 접지 않고 사유를 함께
돌려준다(부르는 쪽이 훅 일지에 싣는다).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, List, Mapping, Optional, Tuple

from lncontextservice.hooks import (
    patch_apply_outcome,
    patch_file_headers,
    shell_read_candidates,
)
from lncontextservice.hooks.observed_path import (
    OP_READ,
    OP_READ_CANDIDATE,
    OP_TRIED_TO_PATCH,
    OP_WRITE,
    ObservedPath,
)
from lncontextservice.hooks.powershell_tools import absolute_path, parse_content_command
from lncontextservice.hooks.tool_compat import (
    canonical_tool_name, is_shell_tool, shell_command, shell_kind,
)

# 도구 이름 → (행위, 경로가 실린 칸들). 칸이 여럿인 것은 호스트가 도구마다 다른
# 이름을 쓰기 때문이다(노트북은 ``notebook_path``) — 먼저 답하는 칸이 이긴다.
FILE_TOOLS: Mapping[str, Tuple[str, Tuple[str, ...]]] = {
    "Read": (OP_READ, ("file_path", "notebook_path")),
    "Edit": (OP_WRITE, ("file_path",)),
    "Write": (OP_WRITE, ("file_path",)),
    "MultiEdit": (OP_WRITE, ("file_path",)),
    "NotebookEdit": (OP_WRITE, ("notebook_path", "file_path")),
}

# ``apply_patch`` 가 패치 전문을 싣는 칸. Codex의 freeform 도구는 인자를 이 한
# 칸으로 봉해서 준다(실측 002_codex.md).
PATCH_FIELD = "command"
CODEX_FILE_TOOLS = (
    patch_file_headers.PATCH_TOOL_NAME,
    shell_read_candidates.SHELL_TOOL_NAME,
)


def observed_from_tool(
    tool_name: str,
    tool_input: Mapping[str, Any],
    tool_response: str,
    cwd: str,
    at: float,
    *,
    shell_outcome: str = "unknown",
) -> Tuple[Tuple[ObservedPath, ...], Optional[str]]:
    """도구 호출 하나 → (관측들, 못 읽은 사유). 파일 도구가 아니면 ``(, None)``.

    답이 열인 것은 패치 하나가 파일 여럿을 고치기 때문이고, 사유가 함께 오는
    것은 «파일 도구가 아니다»(정상 · 조용하다)와 «파일 도구인데 못 읽었다»(관측
    불가 · 크게 적는다)를 부르는 쪽이 가려야 하기 때문이다.

    ``tool_response`` 텍스트는 **``apply_patch`` 갈래가 본다** — 표의 도구들은 응답을
    안 봐도 결과를 알기 때문이다(구조화된 칸 + 도구의 성공). 응답을 못 꺼냈으면
    빈 문자열로 오고, 그것은 «성공이 아니다»로 접힌다.

    경로는 **cwd 기준으로 절대화**한다: 상대경로로 적어 두면 그 줄은 «어느 자리
    기준인가»를 잃어 다음 세션에서 다른 파일을 가리킬 수 있다. cwd가 없으면
    프로세스의 cwd가 기준인데, 훅은 호스트가 프로젝트 자리에서 띄우므로 그
    기본이 payload의 cwd와 같다.
    """
    tool_name = canonical_tool_name(tool_name)
    entry = FILE_TOOLS.get(tool_name)
    if entry is not None:
        return _observed_from_fields(entry, tool_input, cwd, at), None
    if tool_name == patch_file_headers.PATCH_TOOL_NAME:
        return _observed_from_patch(tool_input, tool_response, cwd, at)
    if is_shell_tool(tool_name):
        return _observed_from_shell(tool_name, tool_input, cwd, at, shell_outcome)
    return (), None


def _observed_from_shell(
    tool: str, inputs: Mapping[str, Any], cwd: str, at: float, outcome: str,
) -> Tuple[Tuple[ObservedPath, ...], Optional[str]]:
    """셸 호출 하나 — 방언은 명시된 셸이 정하고 명령 문면으로 추측하지 않는다.

    POSIX 는 기존 읽기 후보 해석기로 간다. PowerShell 은 리터럴 Get/Set/Add-Content
    만 읽고, 쓰기는 성공 종료와 ``-ErrorAction Stop`` 이 함께 있을 때만 «씀»이다 —
    PowerShell 의 비종료 오류는 종료 코드 0 과 함께 올 수 있다. 방언을 모르면 관측하지
    않고 그 사유를 돌려준다.
    """
    try:
        kind = shell_kind(tool, inputs)
        if kind == "posix":
            return shell_read_candidates.observe(
                {"command": _posix_command(inputs)}, cwd, at, outcome
            )
        if outcome == "running":
            return (), "Shell still running; file access remains unconfirmed"
        command = shell_command(inputs)
        if kind != "powershell":
            return (), "Shell dialect unavailable; supply tool_input.shell or --default-shell"
        parsed = parse_content_command(command)
        if parsed.writing and (outcome != "success" or not parsed.error_stop):
            return (), "PowerShell write unconfirmed; success and -ErrorAction Stop are required"
        path = absolute_path(parsed.path, cwd, windows=os.name == "nt")
        return (ObservedPath(
            path, OP_WRITE if parsed.writing else OP_READ_CANDIDATE, at,
            outcome=outcome,
            evidence=("literal PowerShell write with terminating errors and successful exit"
                      if parsed.writing else "literal PowerShell operand; reading unconfirmed"),
        ),), None
    except ValueError as error:
        return (), str(error)


def _posix_command(inputs: Mapping[str, Any]) -> Any:
    """POSIX 명령 — 셸 argv 봉투는 읽기 후보 해석기가 열도록 그대로 넘긴다."""
    value = inputs.get("command")
    if isinstance(value, list) and "cmd" not in inputs:
        return value
    return shell_command(inputs)


def _observed_from_fields(
    entry: Tuple[str, Tuple[str, ...]],
    tool_input: Mapping[str, Any],
    cwd: str,
    at: float,
) -> Tuple[ObservedPath, ...]:
    """구조화된 칸에서 하나 — 먼저 답하는 칸이 이긴다."""
    op, fields = entry
    for field in fields:
        value = tool_input.get(field)
        if isinstance(value, str) and value.strip():
            return (ObservedPath(path=_absolute(value.strip(), cwd), op=op, at=at),)
    return ()


def _observed_from_patch(
    tool_input: Mapping[str, Any], tool_response: str, cwd: str, at: float
) -> Tuple[Tuple[ObservedPath, ...], Optional[str]]:
    """패치가 만지는 파일 전부 — **행위는 응답 하나가 정한다**.

    행위를 헤더별로 가르지 않는 것은 표의 규율 그대로다 — 소비처가 묻는 것은
    «이 파일을 어디까지 했나»이지 «무슨 헤더였나»가 아니다. 헤더 셋(고침·만듦·
    지움)이 한 값을 지고, 그 값을 고르는 것은 응답이다: 성공이 확인되면 전부
    «씀», 아니면 전부 «시도». 갈림이 파일별이 아니라 패치별인 근거는
    :mod:`~lncontextservice.hooks.patch_apply_outcome` 의 전부-아니면-전무 가정이다.
    """
    patch = _patch_text(tool_input)
    if not patch:
        return (), (
            f"the {patch_file_headers.PATCH_TOOL_NAME} call carried no "
            f"{PATCH_FIELD!r} text — the patch could not be read"
        )
    paths = patch_file_headers.paths_in_patch(patch)
    if not paths:
        return (), (
            f"the {patch_file_headers.PATCH_TOOL_NAME} patch named no file — "
            "none of "
            f"{[header.strip() for header in patch_file_headers.FILE_HEADERS]}"
            " was found in it"
        )
    op = (
        OP_WRITE
        if patch_apply_outcome.confirms_success(tool_response)
        else OP_TRIED_TO_PATCH
    )
    return (
        tuple(ObservedPath(path=_absolute(path, cwd), op=op, at=at) for path in paths),
        None,
    )


def _patch_text(tool_input: Mapping[str, Any]) -> str:
    """패치 전문 한 덩이 — 문자열이면 그대로, 열이면 이어 붙인다.

    열인 꼴(``["apply_patch", "*** Begin Patch…"]``)은 같은 도구를 셸 인자로
    부르는 자리에서 온다. 어느 쪽이든 **구조화된 칸 하나를 읽는 것**이라 셸
    문법을 흉내내지 않는다 — 이어 붙인 뒤에도 헤더는 줄 단위로 그대로 선다.
    """
    value = tool_input.get(PATCH_FIELD)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: List[str] = [part for part in value if isinstance(part, str)]
        return "\n".join(parts)
    return ""


def _absolute(path: str, cwd: str) -> str:
    """cwd 기준 절대경로 — 심볼릭 링크는 **풀지 않는다**.

    ``resolve`` 를 쓰면 호스트가 보여 준 경로와 우리가 적은 경로가 갈려, 주입을
    읽은 행위자가 «내가 만진 그 파일»을 못 알아본다. 필요한 것은 «어느 자리 기준
    인가»를 고정하는 것뿐이라 ``..`` 만 접는다.
    """
    given = Path(path)
    if given.is_absolute():
        return _normalized(given)
    base = Path(cwd) if cwd else Path.cwd()
    return _normalized(base / given)


def _normalized(path: Path) -> str:
    """``..``·``.`` 만 접은 문자열 — 파일시스템을 안 두드린다(훅은 빨라야 한다)."""
    return os.path.normpath(str(path))
