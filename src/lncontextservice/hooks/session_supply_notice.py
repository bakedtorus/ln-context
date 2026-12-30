"""SessionSupplyNotice — ``SessionStart`` 가 세션에 넣는 **주입 문면**.

화행은 **정보**다: *"지금 이 저장소는 이렇게 서 있다."* 자매인 :class:
`~lncontextservice.hooks.preservation_notice.PreservationNotice` 는 같은 재료로 **지시**를
말한다(«이건 지우지 마라») — 재료가 같고 화행이 다르므로 문면도 둘이다.

★**좌표 데이터이지 도구 매뉴얼이 아니다**: 공용 문면은 이번 턴의 지시가 아니라
좌표라는 경계만 말한다. 도구를 언제·어떻게 쓰는지는 각 호스트의 설명서가 진다.
여기에 호출 명령을 보태면 «힌트»라는 머리와 «물어라»라는 꼬리가 충돌하고,
행위자는 사용자의 물음 대신 지도를 수행하기 시작한다.

★**done/완료를 싣지 않는다**: 지도는 열린 것만 나른다(:class:`~lncontextservice.hooks.
supply_material.SupplyMaterial`). 거짓 확신이 검증을 막기 때문이다 — 닫혔다고
들은 일은 아무도 다시 안 본다. 그래서 이 문면에는 «끝난 것» 절이 없고, 열린 것의
압박이 내려가는 길이 하나뿐임을 **말로** 못박는다(반성 매듭).

★**실을 것이 없으면 침묵한다**: 재료가 비었는데 머리글만 내면, 세션마다 «아무것도
없다»가 한 덩이씩 쌓인다. 그 자리는 도구로 물었을 때다.

★**최근 파일 목록은 구획 넷 · 행위별 절로 선다**: 이 세션 →
검증된 선행 세션 → 같은 저장소의 다른 세션 → 귀속 미확인의 옛 줄. 글자 예산
(:data:`~lncontextservice.surface.surface_settings.RECENT_ACCESS_MAX_CHARS`)은 넷이
나눠 쓰되 이 세션의 렌더를 먼저 끝낸 뒤 남는 글자만 다음 구획에 준다 — 다른
세션의 read 가 이 세션의 write 보다 먼저 예산을 차지하지 않는다. 행위별 묶기는
구획 안에서만 하고 값은 절 이름이 한 번 진다. **절 이름은 저장 값
그대로**라 값이 늘어도 문면 키가 안 늘고 저장과 표시가 갈리지 않는다. 묶기 자체는
:func:`~lncontextservice.hooks.observed_path.grouped_by_operation` 이 한다 — 절의 차례를
정하는 권위가 그 모듈에 있기 때문이다. 머리글·경로 접두사 선언·생략 고지까지
예산에 넣고, 한 줄도 못 싣는 예산에서는 생략 사실을 우선한다. 다른 세션은 참고
관측, legacy 는 출처 미확인으로 문면이 말하며 읽기 후보를 읽음으로 올리지 않는다.

★**옛 로그 백업은 끝에 디렉터리마다 한 줄이다**: 재료가 든 백업 디렉터리
(:class:`~lncontextservice.hooks.supply_material.LegacyLogBackupEntry`)마다 이름과 MiB(소수 한
자리)를 말하는 줄이 주입의 마지막에 선다. 줄은 디렉터리의 존재에서 계산되므로 사람이
지우면 다음 주입에서 사라진다.

★**주된 사슬 절은 FRAME 바로 뒤다**: 컴팩션 뒤 재공급이 고른 사슬의 요지 경로와
«도구로 전문을 읽어라» 한 줄이 가장 먼저 읽힌다.

★**글 전체가 상한 안이다**: :data:`~lncontextservice.surface.surface_settings.
SESSION_SUPPLY_MAX_CHARS` 는 host 가 훅 출력을 파일로 빼는 길이보다 아래다. 최근 파일 접근 절을
뺀 모든 절을 먼저 잇고, 남은 자리를 그 절의 예산으로 준다. 남은 자리가 모자라면 그 절 대신
한 줄이 서되 그 줄도 남은 자리에 들어갈 때만 서고, 다른 절만으로 상한을 넘으면 글을 자르지 않고 FRAME 바로 뒤에서 크게 알리며
절마다 길이를 error 로그에 남긴다. Claude Code 와 Codex 가 같은 글을 쓴다.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import List, Optional, Sequence, Tuple

from lncontextservice.hooks.observed_path import (
    OP_READ_CANDIDATE,
    ObservedPath,
    grouped_by_operation,
)
from lncontextservice.hooks.supply_material import (
    SECTION_CURRENT,
    SECTION_LEGACY,
    SECTION_OTHER,
    SECTION_PREDECESSOR,
    STATUS_EMPTY,
    STATUS_PARTIAL,
    STATUS_UNAVAILABLE,
    STATUS_UNSCOPED,
    STATUS_UNSUPPORTED,
    RecentSection,
    ScopedObservations,
    SupplyMaterial,
)
from lncontext.interface_text import text
from lncontextservice.operational_space.space_policy import MIB
from lncontextservice.surface.surface_settings import RECENT_ACCESS_MAX_CHARS, SESSION_SUPPLY_MAX_CHARS

# 문면은 카탈로그의 ``hook.supply.*`` 다 — 여기 사는 것은 키뿐이다.
# ★``FRAME`` 은 문면이자 **표식**이다: 전사에 남은 주입물을 알아보는 관측이
# 이 문자열을 찾는다(:mod:`lnhermes.window_context_engine`).
FRAME = text("hook.supply.frame")

OPEN_WORK_HEADER = text("hook.supply.open_work_header")

RECENT_HEADER = text("hook.supply.recent_header")

BOUNDARY_NOTE = text("hook.supply.boundary_note")
logger = logging.getLogger(__name__)


class SessionSupplyNotice:
    """재료 한 벌 → 세션 첫머리에 들어갈 평문."""

    def __init__(self, material: SupplyMaterial) -> None:
        self._material = material

    def text(self) -> str:
        """주입 평문 — 실을 것이 없으면 **빈 문자열**(침묵).

        ★평문이다: 실측으로 훅이 JSON을 내면 중괄호가 그대로 대화에 눕는다.
        """
        if self._material.is_empty():
            return ""
        named: List[Tuple[str, str]] = []
        if self._material.main_work_chain.strip():
            named.append(("main_work_chain", self._material.main_work_chain))
        if self._material.has_open_work():
            named.append(("open_work", f"{OPEN_WORK_HEADER}\n{self._material.open_work}"))
            if self._material.boundary:
                named.append(("boundary", self._material.boundary))
        if self._material.role_line:
            named.append(("role_line", self._material.role_line))
        if self._material.waiting_work.strip():
            named.append(("waiting_work", self._material.waiting_work))
        if self._material.unanswered_messages.strip():
            named.append(("unanswered_messages", self._material.unanswered_messages))
        recent_at = len(named)
        named.extend(("note", one) for one in self._material.notes)
        named.append(("boundary_note", BOUNDARY_NOTE))
        if self._material.legacy_log_backups:
            named.append(("legacy_log_backups", "\n".join(
                text(
                    "hook.supply.legacy_log_backup",
                    directory=one.directory,
                    size_mib=f"{one.size_bytes / MIB:.1f}",
                )
                for one in self._material.legacy_log_backups
            )))
        if self._material.has_recent() or self._material.has_loud_status() or (
            self._material.applied_scope is not None
        ):
            recent = self._recent_within(_joined([FRAME, *(value for _, value in named)]), named)
            if recent:
                named.insert(recent_at, ("recent", recent))
        joined = _joined([FRAME, *(value for _, value in named)])
        if len(joined) <= SESSION_SUPPLY_MAX_CHARS:
            return joined
        logger.error(
            "session supply is %d characters, over its %d character limit — %s",
            len(joined), SESSION_SUPPLY_MAX_CHARS,
            ", ".join(f"{name} {len(value)}" for name, value in named),
        )
        over = text("hook.supply.over_limit", length=len(joined), max=SESSION_SUPPLY_MAX_CHARS)
        for _ in range(2):  # the line's own length is part of the length it names
            length = len(joined) + 2 + len(over)
            over = text("hook.supply.over_limit", length=length, max=SESSION_SUPPLY_MAX_CHARS)
        return _joined([FRAME, over, *(value for _, value in named)])

    def _recent_within(self, others: str, named: Sequence[Tuple[str, str]]) -> str:
        """최근 파일 접근 절 — 다른 절을 다 이은 글 *others* 곁에 남은 자리 R 안에서.

        R 에서 구분 빈 줄과 머리글을 뺀 자리가 :data:`STATUS_MIN_CHARS` 이상이면 그 자리(최근 절 상한
        이하)가 절의 예산이다. 아니면, 또는 지은 절이 자리를 넘으면, 구분 빈 줄과 «뺐다» 한 줄이 R 에
        들어갈 때만 그 줄이 선다. 그것도 안 되면 절도 줄도 없고 warning 로그 한 줄이 R 과 절마다의
        길이를 남긴다 — 그래서 다른 절이 상한 안이면 글은 상한을 넘지 않는다.
        """
        room_left = SESSION_SUPPLY_MAX_CHARS - len(others)
        room = room_left - len("\n\n") - len(RECENT_HEADER) - len("\n")
        if room >= STATUS_MIN_CHARS:
            block = self._recent_block(min(RECENT_ACCESS_MAX_CHARS, room))
            if not block:
                return ""
            if len(block) <= room:
                return f"{RECENT_HEADER}\n{block}"
            logger.info("session supply — recent file accesses left out, %d characters for a block of %d",
                        room, len(block))
        left_out = text("hook.supply.recent_left_out", max=SESSION_SUPPLY_MAX_CHARS)
        if room_left >= len("\n\n") + len(left_out):
            logger.info("session supply — recent file accesses left out, %d characters left", room_left)
            return left_out
        logger.warning(
            "session supply — recent file accesses and their left-out line both left out, %d characters left "
            "beside %s",
            room_left, ", ".join(f"{name} {len(value)}" for name, value in named),
        )
        return ""

    def _recent_block(self, max_chars: Optional[int] = None) -> str:
        """구획 넷을 차례로 — 이 세션을 먼저 다 싣고 남는 예산을 다음 구획에 준다.

        상태 줄도 예산 안이다: 남는 글자에 못 들어가면 줄이고, 그마저
        안 되면 떨어뜨리되 떨어뜨린 수를 마지막 줄이 말한다.
        """
        prefix = self._path_prefix()
        budget = _Budget(RECENT_ACCESS_MAX_CHARS if max_chars is None else max_chars)
        lines: List[str] = []
        for section in self._material.sections:
            lines.extend(self._render_section(section, prefix, budget))
        if budget.omitted:
            lines.append(text("hook.observed_path.omitted", count=budget.omitted))
        if budget.dropped_status:
            lines.append(text("hook.supply.status_dropped", count=budget.dropped_status))
        return "\n".join(lines)

    def _path_prefix(self) -> str:
        """경로를 정규화하거나 파일에 접근하지 않고, 반복되는 접두사만 고른다."""
        paths = [one.path for one in self._material.recent]
        if any(path.startswith("@/") for path in paths):
            return ""  # 원문을 별칭으로 오독할 여지를 만들지 않는다.
        candidates: Counter[str] = Counter()
        for path in paths:
            if path.startswith("/"):
                for index, char in enumerate(path):
                    if char == "/" and index > 0:
                        candidates[path[:index + 1]] += 1
        def saving(prefix: str) -> int:
            declaration = text("hook.observed_path.path_base", prefix=prefix)
            return candidates[prefix] * (len(prefix) - 2) - len(declaration) - 1
        prefix = max(candidates, key=lambda value: (saving(value), value), default="")
        return prefix if prefix and saving(prefix) > 0 else ""

    def _render_section(
        self, section: RecentSection, prefix: str, budget: "_Budget"
    ) -> List[str]:
        """구획 하나 — 상태 줄 또는 머리글 + 범위별 행위 절. 예산을 넘는 줄은 생략으로 센다."""
        lines: List[str] = []
        status_line = self._status_line(section)
        if status_line is not None and not section.has_observations():
            if section.status != STATUS_EMPTY or section.kind == SECTION_CURRENT:
                budget.take_status(lines, status_line)
            return lines
        if not section.has_observations():
            return lines
        header = self._section_header(section)
        started = False
        for group in section.groups:
            scope_line = self._scope_line(section, group)
            # 범위 줄이 서는 구획은 그 아래 절과 경로를 한 단 더 들인다.
            nested = "    " if scope_line else "  "
            group_started = False
            for op, observed in grouped_by_operation(group.observed):
                op_header = nested + text("hook.observed_path.section", op=op)
                op_started = False
                for one in observed:
                    path = one.path
                    declaration = ""
                    if prefix and path.startswith(prefix):
                        path = "@/" + path[len(prefix):]
                        if not budget.declared_prefix:
                            declaration = text("hook.observed_path.path_base", prefix=prefix)
                    line = nested + self._path_line(one, path)
                    pending = [
                        value for value, present in (
                            (header, started),
                            (scope_line, group_started),
                            (op_header, op_started),
                            (declaration, not declaration),
                        ) if not present and value
                    ]
                    if not budget.fits(pending + [line]):
                        budget.omitted += 1
                        continue
                    for value in pending:
                        budget.take(lines, value)
                    if declaration:
                        budget.declared_prefix = True
                    started = group_started = op_started = True
                    budget.take(lines, line)
        if status_line is not None and section.status in {STATUS_PARTIAL}:
            budget.take_status(lines, status_line)
        return lines

    @staticmethod
    def _section_header(section: RecentSection) -> str:
        if section.kind == SECTION_CURRENT:
            label = section.groups[0].session_label if section.groups else ""
            return text("hook.supply.section.current", session=label or "unscoped")
        return text(f"hook.supply.section.{section.kind}")

    @staticmethod
    def _scope_line(section: RecentSection, group: ScopedObservations) -> str:
        """범위 줄 — 이 세션 구획은 머리글이 세션을 말하므로 없다."""
        if section.kind == SECTION_CURRENT:
            return ""
        if group.scope is None:
            return text("hook.supply.legacy_scope", session=group.session_label or "(none)")
        return text(
            "hook.supply.scope",
            session=group.scope.session_key().text(), source=group.scope.source_namespace,
        )

    def _status_line(self, section: RecentSection) -> str | None:
        """구획의 상태 한 줄 — 정상이면 없다. 실패·미확정·부분은 크게 말한다.

        상세는 :data:`DETAIL_MAX_CHARS` 로 자른다 — 오류 원문·긴 식별자는 일지의 것이고
        문면에는 사유의 앞머리만 선다.
        """
        label = SECTION_LABELS[section.kind]
        detail = _clipped(section.detail)
        if section.status == STATUS_UNAVAILABLE:
            return text("hook.supply.status.unavailable", section=label, detail=detail or "unknown")
        if section.status == STATUS_UNSCOPED:
            return text("hook.supply.status.unscoped")
        if section.status == STATUS_UNSUPPORTED:
            return text("hook.supply.status.unsupported", detail=detail or "old server")
        if section.status == STATUS_PARTIAL and section.omitted:
            return text(
                "hook.supply.status.partial", section=label, count=section.omitted,
                detail=detail or "path limit",
            )
        if section.status == STATUS_PARTIAL:
            # 경로 수와 무관한 부분 상태(계보 홉 상한 등)도 문면에 선다.
            return text(
                "hook.supply.status.truncated", section=label, detail=detail or "truncated",
            )
        if section.status == STATUS_EMPTY and section.kind == SECTION_CURRENT:
            scope = self._material.applied_scope
            return text(
                "hook.supply.status.current_empty",
                session=scope.text() if scope is not None else "unknown",
            )
        return None

    @staticmethod
    def _path_line(one: ObservedPath, path: str | None = None) -> str:
        line = text("hook.observed_path.path", path=one.path if path is None else path)
        if one.op == OP_READ_CANDIDATE:
            line += text(
                "hook.observed_path.candidate_outcome", outcome=one.outcome or "unknown"
            )
        return line


SECTION_LABELS = {
    SECTION_CURRENT: "this session",
    SECTION_PREDECESSOR: "predecessor sessions",
    SECTION_OTHER: "other sessions",
    SECTION_LEGACY: "legacy observations",
}


# 상태 줄에 실리는 상세의 상한 — 그 너머는 일지가 든다.
DETAIL_MAX_CHARS = 120
# 상태 줄을 줄여서라도 싣는 최소 길이 — 그보다 짧게 남으면 떨어뜨리고 수만 남긴다.
STATUS_MIN_CHARS = 24


def _joined(sections: Sequence[str]) -> str:
    return "\n\n".join(sections)


def _clipped(detail: str) -> str:
    detail = " ".join(detail.split())
    if len(detail) <= DETAIL_MAX_CHARS:
        return detail
    return detail[: DETAIL_MAX_CHARS - 1] + "…"


class _Budget:
    """글자 예산 하나 — 생략 고지 두 줄의 자리를 먼저 떼어 둔다."""

    def __init__(self, total: int) -> None:
        self.remaining = (
            total
            - len(text("hook.observed_path.omitted", count=99999)) - 1
            - len(text("hook.supply.status_dropped", count=99)) - 1
        )
        self.omitted = 0
        self.dropped_status = 0
        self.declared_prefix = False

    def fits(self, lines: List[str]) -> bool:
        return sum(len(line) + 1 for line in lines) <= self.remaining

    def take(self, sink: List[str], line: str) -> None:
        sink.append(line)
        self.remaining -= len(line) + 1

    def take_status(self, sink: List[str], line: str) -> None:
        """상태 줄 — 남는 글자 안에서만: 맞으면 그대로, 모자라면 줄이고, 너무 짧으면 떨어뜨린다."""
        if self.fits([line]):
            self.take(sink, line)
            return
        room = self.remaining - 1
        if room >= STATUS_MIN_CHARS:
            self.take(sink, line[: room - 1] + "…")
            return
        self.dropped_status += 1
