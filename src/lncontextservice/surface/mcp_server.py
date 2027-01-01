"""mcp_server — 표면 전수를 stdio MCP wire로 옮기는 얇은 어휘 층.

계승(v0.2)의 어댑터와 **같은 자리·같은 규약**이다: 코어(표면 두 벌)는 이미
in-process로 살아 있고, 이 모듈은 그 요청-응답 계약을 wire로 옮기는 얇은 층일
뿐이다 — 새 코어를 짓지 않는다. 로직은 표면이 쥐고 여기서는 봉투만 바꾼다
(Tell-Don't-Ask).

계승과 다른 것 하나: **외부 라이브러리를 안 쓴다**. MCP stdio 프레이밍은 줄 단위
JSON-RPC 2.0이라 프레이밍 자체가 짧고, 의존을 하나 지면 그 버전이 이 저장소의
재현성에 붙는다. 그래서 ``initialize`` · ``tools/list`` · ``tools/call`` · ``ping``
넷을 직접 답한다.

★**stdout은 프로토콜의 것이다**: 로그가 한 줄이라도 stdout에 나가면 클라이언트의
JSON 파서가 깨진다. 로거는 stderr로만 나가고(:func:`main` 이 그렇게 세운다), 이
모듈의 어느 자리도 ``print`` 하지 않는다. 예외는 ``--help`` 하나인데 그 모드는
서버를 아예 열지 않는다(프로토콜이 없는 자리라 stdout이 사람의 것이다).

★**한 번에 한 표면 호출**: 조립이 읽기 연결·색인 커서 한 벌을 공유하므로 실제
표면 호출은 이 서버의 잠금 하나가 직렬화한다. stdio는 본래 순차지만 hermes
게이트웨이는 같은 서버를 여러 워커 스레드에서 부른다 — 연결은 워커 사이를
건너도록 열고(:func:`~lncontext.store.sqlite_database.open_database`), 이 잠금이
같은 연결을 동시에 만지는 창을 닫는다. ``ping``·목록·악수는 공유 조립을 안
만지므로 잠금 밖에서 그대로 답한다.

★**tool의 실패는 프로토콜 오류가 아니다**: 거절은 도메인의 답이라 ``isError`` 를
켠 결과로 나간다(문면·재료가 그대로 실린다). JSON-RPC ``error`` 는 프레이밍·메서드
수준의 병에만 쓴다 — 섞으면 «무엇이 안 됐나»의 층이 흐려진다.

★**부재는 서버의 정체가 아니라 상태다**: 저장소를 못 찾고 뜬
서버도 **문 전량을 광고한다**. 설명은 기본 사슬 어휘로 조립되고(저장소 이전에 참일
수 있는 표가 그것뿐이다), 악수의 능력 선언은 목록 변경 알림을 **참**으로 둔다.
부재 상태의 호출은 꼴 검증을 지난 뒤 **그 자리에서 저장소를 다시 해소하고**,
없으면 초기화 명령을 실은 거절로, 찾았으면 조립을 세워 정상으로 답한다
(:class:`~lncontextservice.surface.store_opening.PendingStore`). 이유는 실측이다: 문이 0인 서버는 «초기화하라»고 안내해
놓고 그 안내를 따른 세션에서 부를 문이 없어, 호스트를 재시작해야만 열렸다
(Codex 실 세션). 부재를 기동 1회로 굳히면 **자기가 시킨 일을 자기가
못 보는 자리**가 된다 — hermes 무대가 같은 병을 먼저 만나 «부재는 캐시하지 않는다»
로 고쳤고, 이 서버가 그 원칙을 뒤늦게 받는다.

★**사고도 여기서 멈춘다**: 표면이 예상하지 못한 예외를 던지면 이
층이 그것을 잡아 ``fault`` 칸에 실어 답하고(:mod:`~lncontextservice.surface.surface_fault`)
사고 파일에 전량을 적은 뒤 **계속 산다**. 프로세스가 내려가면 그 호출 하나의 병이
세션의 표면 전량을 함께 죽이고, 죽는 순간의 stderr는 파이프와 함께 유실되어 —
2026-08-13 실측 — 클라이언트에는 «Connection closed» 한 줄만 남는다. 즉 프로세스를
죽이는 것은 가장 시끄러운 실패가 아니라 **가장 조용한 실패**였다. 이 경계는 wire의
몫이다: in-process 호출자는 파이썬이라 예외를 그대로 받는 편이 낫고(traceback이 곧
답이다), 프로세스 경계를 지키는 일은 원래 이 층이 진다(«stdout은 프로토콜의 것»과
같은 결).
"""

from __future__ import annotations

import importlib
import json
import logging
import shlex
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, TextIO, Tuple

from lnportableio.file_lock import reconfigure_stdio_utf8
from lncontext.search.endpoint_connection import Endpoint
from lncontext.body.notice import Notice
from lncontext.body.request_form import RequestReplayed
from lncontext.body.request_outcome import RequestEvidenceError
from lncontextservice.surface.request_transport import (
    REQUEST_META, RequestTransport, replayed_response, requesting,
)
if TYPE_CHECKING:
    from lncontextservice.access.direct_owner_client import CallResolution, OwnerSession
from lncontext.interface_text import (
    KIND_OBJECT,
    NOTICE_CALLER_UNATTRIBUTED,
    NOTICE_STORE_OPENED_DURING_CALL,
    REASON_NO_CODEX_THREAD_META,
    REASON_NO_TOOL_USE_ID,
    REASON_STORE_ABSENT,
)
from lncontextservice.plugin_skill import mcp_instructions
from lncontextservice.surface.fault_log import FaultLog
from lncontextservice.confrontation_policy import global_policy_path as global_confrontation_policy_path
from lncontextservice.designer_asking_policy import global_policy_path
from lncontextservice.surface.server_environment import (
    DEFAULT_LOG_LEVEL,
    DEFAULT_PROTOCOL_VERSION,
    LOG_LEVEL_OPTION,
    SELF_CHECK_OPTION,
    SERVER_NAME,
    SERVER_VERSION,
    manual_transport_from_environment,
    process_environment,
    profile_home_from_environment,
    runtime_home_from_environment_boundary,
    settings_from_environment,
    usage_text,
)
from lncontextservice.search_settings import (
    embed_connection_reader,
    managed_ollama_directory_if_set,
    required_embed_connection,
    reranker_following,
)
from lncontextservice.surface.hook_wiring_check import HookWiringCheck, client_name_of, host_of, with_warning
from lninstallbase.host_places import configuration_home
from lninstallbase.locations import InstallerLocations
from lncontextservice.surface.call_attribution import (
    TOOL_USE_META_KEY,
    CallerAttribution,
    CallerResolution,
    attributed_as,
    namespace_of,
    resolve_caller,
)
from lncontextservice.caller_names import AGY_NAMESPACE, CLAUDE_NAMESPACE
from lncontextservice.hooks.agy_response_spool import AGY_CONVERSATION_META_KEY
from lncontextservice.hooks.agy_workspace_binding import (
    CHOICE_NO_WORKSPACE,
    no_workspace_folder,
    read_agy_workspace,
    resolve_workspace_store,
    unrecorded_workspace,
)
from lncontextservice.surface.agy_call_attribution import resolve_agy_caller
from lncontextservice.surface.agy_hook_notices import AgyHookNotices
from lncontextservice.surface.codex_call_attribution import resolve_codex_caller
from lncontextservice.surface.hermes_call_attribution import resolve_hermes_caller
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontextservice.surface.session_writes import SessionWrites
from lncontext.store.store_discovery import StoreResolution, discover_store, founding_refused
from lncontextservice.surface.store_opening import OpenedStore, PendingStore
from lncontext.body.refusal import Refusal
from lncontextservice.surface.surface_fault import SurfaceFault
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import faulted, refused
from lncontextservice.surface.request_shape import argument_refusal
from lncontextservice.surface.response_wire import surface_rejection_dict
from lncontextservice.surface.context_stamp import with_client_context
from lncontextservice.surface.tool_list_change import (
    TOOL_LIST_CHANGED,
    CatalogSource,
    list_changed_line,
    says_definition_changed,
)
from lncontextservice.surface.tool_catalog import (
    ToolSpec,
    build_catalog,
    build_conversation_catalog,
    default_catalog,
)

logger = logging.getLogger("lncontextservice.surface.mcp_server")

_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602

# 이 서버가 광고하지 않는 능력의 목록 메서드 — 모르는 메서드처럼 method-not-found 로
# 답하되 ERROR 가 아니라 DEBUG 로 남긴다. 다른 모르는 메서드는 ERROR 다.
UNADVERTISED_METHODS = frozenset(
    {"resources/list", "resources/templates/list", "prompts/list"}
)

