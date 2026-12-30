"""WarmSupply — 주입물의 **조립기 하나** (세션 연속 공급의 골격).

트리거는 여럿이고 조립기는 하나다: 첫 warm-up(``SessionStart`` source=startup)과
컴팩션 후 재공급(source=compact·clear)과 압축 직전의 보존 지시(``PreCompact``)가
**같은 이 자리**를 부른다. 트리거마다 재료를 따로 모으면 같은 것을 가리키는 문면
셋이 서로 다른 순간의 저장소를 보게 되고, 모델은 그 셋을 다른 것으로 읽는다.

하는 일은 둘뿐이다:

1. **열린 일의 지도** — :class:`~lncontext.body.todo_map.TodoMap` 한 판. 그래프
   계산이라 임베딩이 필요 없다. 기점 인자 없이 **최근 쓰기**에서 선다:
   새 세션의 첫 공급(startup·clear)은 ``recent_written_nos`` 를 주지
   않아 저장소 전체의 쓰기를 쓰고, compaction 뒤 재공급(compact)은 그 세션이 쓴
   node 를 준다. 그 목록은 판 열이 답한다 — 아래 주된 사슬과 같은
   읽기이고, 서버 메모리나 운용 파일이 아니므로 재기동 뒤에도 같다. 쓴 것이 없으면
   저장소 전체로 공급하고 그 사실을 일지에 남긴다.
1a. **주된 사슬** — compaction 뒤 재공급만 세션의 주된 사슬을
   :func:`~lncontextservice.hooks.main_work_chain.choose_main_work_chain` 으로 고르고(인계 글과
   같은 고르기), 그 요지 경로와 «도구로 전문을 읽어라» 한 줄을 절로 싣는다. 못 읽으면 절이
   없고 고지가 선다 — 나머지 절은 그대로 간다.
2. **최근 파일 접근 목록** — 관측 파일의 **세션별** 최근 접근:
   요청(:class:`~lncontextservice.hooks.supply_request.SupplyRequest`)의 범위로 이
   세션을 먼저 고르고, 검증된 선행 세션·같은 저장소의 다른 세션·귀속 미확인의
   옛 줄은 남는 자리에서만 구획을 나눠 싣는다. 요청이 없으면(옛 호출자·범위
   없는 자리) 지도와 «범위 미확인» 고지만 공급한다.

곁에 하나를 더 든다: **옛 로그 백업 디렉터리**. 슬롯 블록 로그가 옛 형식
파일을 옮겨 둔 ``<이름>.legacy-<시각>/`` 를 저장소 디렉터리(훅 일지·사고 열의 자리)와,
이 조립기를 세운 자리가 준 로그 폴더에서만 찾는다. ``listdir`` 과 안쪽 파일의 ``stat`` 뿐이고, 저장된 상태가 아니라
디렉터리의 존재에서 계산된다.

★**임베더도 네트워크도 안 문다.** :meth:`~lncontextservice.surface.service_assembly.
ServiceAssembly.open` 은 표면 전량을 세우느라 임베더를 요구하는데(그 자리는
검색이 있으므로 옳다), 지도에는 검색이 없다. 그래서 이 조립기는 그 문을 안 쓰고
하위 부품을 직접 세운다 — :func:`~lncontext.body.body_assembly.
attach_body_context` 로 **조회 전용 연결** 하나를 열고 거기에 지도를 얹는다.
훅이 임베딩 서버를 기다리면 그 대기가 세션 시작에 그대로 얹히고, 서버가 죽어
있으면 주입이 통째로 사라진다(그리고 그 사라짐은 조용하다).

★**스키마를 세우지 않는다**: ``attach_`` 문을 쓰는 두 번째 이유다. 훅은 읽는
자리라 DDL을 칠 자격이 없고, 쳤다가는 라이터(서버)와 쓰기 잠금을 다툰다.

★**한 절이 깨져도 나머지는 간다**: 지도와 목록은 서로 다른 저장(DB ⊥ 파일)에서
오므로 함께 죽을 이유가 없다. 한쪽의 실패는 그 절만 비우고 **고지로 올라온다**
(:class:`~lncontextservice.hooks.supply_material.SupplyMaterial` 의 ``notes``) — 조용히
반쪽만 실려 나가면 «주입이 왜 짧지»가 아무 데도 안 적힌다.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from lncontext.body.body_assembly import attach_body_context
from lncontext.body.body_context import BodyContext
from lncontext.body.todo_map import TodoMap
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.hooks.main_chain_section import main_chain_section
from lncontextservice.hooks.main_work_chain import MainWorkChain, choose_main_work_chain
from lncontextservice.hooks.recent_selection import RECENT_PATH_LIMIT, select_recent
from lncontextservice.hooks.session_lineage import Lineage, SessionLineageUnreadable
from lncontextservice.hooks.supply_material import (
    SECTION_CURRENT,
    SECTION_LEGACY,
    SECTION_OTHER,
    SECTION_PREDECESSOR,
    STATUS_UNAVAILABLE,
    STATUS_UNSCOPED,
    LegacyLogBackupEntry,
    RecentSection,
    SupplyMaterial,
)
from lncontextservice.hooks.supply_request import (
    LOCAL_SOURCE,
    REASON_COMPACT,
    REASON_STARTUP,
    SupplyRequest,
    SupplyScope,
)
from lncontextservice.hooks.unanswered_messages_section import unanswered_messages_section
from lncontextservice.hooks.waiting_work_section import waiting_work_section
from lncontextservice.surface.other_project import default_registry_directory
from lncontext.interface_text import text
from lncontextservice.operational_space.legacy_log_backup import backups_in
from lncontextservice.surface.surface_settings import TODO_MAP_MAX_CHARS

# 지도의 글자 예산 — **표면과 같은 상수 하나**를 쓴다. 값이 두 벌이면 «도구로
# 본 지도»와 «주입된 지도»의 절단 자리가 갈린다. 사본을 두지 않는다.
OPEN_WORK_MAX_CHARS = TODO_MAP_MAX_CHARS

logger = logging.getLogger(__name__)

# 범위 하나 → 그 세션(메인 key)의 쓰기 집합. 빈 꼴은 미정이다.
SessionRolesLookup = Callable[[SupplyScope], Sequence[str]]

__all__ = [
    "OPEN_WORK_MAX_CHARS",
    "RECENT_PATH_LIMIT",
    "SessionRolesLookup",
    "WarmSupply",
    "role_line",
    "standing_role_names",
]


def role_line(previous: Sequence[str]) -> str:
    """The supply's role line — unset, and after compaction which roles this session held.

    A new model context declares its roles again; the line names the previous ones (*previous* are names) so the agent
    declares the same role it was in. Every host's resupply builds the line here, Hermes's compression supply included.
    """
    return text(
        "hook.supply.roles",
        value=(
            text("hook.supply.roles_redeclare", previous=", ".join(previous)) if previous
            else text("hook.supply.roles_unset")
        ),
    )


def standing_role_names(database_path: str, role_ids: Sequence[str]) -> Tuple[str, ...]:
    """적힌 역할들의 지금 이름 — 판에서 사라진 역할은 빠지고, 남은 것이 없으면 빈 꼴이다."""
    if not role_ids:
        return ()
    ctx = attach_body_context(database_path)
    try:
        table = ctx.process_definition().roles()
        return tuple(table.name_of(one) for one in table.canonical(role_ids))
    finally:
        ctx.rollback()
        ctx.close()


class WarmSupply:
    """저장소 하나 → 주입 재료 한 벌. **읽기만 한다.**"""

    def __init__(
        self, site: HookSite, journal: HookJournal, source_namespace: str = LOCAL_SOURCE,
        log_directories: Sequence[Path] = (),
        session_roles: Optional[SessionRolesLookup] = None,
    ) -> None:
        """*log_directories* 는 저장소 디렉터리 밖의 로그 폴더다."""
        self._site = site
        self._journal = journal
        self._source = source_namespace
        self._log_directories = tuple(Path(one) for one in log_directories)
        self._session_roles = session_roles

    def assemble(self, request: Optional[SupplyRequest] = None) -> SupplyMaterial:
        """지도와 목록을 모은다 — 한쪽이 깨져도 나머지는 실린다.

        *request* 가 범위를 가지면 그 세션의 최근 접근을 먼저 고르고, 없거나 범위가
        없으면 «범위 미확인» 구획만 선다. 출처 이름공간은 요청자가 아니라
        이 조립기를 세운 자리가 정한다.
        """
        notes: List[str] = []
        scope = request.scope(self._source) if request is not None and request.is_scoped() else None
        chosen, main_work_chain = self._main_chain(request, scope, notes)
        written = self._written_for(request, scope, chosen)
        writing = self._writing_for(request, scope, notes)
        open_work, boundary = self._open_work(notes, written, writing)
        waiting_work = (
            self._waiting_work(notes, writing)
            if request is not None and request.reason == REASON_STARTUP
            else ""
        )
        unanswered = self._unanswered_messages(notes)
        sections = self._recent(notes, scope)
        backups = self._legacy_backups(notes)
        self._journal.note(
            "supply assembled — reason=%s scope=%s %s" % (
                request.reason if request is not None else "(none)",
                scope.text() if scope is not None else "(unscoped)",
                " ".join(
                    f"{one.kind}:{one.status}/{one.selected}+{one.omitted}" for one in sections
                ),
            )
        )
        return SupplyMaterial(
            open_work=open_work,
            boundary=boundary,
            sections=sections,
            notes=tuple(notes),
            reason=request.reason if request is not None else "",
            applied_scope=scope,
            legacy_log_backups=backups,
            # After compaction the roles are declared again: the map keeps the previous roles'
            # work, and the line says no role is declared and which ones it was.
            role_line=self._role_line(notes, writing),
            waiting_work=waiting_work,
            unanswered_messages=unanswered,
            main_work_chain=main_work_chain,
        )

    def _unanswered_messages(self, notes: List[str]) -> str:
        """다른 프로젝트와의 답하지 않은 대화 절 — 못 읽으면 빈 절 + 고지."""
        ctx: Optional[BodyContext] = None
        try:
            ctx = attach_body_context(self._site.database_path())
            return unanswered_messages_section(
                ctx.store_identity().store_id, ctx.project_messages(), default_registry_directory()
            )
        except Exception as unreadable:  # noqa: BLE001 — 지도와 같은 자리다.
            self._journal.failure("the unanswered conversations could not be read", unreadable)
            logger.error("the unanswered conversations could not be read — %s", unreadable)
            notes.append(
                text("hook.warm_supply.unanswered_unreadable", error=str(unreadable))
            )
            return ""
        finally:
            self._rolled_back(ctx)

    # ------------------------------------------------------------------ 옛 로그 백업

    def _legacy_backups(self, notes: List[str]) -> Tuple[LegacyLogBackupEntry, ...]:
        """로그 폴더의 옛 로그 백업 디렉터리 — 못 재면 빈 답 + 고지."""
        directories: List[Path] = []
        database = self._site.database_path()
        if database and not database.startswith(":"):
            directories.append(Path(database).resolve().parent)
        directories.extend(self._log_directories)
        try:
            found = backups_in(directories)
        except OSError as unreadable:
            self._journal.failure(
                "the legacy log backup directories could not be measured", unreadable
            )
            notes.append(
                text("hook.warm_supply.legacy_backups_unreadable", error=str(unreadable))
            )
            return ()
        if found:
            self._journal.note(
                "legacy log backups announced — "
                + ", ".join(f"{one.path} ({one.size_bytes} bytes)" for one in found)
            )
        return tuple(LegacyLogBackupEntry(one.name(), one.size_bytes) for one in found)

    # ------------------------------------------------------------------ 지도

    def _main_chain(
        self, request: Optional[SupplyRequest], scope: Optional[SupplyScope], notes: List[str],
    ) -> Tuple[Optional[MainWorkChain], str]:
        """compaction 뒤 재공급의 주된 사슬과 그 절 — 다른 공급은 고르지 않는다.

        고르기는 판 열에서 그 세션 key 의 쓴 node 를 읽는다 — 인계 글과 역할 조회가 받는 key 와 같다.
        못 읽으면 사슬도 절도 없고, 일지 failure·error 로그·고지가 선다. 지도와 다른 절은 그대로 간다.
        """
        reason = request.reason if request is not None else ""
        if reason != REASON_COMPACT or scope is None:
            return None, ""
        ctx: Optional[BodyContext] = None
        try:
            ctx = attach_body_context(self._site.database_path())
            chosen = choose_main_work_chain(ctx, (scope.session_key().text(),))
            section = main_chain_section(ctx, chosen)
        except Exception as unreadable:  # noqa: BLE001 — 지도와 같은 자리다.
            self._journal.failure(f"the main work chain of {scope.text()} could not be read", unreadable)
            logger.error("the main work chain of %s could not be read — %s", scope.text(), unreadable)
            notes.append(text("hook.warm_supply.main_chain_unreadable", error=str(unreadable)))
            return None, ""
        finally:
            self._rolled_back(ctx)
        self._journal.note(
            f"main work chain — concept {chosen.main_concept_no}, end {chosen.chain_end_no}, "
            f"tool node_nos {list(chosen.tool_node_nos())}, written {len(chosen.written_nos)}"
        )
        return chosen, section

    def _written_for(
        self, request: Optional[SupplyRequest], scope: Optional[SupplyScope],
        chosen: Optional[MainWorkChain],
    ) -> Optional[Sequence[int]]:
        """지도에 줄 ``recent_written_nos`` — compaction 뒤 재공급에서만 세션이 쓴 node 다.

        새 세션의 첫 공급(startup·clear)은 ``None`` 이라 저장소 전체의 쓰기로 선다.
        재공급의 목록은 주된 사슬을 고른 판 열의 읽기다 — 쓴 것이 없거나
        못 읽었으면 그 사유를 남기고 역시 ``None`` 이다.
        """
        reason = request.reason if request is not None else ""
        if reason != REASON_COMPACT:
            return None
        if scope is None:
            self._report_store_wide(
                "the resupply after compaction has no session scope"
            )
            return None
        if chosen is None:
            self._report_store_wide(
                f"the written nodes of {scope.text()} could not be read"
            )
            return None
        if not chosen.written_nos:
            # 쓴 것이 없는 세션은 정상 상태다 — 일지에만 남긴다.
            self._journal.note("resupply map uses the store's writes — this session has no writes in the store")
            return None
        self._journal.note(
            f"resupply map from the written nodes of {scope.text()} "
            f"({len(chosen.written_nos)} in the store)"
        )
        return chosen.written_nos

    def _writing_for(
        self, request: Optional[SupplyRequest], scope: Optional[SupplyScope],
        notes: List[str],
    ) -> Tuple[str, ...]:
        """공급할 역할 — compaction 뒤면 그 세션(메인 key)의 것, 아니면 미정.

        처음 세션과 /clear 뒤는 새 session_id 라 칸이 비어 있다. 재공급인데
        조회가 없거나 실패하면 미정으로 싣되 그 사유를 일지·로그·고지로 남긴다.
        """
        reason = request.reason if request is not None else ""
        if reason != REASON_COMPACT or scope is None:
            return ()
        if self._session_roles is None:
            self._journal.note(
                f"resupply has no role lookup for {scope.text()} — sent as unset"
            )
            return ()
        try:
            return tuple(self._session_roles(scope))
        except Exception as unreadable:  # noqa: BLE001 — 공급은 미정으로 가고 드러낸다.
            self._journal.failure(
                f"the roles of {scope.text()} could not be read — sent as unset",
                unreadable,
            )
            logger.error(
                "roles of %s unreadable — %s; the resupply says unset",
                scope.text(), unreadable,
            )
            notes.append(
                text("hook.warm_supply.roles_unreadable", error=str(unreadable))
            )
            return ()

    def _report_store_wide(self, why: str) -> None:
        """재공급이 세션 목록 없이 저장소 전체로 가는 사유 — 일지와 로그 둘 다."""
        self._journal.note(f"resupply map uses the store's writes — {why}")
        logger.warning("resupply map uses the store's writes — %s", why)

    def _open_work(
        self, notes: List[str], written: Optional[Sequence[int]] = None,
        writing: Sequence[str] = (),
    ) -> Tuple[str, str]:
        """열린 일의 지도 한 판(본문·경계의 진술) — 못 읽으면 빈 쌍 + 고지."""
        ctx: Optional[BodyContext] = None
        try:
            ctx = attach_body_context(self._site.database_path())
            report = TodoMap(ctx).build(
                OPEN_WORK_MAX_CHARS, recent_written_nos=written,
                roles=ctx.process_definition().roles().role_set(writing),
            )
            for notice in report.notices():
                notes.append(text("hook.warm_supply.map_budget", notice=notice))
            return report.text(), report.boundary_statement()
        except Exception as unreadable:  # noqa: BLE001 — 도크의 그 자리다.
            self._journal.failure(
                "the map of open leaves could not be read", unreadable
            )
            notes.append(
                text(
                    "hook.warm_supply.map_unreadable", error=str(unreadable)
                )
            )
            return "", ""
        finally:
            self._rolled_back(ctx)

    def _role_line(self, notes: List[str], writing: Sequence[str]) -> str:
        """앞 역할의 줄 — 적힌 식별자를 지금 이름으로 적는다. 못 읽으면 미선언의 줄 + 고지."""
        try:
            return role_line(standing_role_names(self._site.database_path(), writing))
        except Exception as unreadable:  # noqa: BLE001 — 지도와 같은 자리다.
            self._journal.failure("the names of the previous roles could not be read", unreadable)
            logger.error("the names of the previous roles could not be read — %s", unreadable)
            notes.append(text("hook.warm_supply.roles_unreadable", error=str(unreadable)))
            return role_line(())

    def _waiting_work(self, notes: List[str], writing: Sequence[str]) -> str:
        """새 세션 첫 공급의 밀린 일 절 — 못 읽으면 빈 절 + 고지."""
        ctx: Optional[BodyContext] = None
        try:
            ctx = attach_body_context(self._site.database_path())
            return waiting_work_section(ctx, ctx.process_definition().roles().role_set(writing), OPEN_WORK_MAX_CHARS)
        except Exception as unreadable:  # noqa: BLE001 — 지도와 같은 자리다.
            self._journal.failure("the work that waits could not be read", unreadable)
            logger.error("the work that waits could not be read — %s", unreadable)
            notes.append(
                text("hook.warm_supply.waiting_work_unreadable", error=str(unreadable))
            )
            return ""
        finally:
            self._rolled_back(ctx)

    @staticmethod
    def _rolled_back(ctx: Optional[BodyContext]) -> None:
        """읽기만 했어도 되돌린다 — 열린 트랜잭션을 쥔 채 나가지 않는다.

        sqlite는 ``SELECT`` 로도 읽기 트랜잭션을 열 수 있고, 그것을 쥔 채 프로세스가
        끝나기를 기다리면 그 사이 라이터(서버)가 WAL을 못 접는다. 훅은 단발이라
        곧 죽지만, «곧»에 기대는 것과 닫고 나가는 것은 다르다.
        """
        if ctx is None:
            return
        ctx.rollback()

    # ------------------------------------------------------------------ 목록

    def _recent(
        self, notes: List[str], scope: Optional[SupplyScope]
    ) -> Tuple[RecentSection, ...]:
        """최근 파일 접근 구획들 — 스냅샷 하나에서 세션 우선으로 고른다. 접을 만하면 접는다."""
        try:
            observed = self._site.observed_paths()
            snapshot = observed.snapshot()
            if snapshot.damaged:
                message = text(
                    "hook.warm_supply.damaged_lines", count=snapshot.damaged
                )
                self._journal.note(message)
                notes.append(message)
            lineage = self._lineage(scope, notes)
            sections = select_recent(snapshot, scope, lineage)
            folded = observed.compact_if_large()
            if folded is not None:
                self._journal.note(folded)
            return sections
        except Exception as unreadable:  # noqa: BLE001 — 도크의 그 자리다.
            self._journal.failure(
                "the recent file-access list could not be read", unreadable
            )
            notes.append(
                text(
                    "hook.warm_supply.recent_unreadable",
                    error=str(unreadable),
                )
            )
            status = STATUS_UNAVAILABLE if scope is not None else STATUS_UNSCOPED
            return (
                RecentSection(SECTION_CURRENT, status, detail=str(unreadable)),
                RecentSection(SECTION_PREDECESSOR, STATUS_UNAVAILABLE),
                RecentSection(SECTION_OTHER, STATUS_UNAVAILABLE),
                RecentSection(SECTION_LEGACY, STATUS_UNAVAILABLE),
            )

    def _lineage(self, scope: Optional[SupplyScope], notes: List[str]) -> Optional[Lineage]:
        """검증된 ID 회전의 선행 키들 — 계보 파일이 없거나 못 읽으면 인계 없음(고지)."""
        if scope is None:
            return None
        lineage_file = self._site.session_lineage()
        if lineage_file is None:
            return None
        try:
            return lineage_file.lineage_of(scope)
        except SessionLineageUnreadable as broken:
            self._journal.failure("the session lineage could not be read", broken)
            notes.append(text("hook.warm_supply.lineage_unreadable", error=str(broken)))
            return None
