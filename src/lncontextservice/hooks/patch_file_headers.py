"""patch_file_headers — ``apply_patch`` 패치 문자열의 **파일 헤더에서 경로를 읽는다**.

Codex 무대는 파일 편집을 구조화된 칸으로 주지 않는다. ``tool_name`` 은 언제나
``apply_patch`` 이고 ``tool_input`` 은 ``command`` 하나이며, 그 값이 패치 전문
문자열이다. 그래서 «어느 파일을 고쳤나»는 그 문자열에서만 나온다.

★**이것은 명령줄 파싱이 아니다.** :mod:`~lncontextservice.hooks.file_tool_table` 이 금한
것은 셸 문법을 흉내내는 일이다 — 따옴표·리다이렉션·확장은 그때 그 모델이 고른
꼴이라 흉내가 언제나 조금씩 틀린다. 패치 형식은 그와 다르다: **그 도구의 입력
계약**이라, 모델이 무엇으로 바뀌든 이 형식으로 주지 않으면 도구가 아예 받지
않는다. 그래서 여기서 읽는 것은 남의 습관이 아니라 남의 계약이다.

★**표와 다른 모듈에 산다.** 표가 하는 일은 «구조화된 칸 중 어느 것이 경로인가»를
아는 것이고, 여기가 하는 일은 «문자열에서 형식을 읽는 것»이다. 성질이 다르므로
자리를 나누고, 의존은 **표 → 이 모듈** 한 방향뿐이다(이 모듈은 표도
:class:`~lncontextservice.hooks.observed_path.ObservedPath` 도 모른다 — 문자열을 받아
문자열을 돌려준다). 이 모듈을 통째로 빼면 표에서 지울 것은 import 하나와 분기
하나이고, 구조화 칸의 표(``FILE_TOOLS``)와 그 시험은 그대로 선다.

★**행위는 셋 다 «씀»이다** — 그 판단은 여기가 아니라 표가 찍는다. 소비처가 묻는
것은 «이 파일을 고쳤나»이지 «무슨 헤더였나»가 아니다.

헤더의 문면은 Codex 실행 파일이 스스로 싣고 있는 형식 정의에서 확인했다
(``codex`` 바이너리의 apply_patch 문법 · 같은 파일의 거절문 "Valid hunk headers:
'*** Add File: {path}', '*** Delete File: {path}', '*** Update File: {path}'")::

    add_hunk:    "*** Add File: "    filename LF add_line+
    delete_hunk: "*** Delete File: " filename LF
    update_hunk: "*** Update File: " filename LF change_move? change?
    change_move: "*** Move to: "     filename LF

``*** Move to:`` 는 ``Update File`` 아래에 따라붙는 개명 대상이라 헤더 셋과 층이
다르지만, 그 줄이 있으면 **두 자리가 다 바뀐다**(원래 이름은 사라지고 새 이름이
선다). 둘 다 적는 것이 정직하다.

★**모르는 꼴은 조용히 넘기지 않는다**: 헤더를 하나도 못 찾은 패치는 빈 답으로
돌아가고, 그 사실을 훅 일지에 싣는 것은 부르는 쪽의 몫이다(:mod:`~lncontext.
hooks.file_tool_table`). 형식이 바뀌는 날 «왜 목록이 비지»가 아니라 그 줄이
답해야 한다.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

# Codex 훅 payload의 ``tool_name`` — matcher를 ``apply_patch``·``Edit``·``Write``
# 중 무엇으로 걸든 훅 입력의 이름은 언제나 이 하나로 온다.
PATCH_TOOL_NAME = "apply_patch"

# 파일 하나를 여는 헤더 셋과, ``Update File`` 아래의 개명 대상 하나.
ADD_FILE = "*** Add File: "
DELETE_FILE = "*** Delete File: "
UPDATE_FILE = "*** Update File: "
MOVE_TO = "*** Move to: "

FILE_HEADERS: Tuple[str, ...] = (ADD_FILE, DELETE_FILE, UPDATE_FILE, MOVE_TO)


def paths_in_patch(patch: str) -> Tuple[str, ...]:
    """패치 전문 → 그 패치가 만지는 파일 경로들(적힌 차례 · 중복은 접는다).

    패치 하나에 파일 여럿이 들 수 있으므로 답도 여럿이다. 헤더가 하나도 없으면
    빈 답인데, 그것은 «만진 파일이 없다»가 아니라 **«이 문자열에서는 못 읽는다»**
    이므로 부르는 쪽이 크게 적는다.

    본문 줄과 헤더가 섞일 걱정은 없다 — 형식상 본문의 모든 줄은 ``+``·``-``·
    공백 중 하나로 시작하므로, ``***`` 로 시작하는 줄은 헤더뿐이다.
    """
    found: List[str] = []
    seen: Dict[str, None] = {}
    for line in patch.splitlines():
        for header in FILE_HEADERS:
            if not line.startswith(header):
                continue
            path = line[len(header) :].strip()
            if path and path not in seen:
                seen[path] = None
                found.append(path)
            break
    return tuple(found)