# 목록이 바뀌었다는 알림의 메서드 이름(MCP) — 부재로 선 서버가 저장소를 만나면
# 이 한 줄을 그 호출의 응답보다 **먼저** 내보낸다.
# ``tools/list`` 요청의 ``params._meta`` 에 JSON true 로 실리는 표시 — 이 목록의 설명은
# 모델에게 보이지 않는다. 표시된 요청에는 같은 목록을 답하되 «목록을 냈다»를 세우지 않는다.
DESCRIPTIONS_NOT_SHOWN_META_KEY = "lncontext/descriptionsNotShown"

# 부를 이름이 아예 안 온 자리의 wire 표기 — 로그와 «어느 문인가»의 자리에만
# 쓰이고 응답의 값이 아니다.
UNNAMED_TOOL = "(no name)"


@dataclass(frozen=True)
class _Doors:
    """이 서버가 지금 여는 문 한 벌 — 목록과 이름 표가 **함께** 바뀐다.

    한 값으로 묶는 이유는 부재→조립의 전이가 둘을 동시에 갈아 끼우기 때문이다:
    속성을 둘로 두면 다른 워커가 «새 목록 + 옛 이름 표»를 보는 창이 열린다. 값
    하나를 통째로 갈아 끼우면 읽는 쪽은 언제나 한 벌의 온전한 문을 본다.
    """

    specs: Tuple[ToolSpec, ...]
    by_name: Mapping[str, ToolSpec]
    # 이 문 한 벌의 설명을 ``tools/list`` 로 내보낸 적이 있는가 — 문 한 벌을 갈아
    # 끼우면 새 값이 서므로 기억도 새로 선다. 내보내기 전의 호출은 그 문의 목록 전 호출 자리로 간다.
    listed: threading.Event = field(default_factory=threading.Event, compare=False)

    @classmethod
    def of(cls, catalog: Sequence[ToolSpec]) -> "_Doors":
        specs = tuple(catalog)
        return cls(specs, {spec.name: spec for spec in specs})


def _descriptions_not_shown(message: Mapping[str, Any]) -> bool:
    """``tools/list`` 요청이 «설명을 모델에게 보이지 않는다»를 실었는가 — JSON true 만 표시다."""
    params = message.get("params")
    metadata = params.get("_meta") if isinstance(params, Mapping) else None
    return isinstance(metadata, Mapping) and metadata.get(DESCRIPTIONS_NOT_SHOWN_META_KEY) is True


@dataclass(frozen=True)
class _Rediscovery:
    """부재 상태의 호출 하나가 재해소에서 만난 것 — 셋 중 하나다.

    여전히 없거나(*absence* 가 그 걸음의 문장을 쥔다), 이 호출이 조립을 세웠거나
    (*notice* 가 찬다), 다른 호출이 이미 세웠거나(둘 다 비었다 — 고지는 그 호출이
    이미 실어 보냈다).

    ★부재의 문장을 값으로 **들고 나온다**: 거절문을 쓸 때 서버 상태를 다시 읽으면
    그 사이에 다른 워커가 조립을 세운 창에서 «왜»가 빈 채로 나간다.
    """

    absent: bool
    notice: Optional[Notice] = None
    absence: str = ""
    # 그 부재의 사유(``ABSENT_*``) — 처방을 고르는 근거.
    absence_reason: str = ""


