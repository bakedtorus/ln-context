"""SupplyMaterial — 조립기가 한 번에 낸 **재료 한 벌**.

주입물은 둘이다(:mod:`~lncontextservice.hooks`): **열린 잎의 지도**와 **최근 파일 접근
목록**. 그 둘을 한 봉투로 나르는 이유는, 이 재료를 읽는 화행이 둘이기 때문이다 —
``SessionStart`` 는 «지금 여기가 이렇다»를 말하고 ``PreCompact`` 는 «이건 지우지
마라»를 말한다. 재료를 각자 모으면 같은 것을 가리키는 두 문면이 서로 다른 순간의
저장소를 보게 되고, 그 어긋남은 아무 데도 안 적힌다.

★**«완료»를 나르는 칸이 없다.** 지도는 열린 것만 싣는다 — 거짓 확신이 검증을
막기 때문이다(닫혔다고 들은 일은 아무도 다시 안 본다). 그래서 이 봉투에는
«무엇이 남았나»만 있고 «무엇이 끝났나»는 애초에 자리가 없다.

★**경계의 진술을 함께 나른다**: 열린 잎 0건은 침묵이 아니라 진술이다(:class:
`~lncontext.body.todo_report.TodoReport`). 지도가 비었을 때 아무 말도 안 하면
«열린 일이 없다»와 «지도를 못 읽었다»가 같은 얼굴이 된다.

★**최근 접근은 구획 넷이다**: 지도는 저장소 공통이고 최근 접근은
이 세션(current)·검증된 ID 회전의 선행 세션(predecessor)·같은 저장소의 다른
세션(other)·귀속을 증명할 수 없는 옛 줄(legacy)로 나뉜다. 구획마다 상태(ok·empty·
partial·unavailable·unscoped·unsupported)와 선택·생략 건수를 따로 든다 — 다른
세션의 관측을 현재 이력처럼 대체하지 않는다.

★**옛 로그 백업의 고지를 함께 나른다**: 저장소의 로그 폴더에 옛 형식
로그의 백업 디렉터리 ``<이름>.legacy-<시각>/`` 가 있는 동안, 봉투는 디렉터리마다 이름과
바이트 수를 든다(:class:`LegacyLogBackupEntry`). 저장된 상태가 아니라 조립하는 순간의
디렉터리 존재에서 계산된다 — 사람이 지우면 다음 공급에서 사라진다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Tuple

from lncontextservice.hooks.observed_path import ObservedPath
from lncontextservice.hooks.supply_request import SCHEMA_VERSION, SupplyScope

SECTION_CURRENT = "current"
SECTION_PREDECESSOR = "predecessor"
SECTION_OTHER = "other"
SECTION_LEGACY = "legacy"
SECTIONS = (SECTION_CURRENT, SECTION_PREDECESSOR, SECTION_OTHER, SECTION_LEGACY)

STATUS_OK = "ok"
STATUS_EMPTY = "empty"
STATUS_PARTIAL = "partial"
STATUS_UNAVAILABLE = "unavailable"
STATUS_UNSCOPED = "unscoped"
STATUS_UNSUPPORTED = "unsupported"
# 출력이 필요한 상태 — 재료 없이 이 상태만 있어도 침묵하지 않는다.
LOUD_STATUSES = frozenset({STATUS_PARTIAL, STATUS_UNAVAILABLE, STATUS_UNSCOPED, STATUS_UNSUPPORTED})


@dataclass(frozen=True)
class ScopedObservations:
    """한 범위의 관측 묶음 — 범위(legacy 는 ``None``·원 세션 문자열만)와 그 관측들."""

    scope: SupplyScope | None
    session_label: str
    observed: Tuple[ObservedPath, ...]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "scope": None if self.scope is None else self.scope.as_dict(),
            "session_label": self.session_label,
            "observed": [one.as_dict() for one in self.observed],
        }

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "ScopedObservations":
        raw_scope = document.get("scope")
        scope = SupplyScope.from_dict(raw_scope) if isinstance(raw_scope, Mapping) else None
        observed: List[ObservedPath] = []
        for one in document.get("observed") or ():
            if isinstance(one, Mapping):
                try:
                    observed.append(ObservedPath.from_dict(one))
                except ValueError:
                    continue
        return cls(
            scope if scope is not None and scope.is_known() else None,
            str(document.get("session_label", "") or ""),
            tuple(observed),
        )


@dataclass(frozen=True)
class RecentSection:
    """구획 하나 — 이름·상태·범위별 관측·선택 수·생략 수."""

    kind: str
    status: str = STATUS_EMPTY
    groups: Tuple[ScopedObservations, ...] = ()
    selected: int = 0
    omitted: int = 0
    detail: str = ""

    def observed(self) -> Tuple[ObservedPath, ...]:
        return tuple(one for group in self.groups for one in group.observed)

    def is_loud(self) -> bool:
        return self.status in LOUD_STATUSES

    def has_observations(self) -> bool:
        return any(group.observed for group in self.groups)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "status": self.status,
            "groups": [group.as_dict() for group in self.groups],
            "selected": self.selected,
            "omitted": self.omitted,
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "RecentSection":
        groups = tuple(
            ScopedObservations.from_dict(one)
            for one in (document.get("groups") or ()) if isinstance(one, Mapping)
        )
        return cls(
            str(document.get("kind", "") or ""),
            str(document.get("status", STATUS_EMPTY) or STATUS_EMPTY),
            groups,
            int(document.get("selected", 0) or 0),
            int(document.get("omitted", 0) or 0),
            str(document.get("detail", "") or ""),
        )


@dataclass(frozen=True)
class LegacyLogBackupEntry:
    """옛 로그 백업 디렉터리 하나 — 이름과 안쪽 파일의 바이트 수."""

    directory: str
    size_bytes: int

    def as_dict(self) -> Dict[str, Any]:
        return {"directory": self.directory, "size_bytes": self.size_bytes}

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "LegacyLogBackupEntry":
        return cls(
            str(document.get("directory", "") or ""),
            int(document.get("size_bytes", 0) or 0),
        )


@dataclass(frozen=True)
class SupplyMaterial:
    """열린 잎의 지도 + 최근 파일 접근 구획들 + 못 실은 것의 고지."""

    open_work: str = ""
    boundary: str = ""
    sections: Tuple[RecentSection, ...] = ()
    notes: Tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""
    applied_scope: SupplyScope | None = None
    legacy_log_backups: Tuple[LegacyLogBackupEntry, ...] = ()
    # 공급받는 세션의 쓰기 집합 한 줄 — 데이터이지 지시가 아니다.
    role_line: str = ""
    # 새 세션 첫 공급의 밀린 일 절 — startup에만 서고, 대기가 없으면 빈다.
    waiting_work: str = ""
    # 다른 프로젝트와의 답하지 않은 대화 절 — 좌표·thread_id·상대의 마지막 차례만 싣는다.
    unanswered_messages: str = ""
    # 컴팩션 뒤 재공급의 주된 사슬 절 — compact 공급에만 서고, 사슬을 못 읽었으면 빈다.
    main_work_chain: str = ""

    @classmethod
    def with_recent(
        cls, open_work: str = "", boundary: str = "",
        recent: Tuple[ObservedPath, ...] = (), notes: Tuple[str, ...] = (),
    ) -> "SupplyMaterial":
        """범위 없는 옛 꼴의 재료 — 관측 전량을 current 로 든다(시험·옛 호출자용)."""
        section = RecentSection(
            SECTION_CURRENT,
            STATUS_OK if recent else STATUS_EMPTY,
            (ScopedObservations(None, "", tuple(recent)),) if recent else (),
            selected=len(recent),
        )
        return cls(open_work, boundary, (section,), tuple(notes))

    def section(self, kind: str) -> RecentSection:
        for one in self.sections:
            if one.kind == kind:
                return one
        return RecentSection(kind)

    @property
    def recent(self) -> Tuple[ObservedPath, ...]:
        """모든 구획의 관측을 차례로 — 옛 호출자와 wire 호환의 평면 열."""
        return tuple(one for section in self.sections for one in section.observed())

    def has_open_work(self) -> bool:
        """지도에 실린 절이 있는가 — 예산이 아니라 **있는 것**을 묻는다."""
        return bool(self.open_work.strip())

    def has_recent(self) -> bool:
        return any(section.has_observations() for section in self.sections)

    def has_loud_status(self) -> bool:
        return any(section.is_loud() for section in self.sections)

    def as_wire(self) -> Dict[str, Any]:
        """서버의 답 — 범위 확인 응답: 판 번호·적용 범위·이유·구획·지도·고지."""
        return {
            "schema_version": SCHEMA_VERSION,
            "reason": self.reason,
            "applied_scope": None if self.applied_scope is None else self.applied_scope.as_dict(),
            "open_work": self.open_work,
            "boundary": self.boundary,
            "sections": [one.as_dict() for one in self.sections],
            "notes": list(self.notes),
            "legacy_log_backups": [one.as_dict() for one in self.legacy_log_backups],
            "role_line": self.role_line,
            "waiting_work": self.waiting_work,
            "unanswered_messages": self.unanswered_messages,
            "main_work_chain": self.main_work_chain,
        }

    @classmethod
    def from_wire(cls, answer: Mapping[str, Any]) -> "SupplyMaterial":
        """새 서버의 답 → 재료. 옛 서버(범위 없음)의 답은 부르는 쪽이 먼저 가른다."""
        raw_scope = answer.get("applied_scope")
        scope = SupplyScope.from_dict(raw_scope) if isinstance(raw_scope, Mapping) else None
        return cls(
            open_work=str(answer.get("open_work", "") or ""),
            boundary=str(answer.get("boundary", "") or ""),
            sections=tuple(
                RecentSection.from_dict(one)
                for one in (answer.get("sections") or ()) if isinstance(one, Mapping)
            ),
            notes=tuple(str(one) for one in (answer.get("notes") or ())),
            reason=str(answer.get("reason", "") or ""),
            applied_scope=scope if scope is not None and scope.is_known() else None,
            legacy_log_backups=tuple(
                LegacyLogBackupEntry.from_dict(one)
                for one in (answer.get("legacy_log_backups") or ())
                if isinstance(one, Mapping) and one.get("directory")
            ),
            role_line=str(answer.get("role_line", "") or ""),
            # 옛 서버의 답에는 이 칸이 없다 — 절이 없는 공급과 같다.
            waiting_work=str(answer.get("waiting_work", "") or ""),
            # 옛 서버의 답에는 이 칸이 없다 — 절이 없는 공급과 같다.
            unanswered_messages=str(answer.get("unanswered_messages", "") or ""),
            # 옛 서버의 답에는 이 칸이 없다 — 절이 없는 공급과 같다.
            main_work_chain=str(answer.get("main_work_chain", "") or ""),
        )

    def is_empty(self) -> bool:
        """실을 것이 아무것도 없는가 — 그러면 화행은 침묵한다.

        경계의 진술만 남은 경우(열린 잎 0건)도 비어 있다고 본다: «남은 일이
        0건»은 주입할 압박이 없다는 뜻이고, 그 사실을 매 세션 첫머리에 다시
        말하는 것은 잡음이다. 그 진술의 자리는 지도를 **물었을 때**다. 그러나
        고지나 크게 말해야 할 구획 상태가 있으면 재료가 없어도 침묵하지 않는다
        — 실패 고지만 있는 봉투가 사라지면 그 실패는 아무 데도 안 적힌다.
        옛 로그 백업의 고지도 같다 — 디렉터리가 있는 동안 알린다.
        """
        return (
            not self.has_open_work()
            and not self.main_work_chain.strip()
            and not self.waiting_work.strip()
            and not self.unanswered_messages.strip()
            and not self.has_recent()
            and not self.notes
            and not self.has_loud_status()
            and not self.legacy_log_backups
        )


__all__ = [
    "LOUD_STATUSES",
    "LegacyLogBackupEntry",
    "RecentSection",
    "SECTIONS",
    "SECTION_CURRENT",
    "SECTION_LEGACY",
    "SECTION_OTHER",
    "SECTION_PREDECESSOR",
    "STATUS_EMPTY",
    "STATUS_OK",
    "STATUS_PARTIAL",
    "STATUS_UNAVAILABLE",
    "STATUS_UNSCOPED",
    "STATUS_UNSUPPORTED",
    "ScopedObservations",
    "SupplyMaterial",
]
