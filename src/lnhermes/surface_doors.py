"""표면 도구의 문 — 0.3 표면 전량을 hermes 의 **플러그인 tool** 로 낸다.

★**왜 MCP 가 아니라 플러그인인가**(실측이 가정을 반증한 자리). 0.3 의 소환은
MCP 표면이 낸다고 적혀 있었고, 그래서 플러그인이 같은 문을 또 내면 «같은 물음에
두 문»이 선다고 봤다. 그 논변은 **MCP 표면이 hermes 에도 실제로 선다**는 가정
위에 있었는데, hermes 의 MCP 연결은 **게이트웨이 전역**이다: 서버명당 프로세스
하나가 뜨고 그 스폰에는 세션의 cwd 가 없다. 그러면 서버는 «어느 프로젝트의
저장소를 열까»를 물을 창구가 없어, 프로젝트마다 배선을 손으로 못박지 않는 한
아무 데도 안 붙는다. 즉 **hermes 에서 0.3 표면의 문은 플러그인뿐이고**, 두 문은
애초에 서지 않는다.

이식한 프레임 셋은 전부 v0.2 의 것이다:

1. **세션 → 프로젝트 유도** — v0.2 ``_resolve_session_partition``. 세션 시작에서
   호스트에게 실행위치를 한 번 묻고(:func:`~lnhermes.host_facts.resolve_host_cwd`
   · 못 얻으면 부재 · getcwd 강등 없음) 그 답을 **살아 있는 사본에 박는다**.
   0.3 이 갈리는 곳은 유도의 산물뿐이다 — 파티션 키(git root)가 아니라
   **저장소 발견의 결과**(:mod:`~lnhermes.session_store`)가 선다.
2. **프로젝트별 서비스 캐시** — v0.2 ``_ServiceRegistry``. 저장소 경로 키·lazy
   1회·잠금·시험 seam(:mod:`~lnhermes.surface_registry`).
3. **플러그인 도구의 문** — v0.2 ``ln_recall`` 등록. ``ctx.register_tool`` 의
   계약(이름·toolset·스키마·핸들러·설명)과 «등록 실패해도 나머지는 산다»는
   그물이 그대로다.

★**문면은 두 벌 짓지 않는다**: 이름·스키마·설명은 MCP 서버가 조립하는 그
:func:`~lncontextservice.surface.tool_catalog.build_catalog` 에서 나오고, 호출도
:class:`~lncontextservice.surface.mcp_server.McpServer` 를 **그대로 통과시킨다**. 그래서
사고 경계·없는 이름의 거절·인자 꼴 거절·응답 직렬화가 MCP 무대와 한 자리에서
온다. 이 층이 하는 일은 봉투를 한 겹 더 벗기는 것뿐이다(wire 의 ``content[0].
text`` = 표면 응답 JSON 한 줄 = 이 tool 의 반환값).

★**한계 하나 — 광고되는 설명은 «기본 도메인»의 문면이다.** 설명 셋(초안의 전이
표·유사도 검색의 스코프 어휘·층 이동의 «자리» 예시)은 그 저장소의 층 어휘에서
렌더되는데, tool 등록은 **프로세스에 한 번**, 세션이 하나도 없을 때 일어난다 —
그 시점에 «어느 저장소»가 없다. 그래서 등록되는 문면은 0.3 기본 사슬의 것이고,
도메인을 갈아 끼운 저장소에서 도는 세션은 설명과 다른 어휘 위에 선다. 다만
**거절문은 제 어휘를 나른다**: 실제 호출은 그 저장소의 조립이 처리하므로 R20
류 거절이 그 표의 낱말 전량을 싣는다(:class:`~lncontextservice.surface.
process_narration.ProcessNarration`). 즉 설명은 기본으로 안내하고, 어긋남은
첫 거절에서 정확한 어휘로 정정된다. 세션마다 설명을 갈아 끼우려면 호스트가
tool 목록의 세션별 재등록을 열어야 하는데, 그 문은 지금 없다. **조립 없이 문면만
세우는 그 카탈로그의 자리는 표면 층이다**(:func:`~lncontextservice.surface.tool_catalog.
default_catalog`) — 저장소를 못 찾고 선 MCP 서버가 문 전량을 광고할 때 같은 것을
읽으므로, 두 무대의 «저장소 만나기 전 문면»이 한 자리에서 나온다.

★**핸들러 안의 사고는 턴을 안 죽인다 — 그러나 조용하지도 않다**(v0.2 ln_recall
의 그물). 삼킨 것은 프로세스 로그에 머리 한 줄과
:meth:`~lncontextservice.surface.surface_fault.SurfaceFault.logged_text` 의 사고 글(고리마다 종류, 메시지,
프레임)로 error 로 남는다 — 저장소가 봉인 저장소이든 아니든 같다.
부르는 쪽에는 **표면과 같은 꼴의 사고 응답**(``ok=false`` + ``fault``)이 문장으로 간다.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Mapping, Optional

from lncontext.body.refusal import Refusal
from lncontext.interface_text import REASON_ROLE_NEEDS_SESSION, TOOL_DECLARE_ROLES
from lncontextservice.surface.response_wire import surface_rejection_dict
from lncontextservice.surface.surface_fault import SurfaceFault
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import faulted, refused
from lncontextservice.surface.tool_catalog import ToolSpec, default_catalog
from lnhermes.host_facts import resolve_host_cwd
from lnhermes.session_store import SessionStore, resolve_session_store
from lnhermes.surface_registry import REGISTRY, SurfaceRegistry
from lnhermes.window_context_engine import WindowContextEngine

logger = logging.getLogger(__name__)

# 호스트 tool 목록에서 이 문들이 묶이는 이름 — v0.2 와 **같다**(그 설정에
# «ln_context 도구를 켜라»고 적어 둔 자리가 조용히 안 걸리지 않게).
TOOLSET = "ln_context"

# wire 를 통과시킬 때 쓰는 요청 id. 왕복이 한 프로세스 안에서 즉시 닫히므로
# 상관짓기가 필요 없다 — 알림(id 없음)이 되지 않게 값이 있기만 하면 된다.
_CALL_ID = 1


def _hermes_schema(spec: ToolSpec) -> dict[str, Any]:
    """표면 선언 하나 → hermes가 모델에 내는 OpenAI 함수 정의.

    ``PluginContext.register_tool`` 의 ``schema`` 는 이름과 설명을 따로 받는
    시그니처와 달리, 현행 hermes의 registry 경계에서는 이미 완성된
    ``{name, description, parameters}`` 꼴이어야 한다. 인자 JSON Schema만 넘기면
    지연 공개의 ``tool_search``·``tool_describe`` 가 설명과 인자를 모두 빈 값으로
    읽는다. 문면의 정본은 여전히 :class:`ToolSpec` 한 벌이고, 이 함수는 MCP의
    ``inputSchema`` 자리를 hermes의 ``parameters`` 자리로 옮기기만 한다.
    """
    return {
        "name": spec.name,
        "description": spec.description,
        "parameters": spec.shape.json_schema(),
    }


class SessionNotRouted(LookupError):
    """식별된 세션의 살아 있는 사본이 세션 표에 없다 — 그 세션의 도구는 미제공."""

    def __init__(self, session_id: str) -> None:
        super().__init__(
            f"session {session_id!r} has no live instance in the ln_context "
            "session table, so its store is unknown and this tool is not "
            "provided for this call. No other session's store and not the "
            "host's current directory is used. The instance re-enters the "
            "table on its next host call (for example the end of this turn); "
            "retry then."
        )
        self.session_id = session_id


def session_store_of(session_id: Optional[str]) -> SessionStore:
    """이 세션이 붙은 저장소 — **정확 일치만** 인정한다.

    ★**다른 사본으로도, 호스트의 «지금 자리»로도 강등하지 않는다.**
    다른 세션의 사본을 고르면 이 세션의 쓰기가 **다른 프로젝트의 저장소**에
    눕는다. 호스트의 실행위치도 게이트웨이 전역이라 도구 호출 시점에는 다른
    세션의 자리일 수 있다(:meth:`~lnhermes.window_context_engine.
    WindowContextEngine.store_for_call` 이 그래서 세션 시작의 자리를 쓴다). 그
    병은 나중에 «내가 적은 게 왜 저기 있지» 하나로만 드러난다.

    그래서 식별된 세션의 사본을 못 찾으면(호스트가 이 세션에 ``on_session_start``
    를 안 쐈거나, 표의 상한 밖으로 밀린 뒤 그 사본이 아직 재등록하지 않았다)
    :class:`SessionNotRouted` 를 올린다 — :class:`SurfaceDoors` 가 그것을 «이
    세션의 도구는 이번 호출에 제공되지 않는다»는 응답으로 바꾼다. 조회 동안 그
    사본은 세션 표에서 보호된다. 식별이 없는 호출만 세션 표를 안 거친다.

    ★**부재는 캐시하지 않는다**: 살아 있는 사본이 «저장소 없음»을 쥐고 있으면
    그 값을 그대로 읽지 않고 :meth:`~lnhermes.window_context_engine.
    WindowContextEngine.store_for_call` 로 **지금 다시 해석**한다. 부재 고지를
    받은 에이전트가 사용자와 합의해 세션 도중 저장소를 세우는 것이 그 고지의
    목적인데(:mod:`~lnhermes.project_founding`), 세션 시작에 박힌 부재를 읽으면
    방금 세운 저장소를 두고 다음 세션까지 «없다»로 답한다. 있음은 그대로
    캐시된다 — 재해석은 부재인 동안에만 붙는다.
    """
    if not session_id:
        # 세션을 모르는 호출 — 세션 표를 안 거치고 호스트의 지금 자리로 답한다.
        # 문은 세션 간 생략을 보류한 채 서고 캐시되지 않는다.
        return resolve_session_store(resolve_host_cwd())
    with WindowContextEngine.registry().hold_exact(session_id) as live:
        if live is not None:
            return live.store_for_call()
    logger.error(
        "lnhermes: session %r has no live instance in the session table — "
        "its surface tools are not provided for this call (neither another "
        "session's store nor the host's current directory is used)",
        session_id,
    )
    raise SessionNotRouted(session_id)


class SurfaceDoors:
    """세션 하나의 도구 호출을 그 저장소의 표면으로 나르는 자리."""

    def __init__(
        self,
        registry: Optional[SurfaceRegistry] = None,
        sessions: Callable[[Optional[str]], SessionStore] = session_store_of,
    ) -> None:
        self._registry = registry if registry is not None else REGISTRY
        self._sessions = sessions

    # ------------------------------------------------------------------ 호출

    def answer(
        self, name: str, arguments: Any, session_id: Optional[str]
    ) -> str:
        """도구 하나 → 표면 응답 JSON 한 줄. **무슨 일이 있어도 안 던진다.**"""
        if name == TOOL_DECLARE_ROLES and not session_id:
            return _role_needs_a_session()
        try:
            store = self._sessions(session_id)
            doors = self._registry.doors_for(store, session_id)
            return _text_of(
                name,
                doors.handle(
                    {
                        "jsonrpc": "2.0",
                        "id": _CALL_ID,
                        "method": "tools/call",
                        "params": {
                            "name": name,
                            "arguments": (
                                arguments if arguments is not None else {}
                            ),
                        },
                    }
                ),
            )
        except SessionNotRouted as unrouted:
            # 사유는 :func:`session_store_of` 가 이미 error 로 적었다 — 여기서는
            # 응답으로만 바꾼다(예상된 미제공이라 traceback 은 소음이다).
            return _fault_text(name, unrouted)
        except Exception as accident:  # noqa: BLE001 — 도크의 그 그물이다.
            # 로그 줄은 서버 로그와 같은 꼴이다 — 머리 한 줄과 사고 사슬의 글.
            logger.error("%s", _logged_fault_text(name, session_id, accident, time.time()))
            return _fault_text(name, accident)

    # ------------------------------------------------------------------ 등록

    def register_all(self, ctx: Any) -> int:
        """표면 전수를 호스트에 등록한다 — 선 문의 수를 돌려준다.

        ★**하나가 못 서도 나머지는 선다**(v0.2 의 그 그물): 등록은 호스트의
        문이라 그쪽 사정으로 거절될 수 있고, 그때 잃을 것은 그 문 하나이지
        플러그인 전체가 아니다. 삼키되 조용하지 않다.

        ★**등록은 기본 카탈로그 전량이다**: 이 등록은 프로세스에 한 번, 저장소를 만나기 전이다.
        """
        standing = 0
        for spec in default_catalog():
            try:
                ctx.register_tool(
                    name=spec.name,
                    toolset=TOOLSET,
                    schema=_hermes_schema(spec),
                    handler=self._handler_for(spec.name),
                    description=spec.description,
                )
            except Exception:  # noqa: BLE001 — 위 도크의 그 자리.
                logger.exception(
                    "lnhermes: surface tool %s could not be registered — continuing "
                "without it",
                    spec.name,
                )
                continue
            standing += 1
        logger.info(
            "lnhermes: registered %d surface tools (toolset=%s) — a "
            "session's store is decided at call time",
            standing,
            TOOLSET,
        )
        return standing

    def _handler_for(self, name: str) -> Callable[..., str]:
        """이 이름의 핸들러 하나 — **호스트가 부르는 시그니처가 계약이다**.

        v0.2 관측: 호스트는 ``(args, session_id=..., **kwargs)`` 로 부른다.
        ``args`` 에 기본값을 두고 남는 인자를 전부 받는 것은 관용이 아니라
        계약이다 — 시그니처가 안 맞으면 ``TypeError`` 가 나고 그 문은 조용히
        못 쓰는 문이 된다(엔진 어댑터가 ``force``·``focus_topic`` 을 받는 것과
        같은 규율).
        """

        def handle(
            args: Any = None,
            session_id: Optional[str] = None,
            **kwargs: Any,
        ) -> str:
            del kwargs
            return self.answer(name, args, session_id)

        handle.__name__ = f"ln_context_{name}"
        return handle


# ---------------------------------------------------------------- 봉투 잔손


def _text_of(name: str, answer: Optional[Mapping[str, Any]]) -> str:
    """wire 응답 → tool 반환값(표면 응답 JSON 한 줄).

    MCP 의 ``content[0].text`` 가 곧 표면 응답의 직렬화다(:func:`~lncontextservice.
    surface.mcp_server._tool_answer`) — 여기서 다시 직렬화하면 같은 답이 두
    문법으로 나간다. 꼴이 예상과 다르면 그것은 **우리 배선의 병**이라 크게
    적고 받은 것을 그대로 싣는다(가라앉히지 않는다).
    """
    result = answer.get("result") if isinstance(answer, Mapping) else None
    if isinstance(result, Mapping):
        content = result.get("content")
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, Mapping):
                text = first.get("text")
                if isinstance(text, str):
                    return text
    logger.error(
        "lnhermes: the wire response shape of surface tool %s is not what "
        "was expected — carrying it through as received: %r",
        name,
        answer,
    )
    return json.dumps(answer, ensure_ascii=False, separators=(",", ":"))


def _logged_fault_text(name: str, session_id: Optional[str], error: BaseException, at: float) -> str:
    """바깥 그물의 hermes 로그 글 — 머리 한 줄과 :meth:`SurfaceFault.logged_text` 의 사고 글.

    사고 글은 고리마다 종류, 메시지, 프레임을 싣는다.
    """
    fault = SurfaceFault.of(surface=name, error=error, at=at)
    heading = (
        f"lnhermes: surface tool {name} failed (session {session_id!r}) — this turn receives the error "
        "text and continues"
    )
    return heading + "\n" + fault.logged_text()


def _role_needs_a_session() -> str:
    """세션 id 없는 호출의 역할 선언 — 적을 칸이 호출과 함께 사라지므로 «선언됐다»고 답하지 않는다."""
    logger.error("lnhermes: declare_roles came without a session id — refused why=role_needs_session")
    rejection = SurfaceRejection(TOOL_DECLARE_ROLES, Refusal(
        case="role_needs_session", values={"reason_tag": REASON_ROLE_NEEDS_SESSION},
    ))
    return json.dumps(
        refused(TOOL_DECLARE_ROLES, surface_rejection_dict(rejection), ()), ensure_ascii=False, separators=(",", ":"),
    )


def _fault_text(name: str, accident: BaseException) -> str:
    """사고 하나 → 표면과 **같은 꼴**의 응답 한 줄.

    꼴을 여기서 새로 지으면 부르는 쪽은 «플러그인에서 온 오류»와 «표면에서 온
    사고»를 서로 다른 모양으로 읽게 된다. 사고 파일의 자리는 없다 — 이 사고는
    저장소를 정하기 전(또는 조립을 세우다) 난 것이라 «옆»이 없다.
    """
    fault = SurfaceFault.of(surface=name, error=accident, at=time.time())
    return json.dumps(
        faulted(name, fault.as_dict(), ()),
        ensure_ascii=False,
        separators=(",", ":"),
    )


def register_surface_doors(ctx: Any) -> int:
    """셋째 배선의 진입점 — 표면 전수를 tool 로 등록한다."""
    return SurfaceDoors().register_all(ctx)


__all__ = [
    "TOOLSET",
    "SessionNotRouted",
    "SurfaceDoors",
    "default_catalog",
    "register_surface_doors",
    "session_store_of",
]