class McpServer:
    """표면 전수를 tool로 답하는 stdio 서버 — 상태는 문 한 벌과 기다림 하나."""

    def __init__(
        self,
        catalog: Sequence[ToolSpec],
        name: str = SERVER_NAME,
        version: str = SERVER_VERSION,
        fault_log: Optional[FaultLog] = None,
        absence: Optional[str] = None,
        pending: Optional[PendingStore] = None,
        manual_transport: str = "instructions",
        context_id: Optional[str] = None,
        absence_reason: str = "",
        request_transport: Optional[RequestTransport] = None,
        attribution: Optional[CallerAttribution] = None,
        attribution_factory: Callable[[ServiceAssembly], CallerAttribution] | None = None,
        absence_remedy_command: str = "",
        hook_check: Optional[HookWiringCheck] = None,
        catalog_source: Optional[CatalogSource] = None,
    ) -> None:
        # 문 한 벌을 지금의 정의로 다시 짓는 재료 — 있으면 정의가 바뀐 뒤의 tools/list 에서 설명이 새로 선다.
        self._catalog_source = catalog_source
        self._built_from = None if catalog_source is None else catalog_source.state()
        # initialize 의 훅 배선 검사 — 있으면 빠진 훅을 instructions 맨 앞에 싣는다. 없으면 악수는 그대로다.
        self._hook_check = hook_check
        # Antigravity 호출의 답에 훅 이상을 싣고 큰 답을 스풀하는 래핑 층 — 연결마다 하나.
        self._agy_notices = AgyHookNotices(hook_check)
        # 호출 귀속 — 있으면 tools/call 마다 ``_meta`` 의 toolUseId 로 호출자를
        # 정하고 그 호출 동안 세운다. 부재 상태로 선 서버는 조립이 서는 순간 *factory* 로 세운다.
        self._attribution = attribution
        self._attribution_factory = attribution_factory
        self._requests = request_transport
        self._doors = _Doors.of(catalog)
        self._name = name
        self._version = version
        self._manual_transport = manual_transport
        # 이 서버가 대표하는 **연결 문맥** — 있으면 도구 응답마다
        # 그 식별자를 싣고, 부재 저장소를 재발견할 때도 같은 문맥의 장부로 문을
        # 세운다. 없으면(시험·조립 전역 문) 응답에 아무것도 얹지 않는다.
        self._context_id = context_id
        # 공유 읽기 연결·색인 한 벌을 만지는 자리는 ToolSpec.call 하나다. 여기서
        # 잠그면 stdio와 hermes 플러그인 두 무대가 같은 직렬화 계약을 쓴다.
        self._surface_lock = threading.Lock()
        # 한 서버 수명 안의 호출 차례. 호스트 로그의 session prefix와 합치면
        # 예약→등록→백업의 순서를 원문 인자 없이 재구성할 수 있다.
        self._call_count = 0
        # 자리가 없으면 «없는 자리»를 쥔다 — 사고 경계 자체는 사고 파일의 유무와
        # 무관하게 선다(응답과 stderr는 언제나 나간다).
        self._faults = fault_log or FaultLog(None)
        # 열린 문이 0인 **사유** 한 문장(저장소 부재). 없는 이름의 거절이 그때만
        # 다른 «왜»를 싣는다 — 문이 0인 서버에 «tools/list를 보라»고 답하면 그
        # 목록이 비어 있어 부르는 쪽이 아무것도 못 알아낸다.
        self._absence = absence
        # 그 부재의 사유 — 문 0인 서버의 거절이
        # 세우는 명령·수리 명령·사람의 확인 가운데 무엇을 싣는지의 근거.
        self._absence_reason = absence_reason
        # 그 부재의 거절이 싣는 세우는 한 줄 — 부르는 쪽이 세션 자리를 알면 그 자리로
        # 들어가는 줄을 준다. 빈 값이면 설치기의 위치 없는 명령이다.
        self._absence_remedy_command = absence_remedy_command
        # 아직 서지 못한 저장소 — 있으면 이 서버는 «부재 상태»다: 문 전량을
        # 광고하되 호출마다 저장소를 다시 찾는다. 조립이 서는 순간 이
        # 자리는 None이 되고, 그 전이는 한 번뿐이며 되돌아가지 않는다.
        self._pending = pending
        # 악수의 능력 선언 — 목록이 나중에 바뀔 수 있는 서버가 거짓을 선언하면
        # 호스트는 갱신을 받을 근거를 잃는다(그래서 전이 뒤에도 이 값은 그대로다:
        # 악수는 한 번뿐이고, 그 한 번이 말한 것은 이 서버 수명의 사실이다).
        self._announces_list_change = pending is not None or catalog_source is not None
        # 알림이 나갈 자리 — :meth:`serve` 가 프레이밍의 sink를 여기 건다.
        self._sink: Optional[TextIO] = None
        # initialize 에서 밝힌 호스트 이름공간(예: "agy"·"codex"·"claude") — 알 수 없으면 None.
        self._client_host: Optional[str] = None

    # ------------------------------------------------------------ 루프

    def attach_sink(self, sink: TextIO) -> None:
        """알림이 나갈 자리를 건다 — :meth:`serve` 없이 :meth:`handle` 로 부르는 자리(direct 소유자의 문맥)."""
        self._sink = sink

    def serve(self, source: TextIO, sink: TextIO) -> None:
        """줄 단위 JSON-RPC를 순차로 처리한다 — EOF면 조용히 끝난다.

        ★*sink* 는 응답의 자리이면서 **알림의 자리**다: 부재 상태의 서버가
        저장소를 만나면 그 호출의 응답보다 **먼저** 목록 변경 알림을 이 줄에
        눕힌다(:meth:`_announce_tool_list_change`). 그래서 여기서 한 번 건다 —
        알림은 요청의 답이 아니라 서버가 먼저 말하는 문장이라 반환값으로는 못
        나간다.
        """
        self._sink = sink
        logger.info(
            "MCP server started — %d tools: %s",
            len(self._doors.specs),
            " · ".join(self._doors.by_name),
        )
        for line in source:
            if not line.strip():
                continue
            answer = self._answered(line)
            if answer is None:
                continue
            sink.write(json.dumps(answer, ensure_ascii=False) + "\n")
            sink.flush()

    def _answered(self, line: str) -> Optional[Dict[str, Any]]:
        try:
            message = json.loads(line)
        except ValueError as bad:
            logger.error("JSON could not be read — %s", bad)
            return _error(None, _PARSE_ERROR, f"JSON parse error: {bad}")
        if not isinstance(message, Mapping):
            return _error(
                None, _INVALID_REQUEST, "request has to be an object"
            )
        return self.handle(message)

    # ------------------------------------------------------------ 디스패치

    def handle(self, message: Mapping[str, Any], *,
               request_transport: Optional[RequestTransport] = None) -> Optional[Dict[str, Any]]:
        """메시지 하나 → 응답 하나(알림이면 ``None``).

        시험이 무는 자리다 — 프레이밍(:meth:`serve`)과 갈라 두면 왕복을
        파일 없이 볼 수 있다.
        """
        method = str(message.get("method", ""))
        identity = message.get("id")
        if identity is None:
            logger.debug("notification %r — no response", method)
            return None
        if method == "initialize":
            return _result(identity, self._initialized(message))
        if method == "tools/list":
            if _descriptions_not_shown(message):
                logger.debug("tools/list answered for a caller that does not show the descriptions")
                doors = self._doors
            else:
                doors = self._listed_doors()
                doors.listed.set()
            return _result(
                identity,
                {"tools": [spec.advertised() for spec in doors.specs]},
            )
        if method == "tools/call":
            called, agy_session = self._called_with_agy_session(message, request_transport)
            answered = _result(identity, called)
            if self._sink is not None and self._catalog_source is not None and says_definition_changed(answered):
                # 정의가 바뀌었다고 말하는 답이다 — 설명이 낡았으니 호스트가 목록을 다시 받게 한다.
                self._announce_tool_list_change()
            if self._context_id:
                answered = with_client_context(answered, self._context_id)
            return self._agy_notices.delivered(message, answered, agy_session)
        if method == "ping":
            return _result(identity, {})
        if method in UNADVERTISED_METHODS:
            # 광고하지 않은 능력을 묻는 클라이언트(ChatGPT 등)의 정상 탐색이다 — 답은
            # 같은 method-not-found 이고 로그만 DEBUG 다.
            logger.debug("unadvertised method — %r (method not found)", method)
        else:
            logger.error("unknown method — %r", method)
        return _error(
            identity, _METHOD_NOT_FOUND, f"method not found: {method}"
        )

    def _listed_doors(self) -> _Doors:
        """``tools/list`` 가 답할 문 한 벌 — 재료가 있고 정의가 바뀌었으면 지금의 정의로 설명을 다시 짓는다."""
        source = self._catalog_source
        if source is None or self._pending is not None:
            return self._doors
        with self._surface_lock:
            state = source.state()
            if state != self._built_from:
                self._built_from = state
                self._doors = _Doors.of(source.build())
                logger.info("tool descriptions built again — the store's definition changed")
            return self._doors

    def _initialized(self, message: Mapping[str, Any]) -> Dict[str, Any]:
        """악수 — 클라이언트가 말한 판을 되돌린다(모르면 기본판).

        ★``listChanged`` 는 **이 서버의 목록이 바뀔 수 있는가**의 답이다: 부재로
        선 서버는 저장소를 만나면 설명을 그 저장소의 어휘로 다시 세우므로 참이고,
        저장소의 정의에서 설명을 짓는 서버는 정의가 바뀌면 목록이 바뀌므로 참이다. 바뀔 수
        있는 서버가 거짓을 선언하면 호스트는 갱신을 받을 근거를 잃는다.
        """
        params = message.get("params")
        asked = ""
        if isinstance(params, Mapping):
            asked = str(params.get("protocolVersion", ""))
        self._client_host = host_of(client_name_of(message))
        return {
            "protocolVersion": asked or DEFAULT_PROTOCOL_VERSION,
            "capabilities": {
                "tools": {"listChanged": self._announces_list_change}
            },
            "serverInfo": {"name": self._name, "version": self._version},
            # 훅 운반을 명시한 연결에서는 도구마다 복제될 전문을 싣지 않는다. 훅이 빠진 자리면 그 경고가 맨 앞이다.
            "instructions": with_warning(
                mcp_instructions(self._manual_transport),
                "" if self._hook_check is None else self._hook_check.warning(client_name_of(message)),
            ),
        }

    def _verified_agy_session(self, resolution: Optional[CallerResolution], metadata: object) -> str:
        """Return conversation UUID only when this call is attributed to ``AGY_NAMESPACE``."""
        if self._client_host not in (None, AGY_NAMESPACE):
            return ""
        if resolution is None:
            if isinstance(metadata, Mapping) and metadata.get(TOOL_USE_META_KEY):
                return ""
            effective = resolve_agy_caller(metadata, lambda: "")
        else:
            effective = resolution
        if effective is None or not effective.attributed() or namespace_of(effective.caller_key) != AGY_NAMESPACE:
            return ""
        return effective.caller_key.split(":", 1)[1]

    def _called_with_agy_session(
        self, message: Mapping[str, Any], request_transport: Optional[RequestTransport] = None,
    ) -> Tuple[Dict[str, Any], str]:
        """``tools/call`` — 호출자를 귀속한 채 표면을 부르고, 검증된 AGY 세션 ID를 함께 반환한다.

        귀속 seam 이 없는 서버(시험·세션을 모르는 Hermes 문)는 지금 그대로다. 있으면
        ``_meta`` 의 toolUseId 로 기록을 찾아 그 호출 동안 호출자를 세운다. toolUseId 가
        없는 Codex 호출은 ``_meta`` 의 sessionId·threadId 로 호출자를 세운다(:mod:`~lncontextservice.surface.codex_call_attribution`). Hermes 세션에 결속된 연결은 그 세션
        문 자체가 호출자다(:mod:`~lncontextservice.surface.hermes_call_attribution`).
        못 정하면 연결이 결속한 세션이 호출자이고(:func:`~lncontextservice.surface.call_attribution.
        active_caller` 가 비어 있다), 결속된 세션이 Claude 의 것이거나 Codex 호출이면 그 사실을 ``caller_unattributed``
        고지로 싣는다 — 조용히 연결의 세션으로 대체하지 않는다.
        """
        attribution = self._attribution
        params = message.get("params")
        metadata = params.get("_meta") if isinstance(params, Mapping) else None
        if attribution is None:
            answer = self._dispatched(message, request_transport)
            return answer, self._verified_agy_session(None, metadata)
        resolution = resolve_caller(metadata, attribution.lookup)
        if resolution.reason_tag == REASON_NO_TOOL_USE_ID:
            # 호스트 갈래를 고르는 seam — Codex·Hermes 호출이 아니면 Claude 의 결과 그대로다.
            resolution = (
                resolve_agy_caller(metadata, attribution.bound_session)
                or resolve_codex_caller(metadata, attribution.bound_session)
                or resolve_hermes_caller(attribution.bound_session)
                or resolution
            )
        with attributed_as(resolution):
            answer = self._dispatched(message, request_transport)
        if resolution.attributed():
            return answer, self._verified_agy_session(resolution, metadata)
        bound = attribution.bound_session()
        # 요청이 ``claudecode/toolUseId`` 를 실었으면 부른 쪽은 Claude Code 다 — 결속을
        # 못 읽은 자리(기록 자리가 깨졌다)에서도 그 사실로 고지한다. Codex 호출의 미귀속도
        # 고지한다.
        loud = (
            namespace_of(bound) == CLAUDE_NAMESPACE
            or resolution.reason_tag != REASON_NO_TOOL_USE_ID
        )
        if not loud:
            logger.debug(
                "call not attributed (%s) — the connection's session %r answers it",
                resolution.reason_tag, bound,
            )
            return answer, ""
        if resolution.reason_tag == REASON_NO_CODEX_THREAD_META:
            logger.warning(
                "codex call not attributed (%s) — the request _meta has no usable "
                "sessionId/threadId, so the connection's session %r answers it and a "
                "child thread's call may be counted as its parent's",
                resolution.reason_tag, bound,
            )
        else:
            logger.warning(
                "call not attributed (%s) — the connection's session %s answers it, so a "
                "subagent call or a call after /clear may be counted as that session's",
                resolution.reason_tag, bound,
            )
        response = json.loads(answer["content"][0]["text"])
        return _tool_answer(_with_notice(response, Notice(
            kind=NOTICE_CALLER_UNATTRIBUTED,
            values={"reason_tag": resolution.reason_tag},
        ))), ""

    def _dispatched(self, message: Mapping[str, Any],
                    request_transport: Optional[RequestTransport] = None) -> Dict[str, Any]:
        """``tools/call`` — 표면 하나를 부르고 그 응답을 그대로 싣는다.

        부재 상태(:class:`~lncontextservice.surface.store_opening.PendingStore`)면 그
        앞에 한 걸음이 더 있다 — 꼴 검증과 저장소 재해소
        (:meth:`_called_while_pending`).
        """
        doors = self._doors
        params = message.get("params")
        if not isinstance(params, Mapping):
            return _tool_answer(
                _no_such_surface(
                    UNNAMED_TOOL,
                    tuple(doors.by_name),
                    self._absence,
                    self._absence_reason,
                    self._absence_remedy_command,
                )
            )
        name = str(params.get("name", ""))
        spec = doors.by_name.get(name)
        if spec is None:
            logger.error("name outside the surface catalogue — %r", name)
            return _tool_answer(
                _no_such_surface(
                    name, tuple(doors.by_name), self._absence,
                    self._absence_reason, self._absence_remedy_command,
                )
            )
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, Mapping):
            return _tool_answer(
                refused(
                    spec.shape.surface(),
                    surface_rejection_dict(
                        SurfaceRejection(
                            spec.shape.surface(),
                            argument_refusal(
                                "arguments_not_object",
                                "arguments",
                                KIND_OBJECT,
                                type(arguments).__name__,
                            ),
                        )
                    ),
                    (),
                )
            )
        port = request_transport or self._requests
        metadata = params.get("_meta")
        supplied = isinstance(metadata, Mapping) and REQUEST_META in metadata
        try:
            # direct 의 영수증 도구는 request 없이 지금의 쓰기 op 를 부른다 — 응답을 잃은 쓰기의 확인은 node
            # 재조회다.
            if supplied and (port is None or self._pending is not None):
                raise RequestEvidenceError("request_recovery_unsupported")
            if self._pending is not None:
                return _tool_answer(self._called_while_pending(spec, arguments))
            request = None
            if isinstance(metadata, Mapping) and supplied and port is not None:
                with self._surface_lock:
                    request = port.bind(metadata[REQUEST_META], name, arguments)
            with requesting(request):
                return _tool_answer(self._called_surface(spec, arguments))
        except RequestEvidenceError as rejected:
            return _tool_answer(_request_evidence_refused(name, rejected))
        except SurfaceRejection as rejected_shape:
            return _tool_answer(refused(name, surface_rejection_dict(rejected_shape), ()))

    # -------------------------------------------------- 부재 상태의 호출

    def _called_while_pending(
        self, spec: ToolSpec, arguments: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """저장소가 아직 없는 서버의 호출 — 검증 → 재해소 → 거절 또는 조립.

        ★**꼴 검증이 먼저다**(잠긴 삭제 문과 같은 규율 · :meth:`~lncontext.
        surface.write_surface.WriteSurface.delete`): 부재만 답하면 요청의 다른
        병(오타 키·필수 결손)이 부재 뒤에 숨어, 저장소를 세운 뒤 같은 요청이 또
        거절당한다. 두 병은 한 번에 다 보여야 한다.

        ★**재해소는 기동과 같은 함수·같은 인자다** — 판정의 중복이 없다.
        """
        try:
            spec.shape.accept(arguments)
        except SurfaceRejection as rejection:
            return refused(
                spec.shape.surface(), surface_rejection_dict(rejection), ()
            )
        try:
            met = self._rediscovered()
        except Exception as accident:  # noqa: BLE001 — 조립도 사고 경계 안이다.
            # ★조립의 실패는 조용히 «아직 없다»로 접지 않는다: 저장소는 있는데
            # 못 여는 것과 저장소가 없는 것은 다른 병이고, 후자로 위장하면 그
            # 처방(«초기화하라»)이 영원히 안 듣는다.
            return self._faulted(SERVER_NAME, accident, arguments)
        if met.absent:
            return self._store_still_absent(
                spec.name, met.absence, met.absence_reason
            )
        # 새 조립의 문으로 부른다 — 이름은 같아도 «부를 자리»가 갈렸다.
        answered = self._called_surface(
            self._doors.by_name.get(spec.name, spec), arguments
        )
        return _with_notice(answered, met.notice) if met.notice else answered

    def _rediscovered(self) -> _Rediscovery:
        """저장소를 지금 다시 찾고, 찾았으면 그 자리에서 문을 갈아 끼운다.

        전이는 잠금 안에서 **한 번만** 일어난다 — 여러 워커가 동시에 두드려도
        조립은 하나고, 뒤늦게 잠금을 잡은 호출은 이미 선 문으로 그대로 간다
        (고지는 세운 호출이 이미 실어 보냈다).
        """
        with self._surface_lock:
            pending = self._pending
            if pending is None:
                return _Rediscovery(absent=False)
            opened = pending.opened_now()
            if opened is None:
                return _Rediscovery(
                    absent=True,
                    absence=pending.absence(),
                    absence_reason=pending.absence_reason(),
                )
            if self._attribution_factory is not None:
                self._attribution = self._attribution_factory(opened.assembly)
            self._catalog_source = self._source_on(opened.assembly)
            self._built_from = self._catalog_source.state()
            self._doors = _Doors.of(self._catalog_source.build())
            self._faults = opened.fault_log
            self._pending = None
            logger.info(
                "server that started with no store built its assembly — "
                "%d tools now stand on this store's vocabulary",
                len(self._doors.specs),
            )
            # 알림이 응답보다 **먼저** 줄에 눕는다(응답은 이 호출이 돌아간 뒤에
            # 써진다) — 그 순서가 «목록이 바뀐 뒤의 답»이라는 사실을 나른다.
            self._announce_tool_list_change()
            # 이 호출에서 저장소를 만났다는 사실 하나와, 호스트가 목록 갱신을
            # 받았는가(안 받으면 설명만 기본 어휘로 남고 문의 동작은
            # 같다). 두 사실의 산문은 도구 설명이 나른다.
            return _Rediscovery(
                absent=False,
                notice=Notice(
                    kind=NOTICE_STORE_OPENED_DURING_CALL,
                    values={"list_changed_notified_flag": True},
                ),
            )

    def _source_on(self, assembly: ServiceAssembly) -> CatalogSource:
        """재발견한 조립 위의 문 — 연결 문맥이 있으면 **그 문맥의 장부**로 선다."""
        if self._context_id:
            return conversation_source(assembly, self._context_id)
        return CatalogSource(lambda: build_catalog(assembly), assembly.definition_state)

    def context_id(self) -> Optional[str]:
        """이 서버가 대표하는 연결 문맥 — 없으면 ``None``(관측용)."""
        return self._context_id

    def _store_still_absent(
        self, name: str, absence: str, absence_reason: str = ""
    ) -> Dict[str, Any]:
        """다시 걸었는데도 없다 — **다음 걸음의 명령 한 줄**을 실은 거절 하나.

        부르는 쪽이 이 요청을 고쳐서 될 일이 아니므로 응대는 «못 고침»이고, 그
        자리를 여는 것은 사람이 치는 명령 하나다. 걸어 본 범위의 서술은 로그의
        것이다 — 응답이 나르는 값은 «무엇을 실행하면 열리는가» 하나다.

        ★**세우기 전에 사람이 봐야 하는 부재는 세우는 명령을 싣지 않는다**:
        깨진 워크트리에서 세우는 명령을 따르면 본
        체크아웃과 갈라진 별도 기록이 그 자리에서 태어나고, 무엇인지 알 수 없는
        ``.ln_context`` 에 세우면 잃은 DB 가 그 밑에 묻힌다. 그때 remedy 는 수리
        명령이거나(워크트리) 없고(그 디렉터리를 본 사람만 안다), 왜 그런지는
        ``detail`` 이 발견의 문장 그대로 나른다 — 로그에만 남기면 부르는 쪽은
        «세워라»만 읽는다.
        """
        logger.info(
            "call with no store — tool=%s · resolved again and found none "
            "(%s)",
            name,
            absence,
        )
        return _store_absent_refusal(absence, absence_reason)

    def _announce_tool_list_change(self) -> None:
        """목록이 바뀌었다는 알림 하나 — 응답이 아니라 서버가 먼저 하는 말이다.

        ★**보낼 자리가 없으면 크게 말한다**: 알림을 못 보낸 서버는
        «문은 새 저장소로 도는데 호스트의 설명은 옛 것»으로 남는다. 조용히
        넘기면 그 어긋남은 아무 데도 안 적힌다.
        """
        sink = self._sink
        if sink is None:
            logger.error(
                "there is nowhere to send %s — this server was called "
                "without wire framing. The tools run on the new store but "
                "the caller's list is not refreshed",
                TOOL_LIST_CHANGED,
            )
            return
        sink.write(list_changed_line())
        sink.flush()

    def _called_surface(
        self, spec: ToolSpec, arguments: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """표면 하나를 부른다 — **사고는 여기서 멈춘다**(모듈 도크).

        ``Exception`` 만 잡는다. ``KeyboardInterrupt``·``SystemExit`` 은 «이 서버를
        끝내라»는 지시라 사고가 아니고, 그것까지 응답으로 바꾸면 종료가 안 된다.
        """
        # 같은 McpServer = 같은 ServiceAssembly = 같은 읽기 연결·색인 한 벌.
        # 호출이 서로 다른 호스트 워커에서 와도 이 경계를 한 번에 하나만 지난다.
        with self._surface_lock:
            self._call_count += 1
            call_no = self._call_count
            started = time.monotonic()
            logger.info(
                "surface call #%d started — tool=%s · surface=%s · "
                "argument keys %s · %s",
                call_no,
                spec.name,
                spec.shape.surface(),
                _argument_keys(arguments),
                _argument_coordinates(arguments),
            )
            call = spec.call
            if spec.call_before_listing is not None and not self._doors.listed.is_set():
                # 이 문 한 벌의 설명은 호출자에게 전달된 적이 없다 — 설명에 묶인 값 없이 부른다.
                logger.debug(
                    "surface call #%d — tool=%s is called before its description was listed",
                    call_no, spec.name,
                )
                call = spec.call_before_listing
            try:
                response = call(arguments)
            except RequestReplayed as replay:
                response = replayed_response(replay.identity, replay.outcome)
            except RequestEvidenceError as rejected:
                response = _request_evidence_refused(spec.name, rejected)
            except Exception as accident:  # noqa: BLE001 — 사고 경계다.
                response = self._faulted(
                    spec.shape.surface(), accident, arguments
                )
            logger.info(
                "surface call #%d finished — tool=%s · %s · %.3fs",
                call_no,
                spec.name,
                _response_coordinates(response),
                time.monotonic() - started,
            )
        return response

    def _faulted(
        self,
        surface: str,
        accident: BaseException,
        arguments: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """사고 하나 → 응답 하나. 순서가 있다: 로그 → 파일 → 응답.

        로그는 **언제나** 나가고(사고 파일이 없어도 stderr는 있다), 파일은 자리가
        있을 때만 적히며, 응답은 둘의 성패와 무관하게 부르는 쪽으로 간다 — 사고
        위의 사고가 사고를 가리지 않게.
        """
        fault = SurfaceFault.of(
            surface=surface,
            error=accident,
            at=time.time(),
            log_path=self._faults.path_text(),
        )
        # 서버 로그 줄과 사고 줄은 저장소가 봉인 저장소이든 아니든 고리마다 종류, 메시지, 프레임을 싣는다.
        logger.error("%s", fault.logged_text())
        self._faults.record(fault, arguments)
        return faulted(fault.surface, fault.as_dict(), ())


# ---------------------------------------------------------------- wire 잔손


def _argument_keys(arguments: Mapping[str, Any]) -> str:
    """본문 값은 숨기고 호출 모양만 남긴다."""
    return ", ".join(sorted(str(key) for key in arguments)) or "(none)"


def _argument_coordinates(arguments: Mapping[str, Any]) -> str:
    """흐름을 잇는 번호와 관계 개수 — 산문·행위자 값은 로그에 안 싣는다."""
    facts: List[str] = []
    for name in (
        "draft_no", "node_no", "leaf_no", "parent_no", "new_parent_no",
        "reason_no", "duplicate_of_no", "ancestor_no", "subtree_root_no",
    ):
        value = arguments.get(name)
        if isinstance(value, int) and not isinstance(value, bool):
            facts.append(f"{name}={value}")
    for name in ("cited_nos", "sibling_complement_nos"):
        value = arguments.get(name)
        if isinstance(value, (list, tuple, Mapping)):
            facts.append(f"{name}_count={len(value)}")
    return "coordinates " + (" · ".join(facts) if facts else "(none)")


def _response_coordinates(response: Mapping[str, Any]) -> str:
    """공통 응답 봉투를 성공·거절·사고 한 꼴의 감사 문장으로 읽는다."""
    if response.get("ok") is True:
        result = response.get("result")
        facts: List[str] = []
        if isinstance(result, Mapping):
            for name in (
                "draft_no", "node_no", "stage_tag",
                "target_no", "successor_no", "migrated_children",
            ):
                value = result.get(name)
                if value is not None:
                    facts.append(f"{name}={value}")
            confrontation = result.get("similarity_report")
            if isinstance(confrontation, Mapping):
                for name in (
                    "similar_nodes", "unconfirmed_nodes",
                    "nodes_by_parent", "signposts",
                ):
                    value = confrontation.get(name)
                    if isinstance(value, list):
                        facts.append(f"{name}_count={len(value)}")
        return "result=ok" + (" · " + " · ".join(facts) if facts else "")

    rejection = response.get("rejection")
    if isinstance(rejection, Mapping):
        faults = rejection.get("faults")
        spelled = (
            ",".join(
                str(one.get("code"))
                for one in faults
                if isinstance(one, Mapping)
            )
            if isinstance(faults, list)
            else "(none)"
        )
        return f"result=refused · codes={spelled or '(none)'}"
    if isinstance(response.get("fault"), Mapping):
        return "result=fault"
    return "result=unknown"


def _project_command() -> str:
    """프로젝트 자리를 세우는 명령 한 줄 — **설치기의 한 자리**에서 받아 온다.

    서버는 제 인터프리터(``sys.executable``)와 제 모듈 위치를 이미 알고 있으므로
    이 한 줄을 조립할 수 있다. 그러나 조립하는 함수는 설치기에 하나만 두고 양쪽이
    같은 것을 읽는다 — 문면을 두 자리에서 각자 지으면 그중 하나가 반드시 낡고,
    낡은 안내는 그대로 따라 친 사람을 엉뚱한 자리로 보낸다.

    ★**지연 import**: 설치기는 자리표의 정본이라 이 모듈의 env 이름을 들여 쓴다.
    여기서 모듈 수준으로 되받으면 그 방향이 닫혀 순환이 선다. 부르는 자리가
    런타임(거절 조립)이므로 함수 안에서 끊는다.
    """
    from lninstallbase.locations import InstallerLocations

    return InstallerLocations.from_runtime().project_command()


def _project_command_in(folder: str) -> str:
    """그 폴더로 들어가 프로젝트 자리를 세우는 한 줄 — 서버가 선 자리와 대화의 폴더가 다를 때의 처방이다."""
    if sys.platform == "win32":
        quoted = folder.replace("'", "''")
        return f"Set-Location -LiteralPath '{quoted}'; {_project_command()}"
    return f"cd {shlex.quote(folder)} && {_project_command()}"


def _with_notice(
    response: Mapping[str, Any], notice: Notice
) -> Dict[str, Any]:
    """응답 하나에 wire 층의 고지 하나를 더한다 — 표면의 고지 칸을 그대로 쓴다.

    칸을 새로 만들지 않는 이유: 받는 쪽은 이미 그 칸을 «이 응답이 함께 말하는
    사실들»로 읽고 있고(색인 따라잡기·장부 고지가 같은 자리로 간다), 칸이 하나
    늘면 그 칸을 안 읽는 소비자에게 이 사실이 통째로 안 보인다.
    """
    carried = dict(response)
    notices = list(carried.get("notices", ()))
    notices.append(notice.as_dict())
    carried["notices"] = notices
    return carried


def _request_evidence_refused(name: str, rejected: RequestEvidenceError) -> Dict[str, Any]:
    """요청 증거의 거절 — 다른 거절과 같은 값객체로 짓는다.

    증거의 코드는 그 경우의 이름이고 ``reason_tag`` 로도 실린다. 인자로는 못 고치는 호스트·전송의 문제라 코드는
    경우 표가 NOT_RECOVERABLE 로 준다.
    """
    return refused(
        name,
        surface_rejection_dict(
            SurfaceRejection(name, Refusal(case=rejected.code, values={"reason_tag": rejected.code}))
        ),
        (),
    )


def _store_absent_refusal(
    absence: str, absence_reason: str = "", remedy_command: str = "", *, say_where: bool = False,
) -> Dict[str, Any]:
    """저장소 부재의 거절 하나 — 두 무대(stdio 재해소·hermes 빈 표면)가 같은 것을 쓴다.

    처방은 사유가 가른다: 두 자리에 그냥
    없었으면 세우는 명령이고, 사람이 그 자리를 먼저 봐야 하는 사유(무엇인지 알 수
    없는 디렉터리 · 프로필 흔적과 저장소의 혼재 · git 에게 묻지 못함)에는 칠 명령이
    없어 발견의 문장(``detail``)만 있다 — 그 자리를 본 사람이 다음 걸음을 정한다.
    ``absence_tag`` 가 사유를 값으로 나르므로 부르는 쪽이 문장을 해석하지 않는다.
    조립이 한 자리라 어느 무대의 거절도 다른 처방을 말하지 않는다. *say_where* 는 세우는 명령을 싣는 거절에도 발견의
    문장을 싣는다 — 부른 대화의 폴더가 서버가 선 자리와 다르면 어디를 봤는지가 답에 있어야 한다.
    """
    values: Dict[str, Any] = {"reason_tag": REASON_STORE_ABSENT}
    if absence_reason:
        values["absence_tag"] = absence_reason
    if founding_refused(absence_reason):
        values["detail"] = absence
        case = "store_absent_needs_a_look"
    else:
        if say_where:
            values["detail"] = absence
        values["remedy_command"] = remedy_command or _project_command()
        case = "store_absent"
    return refused(
        SERVER_NAME,
        surface_rejection_dict(
            SurfaceRejection(
                SERVER_NAME,
                Refusal(case=case, values=values),
            )
        ),
        (),
    )


def _no_such_surface(
    name: str,
    known: Sequence[str],
    absence: Optional[str] = None,
    absence_reason: str = "",
    remedy_command: str = "",
) -> Dict[str, Any]:
    """계약 «이 밖의 동사는 표현이 존재하지 않는다»를 값으로 답한다.

    ★**저장소가 없으면 응대가 갈린다**: 문이 0인 것은 동사가 계약 밖이어서가
    아니라 열 저장소가 없어서다 — 그때는 «못 고침 + 세울 명령»이고, 이름이 그냥
    틀린 것은 «다른 문으로 가라 + 열린 문 이름 전량»이다. 앞 판은 둘을 한 코드로
    답해 부르는 쪽이 «목록을 보라»는 안내를 받고 빈 목록을 봤다.

    ★*absence* 갈래는 **문이 0인 서버**의 것이다: stdio 서버는 저장소가 없어도
    문 전량을 광고하므로 이 갈래를 안 지나고, 그 무대의 부재는
    :meth:`McpServer._store_still_absent` 가 답한다. 문 0으로 서는 자리는 hermes
    의 세션별 빈 표면 하나뿐이다(:class:`~lnhermes.surface_registry.
    SurfaceRegistry`).
    """
    if absence:
        logger.info("call with no store — tool=%s · %s", name, absence)
        return _store_absent_refusal(absence, absence_reason, remedy_command)
    return refused(
        SERVER_NAME,
        surface_rejection_dict(
            SurfaceRejection(
                SERVER_NAME,
                Refusal(
                    case="unknown_tool_name",
                    # 부를 자리를 못 정한다 — 이름이 계약 밖이라 «어느 문인가»의
                    # 답이 없고, 값이 나르는 것은 고를 수 있는 이름 전량이다.
                    values={"tool": None, "expected": list(known)},
                ),
            )
        ),
        (),
    )


def _tool_answer(response: Mapping[str, Any]) -> Dict[str, Any]:
    """표면 응답 → MCP tool 결과. 거절은 ``isError`` 로 켜서 **보이게** 한다.

    ★**들여쓰기를 싣지 않는다**: 받는 쪽이 사람이 아니라 행위자의 컨텍스트라,
    ``indent`` 는 의미를 0만큼 늘리고 자리를 12~31%만큼 먹는다(2026-08-14 실측
    — 본문이 장부로 빠진 응답일수록 서식의 비중이 커져 31%에 이른다). 줄바꿈과
    공백이 사라져도 JSON은 같은 값이다.

    ★**같은 답을 두 벌 싣지 않는다**: ``structuredContent`` 는 ``outputSchema``
    를 선언한 문의 자리인데(MCP), 이 표면은 그것을 선언하지 않는다 — 선언 없이
    보내면 받는 쪽이 쓸 근거가 없는 사본 한 벌이 매 응답마다 통째로 더 나간다.
    문면 하나가 유일한 답이고, 구조가 필요한 쪽은 그 문면을 파싱한다.
    """
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    response, ensure_ascii=False, separators=(",", ":")
                ),
            }
        ],
        "isError": not bool(response.get("ok", False)),
    }


