"""HookSite — 훅 하나가 **선 자리**: 저장소·도메인·관측 파일·일지.

훅은 MCP 클라이언트가 아니라 단발 프로세스라 서버에게 물어볼 창구가 없다. 그래서
«어느 저장소의 일인가»를 스스로 정해야 하는데, 그 답은 서버가 쓰는 것과 **같은
발견**이어야 한다 — 갈리면 훅이 적은 관측을 서버가 못 보고, 서버가 아는 항목을
훅이 못 읽는다. 그래서 이 자리는 :mod:`~lncontext.store.store_discovery` 를
그대로 **읽어 쓴다**(재구현하지 않는다).

★**캐시 경로를 안 쥔다 — 그것뿐이 서버와 다르다.** 서버는 발견된 디렉터리에서
저장소와 임베딩 캐시를 함께 열지만, 훅은 정의상 임베딩을 안 한다(:mod:`~lncontext.
hooks` — 창을 줄이는 판정에 생성 모델의 좌석이 없다). 그래서 이 자리는 같은 발견의
결과에서 저장소 경로와 도메인 경로만 집어 든다 — **걷는 길은 서버와 완전히 같다.**

★**없는 저장소를 만들지 않는다**: ``sqlite3.connect`` 는 파일이 없으면 만든다.
훅이 그 길로 가면 «저장소가 없는 프로젝트»마다 빈 DB가 생겨, 나중에 서버가 그
빈 자리를 진짜 저장소로 연다. 그래서 파일의 존재를 먼저 보고 없으면 **부재**다.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Callable, FrozenSet, Optional, Sequence, Tuple

from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.observed_paths_file import ObservedPathsFile
from lncontextservice.hooks.reminder_policy import ReminderPolicy, global_policy_path
from lncontextservice.hooks.reminder_state_file import ReminderStateFile
from lncontextservice.hooks.session_lineage import (
    LINEAGE_RECORDED,
    LINEAGE_REFUSED,
    ROLE_CARRYING_REASONS,
    SessionLineageFile,
)
from lncontextservice.hooks.supply_material import SupplyMaterial
from lncontextservice.hooks.supply_request import LOCAL_SOURCE, SupplyRequest, SupplyScope
from lncontextservice.surface.context_stamp import client_context_of
from lncontextservice.surface.session_state import (
    BIND_CONFLICT,
    BIND_UNIDENTIFIED,
    SessionKey,
    SessionStateFile,
    SessionStateUnreadable,
)
from lncontext.store.store_discovery import ABSENT_EXTERNAL_STORE, discover_store
from lncontext.store.unfollowable_entry import read_entry
from lncontext.store.wsl_link_path import follow_wsl_links

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from lncontextservice.access.profile_home import ProfileHome

# 전역 상기 정책 파일의 자리를 답하는 것 — 부를 때 한 번 푼다.
GlobalPolicyLocator = Callable[[], Optional[Path]]


class HookSite:
    """훅이 선 자리 하나 — 저장소가 있을 때만 태어난다.

    ★**세션 키를 로컬까지 보존한다**: 호스트가 준 session_id 와
    그 출처의 이름공간이 이 자리의 것이고, epoch 알림과 결속은 그 키로 저장소 옆
    세션 운용 파일(:class:`~lncontextservice.surface.session_state.SessionStateFile`)에
    간다. 키를 모르는 자리는 알리지도 결속하지도 않는다 — 빈 ID 를 공용 세션으로
    모으지 않는다.
    """

    def __init__(
        self, database_path: str,
        session: Optional[SessionKey] = None,
        global_reminder_policy: Optional[GlobalPolicyLocator] = None,
    ) -> None:
        """*global_reminder_policy* 는 전역 상기 정책 파일의 자리를 답한다 —
        이 자리가 쓰는 프로필 홈의 ``reminder_policy.json``. 없으면 전역 층이 없다:
        프로필 홈을 쓰지 않는 자리(Hermes)가 그렇다. 부를 때 푸는 이유는 프로필 홈 선택이 무거운 import 를 지기 때문이다 —
        상기 정책을 읽지 않는 훅은 그 값을 치르지 않는다."""
        self._database_path = database_path
        self._session = session or SessionKey.unknown()
        self._global_reminder_policy = global_reminder_policy

    # ------------------------------------------------------------------ 발견

    @classmethod
    def beneath(
        cls, cwd: str, session: Optional[SessionKey] = None
    ) -> Optional["HookSite"]:
        """*cwd* 아래의 저장소 — 없으면 ``None``.

        부재는 실패가 아니라 상태다(:mod:`~lncontext.store.store_discovery`
        와 같은 결) — 훅이 저장소 없는 프로젝트에서 도는 것은 정상이고, 그때
        해야 할 일은 «아무것도 안 하고 나가기» 하나다.
        """
        start = Path(cwd) if cwd else Path.cwd()
        if not start.is_dir():
            return None
        resolution = discover_store(start)
        database = resolution.database_path
        if database is None or not Path(database).is_file():
            return None
        return cls(database, session)

    # ------------------------------------------------------------------ 조회

    def session(self) -> SessionKey:
        """이 훅이 선 호스트 세션의 키 — 모르면 unknown."""
        return self._session

    def session_state(self) -> Optional[SessionStateFile]:
        """저장소 옆 세션 운용 파일 — 메모리 저장소면 없다."""
        return SessionStateFile.beside(self._database_path)

    def database_path(self) -> str:
        """열 저장소 — 훅은 **읽기와 관측 파일 append**만 한다."""
        return self._database_path

    def journal(self, hook: str) -> HookJournal:
        return HookJournal.beside(self._database_path, hook)

    def observed_paths(self) -> ObservedPathsFile:
        return ObservedPathsFile.beside(self._database_path)

    def reminder_state(self) -> ReminderStateFile:
        return ReminderStateFile.beside(self._database_path)

    def reminder_policy(self) -> ReminderPolicy:
        """코드 기본 → 전역(있으면) → 지역 세 층의 상기 정책."""
        located = self._global_reminder_policy
        return ReminderPolicy.beside(
            self._database_path, located() if located is not None else None
        )

    def supply(
        self, journal: HookJournal, request: Optional["SupplyRequest"] = None,
    ) -> SupplyMaterial:
        """지도·최근 접근 한 벌 — 조립기 하나가 짓는다(:class:`WarmSupply`).

        *request* 가 이 세션의 범위를 말한다 — 직접 자리의 출처 이름공간은
        이 기계의 로컬 출처다.
        """
        from lncontextservice.hooks.warm_supply import WarmSupply

        return WarmSupply(
            self, journal, LOCAL_SOURCE, session_roles=self._roles_of,
        ).assemble(request)

    def prompt_recall(self, segments: Sequence[str]) -> str:
        """사람의 턴 앞에 넣을 기억 — 저장소 파일을 읽기 전용으로 열어 낱말로만 찾는다.

        임베딩 모델을 부르지 않는다. 이 세션이 쓴 node, 지금 모델 문맥에서 전문을 받은 node, 이 훅이 이미 넣은 node는
        뺀다 — 셋 다 세션 운용 파일에서 읽는다. 넣은 번호를 적지 못하면 로그만 남기고 그 글을 낸다. 그 밖의 실패는
        그대로 올린다 — 부르는 쪽(:func:`~lncontextservice.hooks.prompt_recall.recall_for_prompt`)이 빈 글로 끝낸다.
        """
        from lncontext.body.prompt_recall_scope import recalls_for
        from lncontextservice.hooks.prompt_recall_lexical import lexical_hits
        from lncontextservice.hooks.prompt_recall_query import (
            DEFAULT_MAX_HITS,
            format_prompt_recall_block,
            merge_segment_hits,
        )

        excluded: FrozenSet[int] = frozenset()
        caller = self._session.text() if self._session.is_known() else ""
        state = self.session_state() if caller else None
        if state is not None:
            if not recalls_for(state.recorded_role_ids_for(caller)):
                return ""
            excluded = frozenset(
                (*state.written_nos_for(caller), *state.shown_nos_for(caller), *state.recalled_nos_for(caller)))
        found = lexical_hits(
            self._database_path, segments, limit=DEFAULT_MAX_HITS * len(segments), excluded_nos=excluded)
        hits = merge_segment_hits(found, excluded_nos=excluded, segment_count=len(segments))
        if state is not None and hits:
            nos = [hit.node_no for hit in hits]
            try:
                state.note_recalled_for(caller, nos)
            except (TimeoutError, OSError, SessionStateUnreadable) as failed:
                logger.error("recalled nodes %s could not be noted for %s — %s (a later turn may get them again)",
                             nos, caller, failed)
        return format_prompt_recall_block(hits, segment_count=len(segments))

    def _roles_of(self, scope: SupplyScope) -> Tuple[str, ...]:
        """direct 의 세션 쓰기 집합 — 서버와 함께 쓰는 세션 운용 파일에서 읽는다.

        재공급이 «앞 역할»로 알리는 값이라 표시 없는 옛 칸도 그대로 읽는다.
        """
        state = self.session_state()
        if state is None:
            return ()
        return state.recorded_role_ids_for(scope.session_key().text())

    def supply_request(self, reason: str, boundary_event_id: str = "") -> "SupplyRequest":
        """이 자리의 세션 키로 공급 요청 하나 — 키를 모르면 범위 없는 요청이다."""
        return SupplyRequest.for_session(reason, self._session, boundary_event_id=boundary_event_id)

    def session_lineage(self) -> Optional[SessionLineageFile]:
        """저장소 옆 세션 계보 파일 — 메모리 저장소면 없다."""
        return SessionLineageFile.beside(self._database_path)

    def record_lineage(
        self, previous: SessionKey, boundary_event_id: str, reason: str,
        timeout_seconds: Optional[float] = None,
    ) -> str:
        """검증된 ID 회전 한 간선 — 이 자리의 세션이 새 키, *previous* 가 옛 키."""
        lineage = self.session_lineage()
        if lineage is None or not self._session.is_known() or not previous.is_known():
            return LINEAGE_REFUSED
        outcome = lineage.record(
            SupplyScope(LOCAL_SOURCE, previous.namespace, previous.session_id),
            SupplyScope(LOCAL_SOURCE, self._session.namespace, self._session.session_id),
            boundary_event_id, reason, timeout_seconds=timeout_seconds,
        )
        if outcome.kind == LINEAGE_REFUSED:
            logger.warning(
                "session lineage %s <- %s refused — %s",
                self._session.text(), previous.text(), outcome.reason,
            )
        elif outcome.kind == LINEAGE_RECORDED and reason in ROLE_CARRYING_REASONS:
            self._carry_roles(previous, boundary_event_id)
        return outcome.kind

    def _carry_roles(self, previous: SessionKey, boundary_event_id: str) -> None:
        """압축이 새 session id 를 줬다 — 앞 세션의 역할을 새 세션의 앞 역할로 옮긴다.

        새 문맥은 역할을 다시 선언해야 쓰고(옮긴 칸은 미선언으로 읽힌다), refuse 정책이면 그 역할만 선언할 수 있다.
        옮기지 못하면 크게 남기고 계보는 그대로다 — 그 세션은 앞 역할 없이 선다.
        """
        state = self.session_state()
        if state is None:
            return
        try:
            state.carry_roles(previous.text(), self._session.text(), boundary_event_id)
        except (TimeoutError, OSError, SessionStateUnreadable, ValueError) as failed:
            logger.error(
                "the writing set of %s could not be carried to %s — %s; the new context starts without a previous role",
                previous.text(), self._session.text(), failed,
            )

    def mark_context_epoch(
        self, now: float, source: str, event_id: str = "",
        timeout_seconds: Optional[float] = None,
    ) -> bool:
        """이 세션에 새 모델 문맥이 열렸다고 운용 파일에 적는다 — 적었으면 참.

        옛 전역 표식(``compaction.mark``)은 더 찍지 않는다 — 그 파일은 어느
        세션의 신호도 아니어서 남의 장부까지 비웠다. 세션 키를 모르면 알리지
        않고 거짓을 답한다: 그 사실은 loud 로그로 뜨고, 장부 쪽은 결속 없음으로
        남아 생략 판정에 쓰이지 않는다. *now* 는 옛 인터페이스의 자리다 — epoch
        는 벽시각이 아니라 번호로 비교한다.
        """
        del now
        if not self._session.is_known():
            logger.error(
                "context epoch (source=%s) was not announced — the hook site has no "
                "session key (namespace %r · session %r); the store's ledgers stay "
                "unbound for this session",
                source, self._session.namespace, self._session.session_id,
            )
            return False
        state = self.session_state()
        if state is None:
            return False
        try:
            outcome = state.announce_epoch(
                self._session, source, event_id, timeout_seconds=timeout_seconds
            )
        except Exception as failed:  # noqa: BLE001 — 훅 경계: 실패는 값과 로그로.
            logger.error(
                "context epoch (source=%s) could not be announced for session %s — %s",
                source, self._session.text(), failed,
            )
            return False
        logger.info(
            "context epoch %d for session %s (source=%s · duplicate=%s · bound %d)",
            outcome.seq, self._session.text(), source, outcome.duplicate,
            outcome.bound_contexts,
        )
        return True

    def note_tool_response(
        self, tool_name: str, tool_response: object,
        timeout_seconds: Optional[float] = None,
    ) -> Optional[str]:
        """ln-context 도구의 응답에서 연결 문맥을 읽어 이 세션과 결속한다 — 결과 종류를 답한다.

        직접 stdio 서버가 응답마다 실은 식별자(:mod:`~lncontextservice.surface.context_stamp`)
        가 결속의 유일한 창구다. 결속은 멱등이고 다른 세션에 이미
        결속된 문맥은 충돌로 남는다 — 덮어쓰지 않는다. 결속이 없는 자리는
        ``None`` 이다(도구가 아니거나 식별자가 없다).
        """
        from lncontextservice.hooks.reminder_tools import record_name

        if not record_name(tool_name):
            return None
        context_id = client_context_of(tool_response)
        if not context_id:
            return None
        if not self._session.is_known():
            logger.warning(
                "tool response carries context %s but the hook has no session key "
                "(namespace %r · session %r) — not bound",
                context_id, self._session.namespace, self._session.session_id,
            )
            return BIND_UNIDENTIFIED
        state = self.session_state()
        if state is None:
            return None
        outcome = state.bind(self._session, context_id, timeout_seconds=timeout_seconds)
        if outcome.kind == BIND_CONFLICT:
            logger.warning(
                "context %s is bound to session %s — session %s is not bound to it",
                context_id, outcome.bound_session, self._session.text(),
            )
        return outcome.kind

    def record_call_attribution(
        self, tool_use_id: str, agent: Optional[str],
        timeout_seconds: Optional[float] = None,
    ) -> Optional[str]:
        """ln-context 호출 하나의 호출자를 세션 운용 파일에 적는다 — 적은 호출자 key.

        세션 키를 모르거나 tool_use_id 가 없으면 적지 않고 ``None`` 이다(서버가 그 호출을
        귀속 미확인으로 드러낸다). 도구 입력은 적지 않는다.
        """
        from lncontextservice.surface.call_attribution import caller_key

        if not self._session.is_known() or not tool_use_id:
            logger.warning(
                "call attribution not recorded — session %r · tool use %r",
                self._session.text(), tool_use_id,
            )
            return None
        state = self.session_state()
        if state is None:
            return None
        caller = caller_key(self._session.text(), agent)
        state.record_attribution(tool_use_id, caller, timeout_seconds=timeout_seconds)
        return caller

    def forget_caller(
        self, agent: str, timeout_seconds: Optional[float] = None,
    ) -> bool:
        """서브에이전트가 끝났다 — 그 칸의 쓰기 집합·written_nos·귀속 기록을 지운다."""
        from lncontextservice.surface.call_attribution import caller_key

        if not self._session.is_known() or not agent:
            return False
        state = self.session_state()
        if state is None:
            return False
        return state.forget_caller(
            caller_key(self._session.text(), agent), timeout_seconds=timeout_seconds
        )


def profile_home_policy(home: Optional["ProfileHome"] = None) -> GlobalPolicyLocator:
    """프로필 홈의 전역 상기 정책 자리를 답하는 것.

    *home* 을 주면(시험) 그 홈이다. 안 주면 부를 때 경계가 고른 프로필 홈 —
    :func:`~lncontextservice.surface.server_environment.profile_home_from_environment` 다. 그 모듈은 무거워 부를 때만 문다.
    """

    def located() -> Optional[Path]:
        if home is not None:
            return global_policy_path(home)
        from lncontextservice.surface.server_environment import profile_home_from_environment

        return global_policy_path(profile_home_from_environment())

    return located


def site_from_payload_cwd(
    cwd: str, session_id: str = "", home: Optional["ProfileHome"] = None,
    namespace: str = "", global_reminder_policy: bool = True,
) -> Optional[HookSite]:
    """호스트가 말한 자리에서 저장소를 찾는 문 — 엔트리 셋이 함께 쓴다.

    *namespace* 는 세션 출처(``claude``·``codex``·``hermes``)다 — 세션 키는 그것과
    session_id 의 조합이고, 둘 다 있어야 결속·epoch 가 선다.

    외부 서비스가 맡은 저장소(``connection.json``·``managed_by.json``)는 열지 않는다 — 훅은 서지 않고, 까닭과 조치를
    경고로 남긴다.

    직접 자리는 프로필 홈의 전역 상기 정책 층을 읽는다 — 그 홈은 *home*
    이거나 경계가 고른 것이다. 프로필 홈을 쓰지 않는 무대(Hermes)는
    *global_reminder_policy* 를 거짓으로 넘겨 그 층을 뺀다.
    """
    # 호스트가 말한 자리의 이름 가운데 WSL 링크가 있으면 그 기록을 따라간다.
    start = follow_wsl_links(Path(cwd) if cwd else Path.cwd())
    entered = read_entry(start)
    if entered.unfollowable():
        # 호스트가 말한 자리를 따라갈 수 없다(Windows 에서 본 WSL 링크 등) — 훅은
        # 서지 않되, 왜 서지 않는지는 조용히 묻지 않는다.
        logger.error("hook site: %s cannot be entered (%s)", start, entered.reason)
        return None
    if not start.is_dir():
        return None
    key = SessionKey(namespace, session_id)
    store = discover_store(start)
    if store.absence_reason == ABSENT_EXTERNAL_STORE:
        logger.warning("hook site: %s", store.statement())
        return None
    database = store.database_path
    if database is None or not Path(database).is_file():
        return None
    return HookSite(
        database, key,
        global_reminder_policy=profile_home_policy(home) if global_reminder_policy else None,
    )
