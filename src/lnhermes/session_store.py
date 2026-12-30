"""SessionStore — 세션 하나가 **붙은 저장소**(또는 «왜 없나» 한 문장).

hermes 의 MCP 연결은 게이트웨이 전역이다: 서버명당 프로세스 하나가 뜨고, 그
스폰에는 세션의 cwd 가 없다. 그래서 «지금 이 세션이 어느 프로젝트에 있나»를
MCP 가 물을 창구가 없고, 0.3 표면이 hermes 에 서려면 **프로세스 안에서 세션마다**
그 답을 내야 한다. 이 모듈이 그 답의 값객체다.

★**발견은 다시 짓지 않는다** — :mod:`~lncontext.store.store_discovery` 의
:func:`~lncontext.store.store_discovery.discover_store` 를 그대로 부른다. CC 훅
(:class:`~lncontextservice.hooks.hook_site.HookSite`)·MCP 서버 엔트리와 **같은 한 벌**이라
워크트리 해소(``.git`` 표식 → ``commondir`` → 본 체크아웃)까지 동형이다. 여기서
같은 걷기를 다시 적으면 셋 중 하나가 조용히 낡고, 그 낡음은 «훅이 적은 것을 서버가
못 본다»로만 드러난다.

★**갈리는 것은 «어느 자리에서 발견하나»뿐이다**: MCP 서버는 제 프로세스의 cwd로,
이 무대는 **세션의 실행위치**로 같은 함수를 부른다. 저장소를 env로 못박는 갈래는
없다 — 이 무대에서 그것은 정의상 «모든 세션이 한 저장소로 접힌다»이고(게이트웨이
프로세스는 하나다), 그러면 세션별 라우팅이 통째로 사라진다.

★**실행위치를 못 물으면 ``os.getcwd`` 로 강등하지 않는다**(:mod:`~lnhermes.
host_facts` 와 같은 규율): 게이트웨이 프로세스의 cwd 는 그 세션의 프로젝트가
아니다. 강등하면 **남의 저장소에 쓰는** 문이 열린다 — 여기서 부재로 접는 것이
그 문을 안 여는 유일한 길이다.

★**부재는 실패가 아니라 상태다**: ln_context 를 안 쓰는 프로젝트에서 hermes 가
도는 것은 정상이고, 그때 도구는 예외가 아니라 «저장소가 없다»는 **문장**으로
답한다(빈 표면 서버의 그 거절 · :mod:`~lnhermes.surface_registry`).

★**그리고 그 문장은 «세우는 한 줄»을 데리고 간다**(:mod:`~lnhermes.
project_founding`). 발견까지 갔는데 없는 갈래는 «이 프로젝트를 아직 안 세웠다»는
뜻이고, 그 답을 받는 것은 사람이 아니라 세션의 에이전트다 — 없다는 사실만 주면
누구도 초기화를 못 한다. CC 무대는 이미 그렇게 되어 있다(부재 상태의 MCP
서버가 내는 거절이 프로젝트 명령 한 줄을 싣는다), 그 고리를 hermes 에서 끊지 않는다.
문면은 조립 함수 하나에서 오므로 두 무대가 같은 한 줄을 말한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from lncontext.store.store_discovery import StoreResolution, discover_store
from lnhermes.project_founding import founding_command, founding_invitation

logger = logging.getLogger(__name__)

# 세션이 아직 안 열린 사본의 사유 — 훅이 등록보다 먼저 올 수 있으므로(순서는
# 호스트가 정한다) 이 상태는 정상이다.
#
# ★**이 두 사유는 프로세스 경계의 산문이라 문면 카탈로그가 아니라 여기에 산다**
# (카탈로그가 지는 것은 도구 설명·세션 주입 산문·접기 표식뿐이다).
UNOPENED = (
    "This instance has not received a session start yet, so it does "
    "not know which store to attach to. That is decided when the "
    "host fires on_session_start."
)

# 실행위치를 못 물은 자리의 사유. 강등하지 않는 이유를 문면이 나른다 — 이 답을
# 받는 쪽이 «왜 그냥 현재 디렉토리를 안 쓰나»를 묻지 않아도 되게.
NO_CWD = (
    "The working directory of this session could not be asked for, "
    "so no store was settled. The host is the only place that knows "
    "where this session stands, and falling back to the process "
    "os.getcwd() would read whatever "
    "directory the gateway stands in as this session's project and "
    "open another project's store. What is unknown stays unknown."
)


@dataclass(frozen=True)
class SessionStore:
    """세션 하나가 붙은 자리 — 열 경로 둘, 아니면 사유 한 문장.

    :class:`~lncontext.store.store_discovery.StoreResolution` 을 그대로 안
    쓰고 한 겹 두는 이유: 이 자리의 부재에는 **발견이 못 본 갈래**가 둘 더
    있다(세션 미개시 · 실행위치 미해석). 그 셋을 한 사유 칸으로 접어 두면 부르는
    쪽이 «저장소가 없다»를 언제나 한 모양으로 읽는다.
    """

    database_path: Optional[str] = None
    cache_path: Optional[str] = None
    absence: str = UNOPENED
    # 그 부재의 사유(``ABSENT_*``) — 빈 표면의
    # 거절이 세우는 명령·수리 명령·사람의 확인 가운데 무엇을 싣는지의 근거.
    # 문자열만 나르면 이 사실이 지워진다.
    absence_reason: str = ""
    # 부재의 거절이 싣는 세우는 한 줄 — 세션 자리로 들어가는 ``cd`` 를 앞세운
    # 것. 빈 값이면 거절은 서버의 위치 없는 명령을 싣는다.
    remedy_command: str = ""

    # -------------------------------------------------------------- 생성

    @classmethod
    def unopened(cls) -> "SessionStore":
        """아직 세션을 안 받은 사본의 자리."""
        return cls(absence=UNOPENED)

    @classmethod
    def missing(
        cls, why: str, absence_reason: str = "", remedy_command: str = ""
    ) -> "SessionStore":
        """붙을 저장소가 없다 — **사유를 반드시 쥔다**(빈 부재는 없다)."""
        return cls(
            absence=why or UNOPENED,
            absence_reason=absence_reason,
            remedy_command=remedy_command,
        )

    @classmethod
    def opened(cls, resolution: StoreResolution) -> "SessionStore":
        """해소 하나 → 열 자리. 부재인 해소는 여기 오지 않는다."""
        database, cache = resolution.opened()
        return cls(
            database_path=database,
            cache_path=cache,
            absence="",
        )

    # -------------------------------------------------------------- 조회

    def found(self) -> bool:
        """붙을 저장소가 있는가— 없으면 «저장소 없음»이다."""
        return self.database_path is not None and self.cache_path is not None

    def paths(self) -> Tuple[str, str]:
        """저장소·캐시 한 쌍 — 부재에 물으면 조용히 빈 값을 주지 않고 올린다."""
        if self.database_path is None or self.cache_path is None:
            raise ValueError(
                "there is no path to open where no store is attached — ask "
                f"found() first (reason: {self.absence})"
            )
        return self.database_path, self.cache_path

    def key(self) -> str:
        """조립·문을 캐시하는 키 — 저장소 경로."""
        return self.paths()[0]

    def statement(self) -> str:
        """«어디에 붙었나» 한 문장 — 로그와 거절이 같은 말을 쓴다."""
        if self.found():
            return f"session store — {self.database_path}"
        return self.absence


def resolve_session_store(cwd: str) -> SessionStore:
    """실행위치 하나 → 그 세션이 붙을 저장소. **순수 함수**(전역을 안 읽는다).

    갈림 둘이 전부다: 실행위치가 없다 · 발견이 아무것도 못 찾았다. 둘 다 예외가
    아니라 **사유를 쥔 부재**로 접는다 — 여기서 예외를 올리면 세션 시작 하나가
    플러그인 전체를 넘어뜨린다.

    ★**«세우는 한 줄»은 둘째 갈래에만 붙는다.** 실행위치가 없는 자리는 세울
    «그 프로젝트»가 없다(그 세션은 프로젝트가 아니다). 발견이 끝까지 걷고도 못
    찾은 자리만이 «아직 안 세웠다»이고, 거기서만 초기화 명령이 옳은 다음 문이다.
    """
    if not cwd:
        return SessionStore.missing(NO_CWD)
    resolution = discover_store(Path(cwd))
    if not resolution.found():
        absence = _with_founding(resolution, cwd)
        logger.info("lnhermes: %s", absence)
        remedy = "" if resolution.repair_first() else founding_command(cwd)
        return SessionStore.missing(absence, resolution.absence_reason, remedy)
    logger.info("lnhermes: %s", resolution.statement())
    return SessionStore.opened(resolution)


def _with_founding(resolution: StoreResolution, location: str = "") -> str:
    """발견 부재 문장 + «세우는 한 줄» — 조립을 못 하면 문장만.

    한 문자열로 접는 이유: 이 값은 :class:`SessionStore` 의 사유 칸 하나로
    들어가고, 그 칸이 그대로 빈 표면 서버의 거절 사유가 된다
    (:mod:`~lnhermes.surface_registry`). 즉 hermes 의 에이전트가 도구를 두드리면
    «없다»와 «세우는 한 줄»을 한 번에 받는다.

    ★**표식 불량의 부재에는 세우는 한 줄을 붙이지 않는다**: 그
    문장은 이미 git 을 먼저 고치라고 말하고, 세우는 한 줄을 이어 붙이면 그 지시가
    지워진다 — 에이전트는 마지막 명령을 따른다.
    """
    statement = resolution.statement()
    if resolution.repair_first():
        return statement
    invitation = founding_invitation(location)
    if not invitation:
        return statement
    return f"{statement} — {invitation}"


__all__ = ["NO_CWD", "UNOPENED", "SessionStore", "resolve_session_store"]