def _result(identity: Any, payload: Mapping[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": identity, "result": dict(payload)}


def _error(identity: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": identity,
        "error": {"code": code, "message": message},
    }


# ---------------------------------------------------------------- 엔트리


def build_server(
    assembly: ServiceAssembly, fault_log: Optional[FaultLog] = None,
    manual_transport: str = "instructions",
) -> McpServer:
    """조립 하나를 감싼 서버 — 시험이 fake 조립으로 왕복을 관측한다."""
    source = CatalogSource(lambda: build_catalog(assembly), assembly.definition_state)
    return McpServer(source.build(), fault_log=fault_log, manual_transport=manual_transport, catalog_source=source)


def conversation_catalog(
    assembly: ServiceAssembly,
    context_id: str,
    session_writes: Optional[SessionWrites] = None,
) -> Tuple[ToolSpec, ...]:
    """연결 문맥 하나의 문 전수 — 조립은 공유하고 장부만 그 문맥의 것이다.

    *session_writes* 를 안 주면 direct 의 자리 — 저장소 옆 세션 운용 파일의 그 문맥
    (:meth:`~lncontextservice.surface.service_assembly.ServiceAssembly.session_writes`)이다.
    """
    return conversation_source(assembly, context_id, session_writes).build()


def conversation_source(
    assembly: ServiceAssembly,
    context_id: str,
    session_writes: Optional[SessionWrites] = None,
) -> CatalogSource:
    """연결 문맥 하나의 문을 짓는 재료 — 표면과 장부는 한 벌이고, 지을 때마다 설명만 새로 선다."""
    ledger = assembly.session_ledger(context_id)
    surfaces = assembly.conversation(
        ledger,
        session_writes if session_writes is not None
        else assembly.session_writes(context_id),
    )
    # 호출이 전문으로 낸 번호를 그 호출 끝에 세션 운용 파일에 적는다 — 회상 훅이 읽는다.
    return CatalogSource(
        lambda: tuple(spec.rewired(ledger.written_after) for spec in build_conversation_catalog(assembly, surfaces)),
        assembly.definition_state,
    )


def direct_attribution(assembly: ServiceAssembly, context_id: str) -> CallerAttribution:
    """direct 연결의 호출 귀속 — 훅이 저장소 옆 세션 운용 파일에 적은 기록을 읽는다."""
    from lncontextservice.surface.direct_attribution import FileCallerAttribution
    from lncontextservice.surface.session_state import SessionStateFile

    database_path = assembly.database_path()
    state = None if database_path is None else SessionStateFile.beside(database_path)
    return FileCallerAttribution(state, context_id)


def build_conversation_server(
    assembly: ServiceAssembly,
    context_id: str,
    fault_log: Optional[FaultLog] = None,
    manual_transport: str = "instructions",
    session_writes: Optional[SessionWrites] = None,
    attribution: Optional[CallerAttribution] = None,
    hook_check: Optional[HookWiringCheck] = None,
) -> McpServer:
    """연결 문맥 하나를 대표하는 서버 — 직접 stdio 엔트리와 Hermes direct 가 세운다.

    문맥 식별자는 응답마다 실려 훅이 호스트 세션과 결속하고,
    장부는 그 세션의 epoch 로 비워진다. 세션의 쓴 번호는
    *session_writes* 가 없으면 세션 운용 파일에, Hermes 는 제 메모리에 둔다.
    """
    source = conversation_source(assembly, context_id, session_writes)
    return McpServer(
        source.build(),
        catalog_source=source,
        fault_log=fault_log,
        manual_transport=manual_transport,
        context_id=context_id,
        attribution=attribution,
        hook_check=hook_check,
    )


def hook_wiring_check_here(place: Path, home: Path) -> HookWiringCheck:
    """이 프로세스의 훅 배선 검사 — 자리는 인자, Codex 설정 자리와 설치 명령은 경계에서 읽는다.

    Codex 설정 자리(CODEX_HOME)가 잘못 적혔으면 Codex 검사가 «확인하지 못했다»로 말한다 — 조용히 기본 자리로
    바꾸지 않는다.
    """
    try:
        codex_home: Optional[Path] = configuration_home(home, process_environment())
    except ValueError as refused:
        logger.error("hook wiring check — the Codex configuration directory could not be settled: %s", refused)
        codex_home = None
    locations = InstallerLocations.from_runtime()
    return HookWiringCheck(place, home, codex_home, locations.global_command())


def _log_level(arguments: Sequence[str]) -> str:
    """``--log-level <레벨>`` → 로그 수위 하나. 안 주면 기본, 모르면 크게 멈춘다.

    ``--log-level=DEBUG`` 꼴도 같은 값으로 읽는다: 두 꼴 중 하나만 받으면 다른
    꼴로 적은 배선이 **말없이 무시되어** 기본 수위로 돌고, 그 침묵은 «분명 켰는데
    왜 안 나오지»로만 드러난다. 같은 이유로 값이 빈 자리(``--log-level`` 뒤에
    아무것도 없음)도 모르는 값과 같이 거절한다.
    """
    given: Optional[str] = None
    prefix = f"{LOG_LEVEL_OPTION}="
    for index, argument in enumerate(arguments):
        if argument == LOG_LEVEL_OPTION:
            given = arguments[index + 1] if index + 1 < len(arguments) else ""
        elif argument.startswith(prefix):
            given = argument[len(prefix) :]
    if given is None:
        return DEFAULT_LOG_LEVEL
    level = given.strip().upper()
    known = logging.getLevelNamesMapping()
    if level in known:
        return level
    names = sorted(known, key=lambda name: (known[name], name))
    raise ValueError(
        f"{LOG_LEVEL_OPTION} was given {given!r}, which is not a log "
        f"level. The levels are {names}; without this option the server "
        f"logs at {DEFAULT_LOG_LEVEL}. Nothing is guessed here: a level "
        "quietly replaced by the default would look like a server that "
        "logs the wrong thing for no visible reason.\n\n" + usage_text()
    )


# 서버가 도구를 내기 전에 쓰는 것 가운데 이 인터프리터가 가져오지 못하면 서버가 프로토콜 앞에서 죽는 모듈.
# numpy 는 검색 색인이 쓰고, 나머지 둘은 문 목록과 색인의 자리다 — 저장소와 임베딩 서버는 열지 않는다.
SELF_CHECK_MODULES: Tuple[str, ...] = (
    "numpy",
    "lnsealedrecord.disk_region_index",
    "lncontextservice.surface.tool_catalog",
)


def self_check(arguments: Sequence[str], out: TextIO, err: TextIO) -> int:
    """``--self-check`` — 서버를 열지 않고 import·numpy·로그 수위가 서는지 본다: 0 이면 ok, 1 이면 사유.

    표준 입력을 읽지 않고 저장소를 찾지 않는다. 실패마다 «<모듈>: <종류>: <문면>» 한 줄을 표준 오류에 쓴다 — 설치기가
    그 줄을 [failed] 의 원인으로 싣는다.
    """
    failures = []
    for name in SELF_CHECK_MODULES:
        try:
            importlib.import_module(name)
        except Exception as missing:  # 무엇이든 서버를 못 세운다 — 종류와 문면을 그대로 싣는다.
            failures.append(f"{name}: {type(missing).__name__}: {missing}")
    try:
        _log_level(arguments)
    except ValueError as wrong:
        failures.append(f"{LOG_LEVEL_OPTION}: {str(wrong).splitlines()[0]}")
    if failures:
        for line in failures:
            err.write(f"self-check failed — {line}\n")
        logger.error("self-check failed — interpreter=%s failures=%d", sys.executable, len(failures))
        return 1
    out.write(f"self-check ok — {sys.executable}\n")
    return 0


def main(
    argv: Optional[Sequence[str]] = None,
    help_sink: Optional[TextIO] = None,
) -> None:
    """저장소를 해소해 열고 stdio로 답한다(엔트리 · 콘솔 스크립트).

    로그는 **stderr로만** 나간다 — stdout은 프로토콜의 것이다. ``--help`` 만이
    stdout에 쓰는 예외인데, 그 모드에는 프로토콜이 아예 없다(서버를 안 연다).

    ★**저장소의 자리는 갈래가 없다**(:mod:`~lncontext.store.store_discovery`):
    이 프로세스가 선 cwd에서 발견한다. 어디에도 없으면 **죽지 않고** 부재 상태로
    선다 — 기동 실패로 내려가면 클라이언트에 남는 것은 «Connection closed» 한
    줄뿐이라(2026-08-13 실측) 가장 시끄러워야 할 사실이 가장 조용해진다.

    ★**인자는 둘이다** — ``--help``/``-h`` 와 ``--log-level <레벨>``. 로그 수위는
    이 프로세스를 **어떻게 관측하는가**의 값이라 저장소·주소와 달리 부르는 한 번의
    실행에 붙고, 그래서 프로세스 경계(env)가 아니라 명령줄에 선다. 모르는 값은
    조용히 기본으로 접지 않고 :class:`ValueError` 로 크게 멈춘다 — 조용히
    접으면 «DEBUG로 띄웠는데 왜 안 보이지»가 이 자리의 침묵으로만 남는다.

    ★**부재 상태의 서버도 문 전량을 광고한다**: 문면은 기본 사슬 어휘로
    조립되고(:func:`~lncontextservice.surface.tool_catalog.default_catalog`), 호출은
    :class:`~lncontextservice.surface.store_opening.PendingStore` 를 지나 그때마다
    저장소를 다시 찾는다. 세운 조립을 거두는 자리도 여기다 — 찾은 갈래의
    ``finally`` 와 같은 규율이고, 한 번도 못 세웠으면 거둘 것이 없다.

    ★**화해는 배경으로 간다**: 색인이 아직 없는 **첫** 기동의 채움(실측 104초)이
    ``open`` 안에서 완주하면 그 시간이 통째로 ``initialize`` 앞에 서서 클라이언트가
    악수 마감을 넘긴다. 여기가 그 마감이 있는 유일한 자리라
    배경 꼴을 켜는 자리도 :func:`~lncontextservice.surface.store_opening.open_store` 다
    («배경 보강»). 그 스레드는 화해 뒤에도 살아 유지보수 방아쇠를 두드린다
    (라우팅 판 세우기·재구축).
    """
    # 프로토콜은 stdio 이고 JSON 안에 한글 경로가 선다 — 로캘 코드 페이지의
    # 콘솔(Windows)에서 깨지지 않게 세 스트림을 UTF-8 로 세운다. ``--help`` 와
    # ``--self-check`` 의 출력도 부른 프로세스가 UTF-8 로 읽으므로 그 앞에 선다.
    reconfigure_stdio_utf8()
    arguments = sys.argv[1:] if argv is None else list(argv)
    if "--help" in arguments or "-h" in arguments:
        (help_sink or sys.stdout).write(usage_text())
        return
    if SELF_CHECK_OPTION in arguments:
        raise SystemExit(self_check(arguments, help_sink or sys.stdout, sys.stderr))
    logging.basicConfig(
        stream=sys.stderr,
        level=_log_level(arguments),
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )
    # 자리표는 저장소의 갈림보다 **앞에** 선다 — 저장소가 어디에 있든(없든)
    # 예산 없이 도는 표면은 없고, 그 결손은 저장소 부재에 가려지면 안 된다.
    # 접속처도 같은 자리에서 읽는다(배선이 말했는가만 본다 — 닿는가는 부르는
    # 자리가 실패의 번역으로 답한다).
    settings = settings_from_environment()
    # 검색 설정은 프로필 홈의 search 구역에서 읽는다 — 없는 embed_host와 쓸 수 없는 API 키·CA 번들은 기동에서 크게 멈춘다.
    search_home = profile_home_from_environment()
    required_embed_connection(search_home, process_environment())
    embed_host_of = embed_connection_reader(search_home, process_environment())
    reranker = reranker_following(search_home, process_environment())
    managed_ollama_directory = managed_ollama_directory_if_set(search_home)
    manual_transport = manual_transport_from_environment()
    # 설계자가 사람에게 올리는 법의 전역 층은 이 프로세스의 프로필 홈에 있다.
    global_asking_policy = global_policy_path(profile_home_from_environment())
    # 초안 대면 정책의 전역 층도 같은 프로필 홈에 있다.
    global_confrontation_policy = global_confrontation_policy_path(profile_home_from_environment())
    resolution = discover_store(Path.cwd())
    logger.info("%s", resolution.statement())
    hook_check = hook_wiring_check_here(Path.cwd(), Path.home())
    from lncontextservice.access.direct_owner_client import serve_dynamic_direct_owners, serve_through_owner

    # ★**direct 저장소는 한 소유 프로세스가 연다**: 이 서버는 저장소 파일을 열지 않고, 그 저장소의 소유자
    # 프로세스(없으면 띄운다)에 연결 문맥 하나를 열어 stdio의 줄을 그리로 나른다. 워크트리·세션 여럿이 한 저장소를 같이
    # 쓰는 길이 이것이다 — 저장소의 쓰기는 소유자 하나의 라이터를 지난다.
    if resolution.found():
        database_path, _cache_path = resolution.opened()
        serve_through_owner(_owner_session(database_path), sys.stdin, sys.stdout)
        return
    # 부재 상태 — 문 전량을 기본 사슬 어휘로 광고한다. 이 프로세스는 저장소를 열지 않는다: 도구 호출마다 저장소를 다시
    # 찾고, direct 저장소가 서면 그 소유자로 갈아탄다. 사고 파일은 아직 «옆»이 없다(저장소가 없으므로).
    # Antigravity 앱은 이 자리에 서버 하나를 띄워 모든 대화가 같이 쓴다 — 대화를 밝힌 호출은 훅이 적어 둔 그 대화의
    # 폴더에서 저장소를 찾아 대화마다 다른 문맥으로 그 소유자에게 간다.
    pending = _pending_store(_OwnerBoundPending, resolution, settings, embed_host_of, managed_ollama_directory,
                             global_asking_policy, global_confrontation_policy, reranker)
    absent = McpServer(
        default_catalog(), fault_log=FaultLog(None), pending=pending,
        manual_transport=manual_transport, context_id=uuid.uuid4().hex,
        hook_check=hook_check,
    )
    runtime_root = runtime_home_from_environment_boundary().root()
    try:
        serve_dynamic_direct_owners(absent, _direct_store_here,
                                    lambda message: _resolve_agy_call(message, runtime_root),
                                    _owner_session, sys.stdin, sys.stdout)
    finally:
        pending.stop()


def _pending_store(kind: type, resolution: Any, settings: Any, embed_host_of: Callable[[], Endpoint],
                   managed_ollama_directory: Optional[str], global_asking_policy: Optional[Path],
                   global_confrontation_policy: Optional[Path], reranker: Any) -> PendingStore:
    """The absent store of either opening — one place hands the policy places on."""
    pending: PendingStore = kind(
        settings, embed_host_of, resolution.statement(),
        managed_ollama_directory, absence_reason=resolution.absence_reason,
        global_asking_policy=global_asking_policy,
        global_confrontation_policy=global_confrontation_policy,
        reranker=reranker,
    )
    return pending


class _OwnerBoundPending(PendingStore):
    """부재 상태의 저장소 — **이 프로세스에서 열지 않는다**. 저장소가 서면 소유자로 갈아타는 자리는
    :func:`~lncontextservice.access.direct_owner_client.serve_dynamic_direct_owners` 이고, 그 사이에 선 저장소도 여기서
    열리지 않아 다음 호출이 소유자로 간다."""

    def opened_now(self) -> Optional[OpenedStore]:
        return None


def _direct_store_here() -> Optional[str]:
    """지금 이 자리에서 찾은 저장소의 파일 — 없거나 외부 서비스가 맡은 저장소면 ``None``."""
    resolution = discover_store(Path.cwd())
    if not resolution.found():
        return None
    database_path, _cache_path = resolution.opened()
    return database_path


def _resolve_agy_call(message: Mapping[str, Any], runtime_root: Path) -> "CallResolution":
    """Antigravity 의 도구 호출 하나가 갈 자리 — 그 대화의 저장소, 거절, 또는 ``None``(이 서버가 선 자리의 길).

    호출은 대화 id 만 싣고 폴더는 훅이 실행 영역에 적어 둔다. 훅의 기록이 없거나 열린 폴더가 하나도 없는 대화는, 서버가
    선 자리에 저장소가 있을 때만 ``None`` 이고(그 저장소로 간다) 아니면 각각의 사유로 거절한다. 폴더가 여러 저장소를
    가리키거나 저장소가 없으면, 서버가 선 자리가 아니라 그 폴더의 사유와 조치를 거절로 답한다.
    """
    from lncontextservice.access.direct_owner_client import DynamicRoute

    params = message.get("params")
    metadata = params.get("_meta") if isinstance(params, Mapping) else None
    if not isinstance(metadata, Mapping) or resolve_agy_caller(metadata, lambda: "") is None:
        return None
    conversation_id = str(metadata[AGY_CONVERSATION_META_KEY])
    binding = read_agy_workspace(conversation_id, runtime_root=runtime_root)
    if binding is None:
        logger.warning("conversation %s has no workspace record under %s — the Antigravity hooks write it",
                       conversation_id, runtime_root)
        if _direct_store_here() is not None:
            return None
        unrecorded = unrecorded_workspace(str(Path.cwd()), InstallerLocations.from_runtime().global_command())
        return _agy_refusal(message, conversation_id, unrecorded)
    choice = resolve_workspace_store(binding.cwd, binding.workspace_paths)
    if choice.kind == CHOICE_NO_WORKSPACE:
        if _direct_store_here() is not None:
            return None
        return _agy_refusal(message, conversation_id, no_workspace_folder(str(Path.cwd())))
    if choice.found() and choice.database_path is not None and choice.workspace_cwd is not None:
        return DynamicRoute(conversation_id, choice.database_path, choice.workspace_cwd)
    resolution = choice.resolution
    assert resolution is not None  # every other choice rests on a discovery
    remedy = "" if resolution.repair_first() else _project_command_in(str(choice.workspace_cwd))
    return _agy_refusal(message, conversation_id, resolution, remedy)


def _agy_refusal(message: Mapping[str, Any], conversation_id: str, resolution: StoreResolution,
                 remedy: str = "") -> Dict[str, Any]:
    """한 대화의 호출에 대한 저장소 부재 거절 — JSON-RPC 답 그대로다."""
    logger.warning("conversation %s is refused — %s", conversation_id, resolution.statement())
    refusal = _store_absent_refusal(resolution.statement(), resolution.absence_reason, remedy, say_where=True)
    return _result(message.get("id"), _tool_answer(refusal))


def _owner_session(database_path: str, workspace_cwd: Optional[str] = None) -> "OwnerSession":
    """이 저장소의 소유자에 연결 문맥 하나 — 주소는 실행 영역 아래의 짧은 자리다.

    *workspace_cwd* 는 그 문맥이 일하는 폴더다. 없으면 이 프로세스가 선 자리다.
    """
    from lncontextservice.access.direct_owner_client import OwnerSession
    from lncontextservice.access.direct_owner_service import ContextRequest
    from lncontextservice.access.local_owner_ipc import default_client_transport, default_launcher, endpoint_for
    from lncontextservice.access.runtime_home import runtime_home_from_environment

    environment = process_environment()
    endpoint = endpoint_for(Path(database_path).parent, runtime_home_from_environment(environment).root())
    place = Path.cwd() if workspace_cwd is None else Path(workspace_cwd)
    request = ContextRequest(cwd=str(place))
    return OwnerSession(default_client_transport(endpoint), default_launcher(place), database_path, endpoint,
                        request)


def release_context(assembly: ServiceAssembly, context_id: str) -> None:
    """연결이 끝났다 — 이 문맥의 결속만 거둔다(같은 세션의 다른 연결은 그대로)."""
    from lncontextservice.surface.session_state import SessionStateFile

    database_path = assembly.database_path()
    state = None if database_path is None else SessionStateFile.beside(database_path)
    if state is None:
        return
    try:
        state.release(context_id)
    except Exception as failed:  # noqa: BLE001 — 종료 경계: 조용히 넘기지 않되 막지 않는다.
        logger.warning("context %s could not be released — %s", context_id, failed)


if __name__ == "__main__":
    main()
