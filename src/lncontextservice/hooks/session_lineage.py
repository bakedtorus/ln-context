"""SessionLineageFile — 검증된 **세션 ID 회전**의 계보.

호스트가 컴팩션에서 session_id 를 바꾸면(Hermes 의 회전형 compression) 새 세션의
재주입은 옛 세션의 최근 접근을 잇고 싶다. 그 이음은 추정이 아니라 어댑터가 이전·새
ID 와 경계 사건을 **명시**한 간선만이다 — 시간·PID·cwd·같은 파일 접근으로는 간선을
만들지 않는다. 문맥 결속의 인계(:class:`~lncontextservice.surface.session_state.
SessionStateFile`)와는 다른 사실이라 그 성공만으로 계보를 만들지 않는다.

저장소 옆 ``session_lineage.json`` 하나가 간선을 들고 HookSite 가 연다. 같은 사건·같은 간선은 멱등이고, 새 키에 다른 이전 키가 이미
있거나 자기 연결·순환이면 거절한다. 잠금 아래 재검사 뒤 원자 교체로 확정한 간선만
공급기가 읽는다. 조회는 현재 키에서 최대 :data:`LINEAGE_HOPS` 개 선행 키를 방문
집합과 잘림 표시와 함께 따라간다. 간선은 epoch 초기화·연결 종료·상한 초과로 지우지
않는다 — 지워진 간선은 공급에서 «인계 없음»과 구별되지 않으므로, 폐기는 명시적
정책이 서기 전까지 없다.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from lnportableio.file_lock import exclusive_file_lock
from lncontextservice.hooks.supply_request import REASON_COMPACT, SupplyScope
from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

LINEAGE_FILE_NAME = "session_lineage.json"
LOCK_TIMEOUT_SECONDS = 0.5
# 선행 키를 따라가는 상한 — 회전이 이만큼 이어진 대화는 그 앞이 «최근»이 아니다.
LINEAGE_HOPS = 32
# 간선 수의 경고 문턱 — 넘어도 지우지 않는다: 어느 세션이 아직 그 인계를
# 쓰는지 이 파일은 모르고, 조용히 지운 간선은 공급에서 «인계 없음»으로 위장된다.
# 명시적 폐기 정책은 별도 설계의 몫이고, 여기서는 넘긴 사실만 loud 로그로 남긴다.
MAX_EDGES = 4096

LINEAGE_RECORDED = "recorded"
LINEAGE_IDEMPOTENT = "idempotent"
LINEAGE_REFUSED = "refused"

# The reason whose edge, when it is laid, carries the old session's role to the new one as the role it held: a
# compaction that gave a new id, which continues the same work.
ROLE_CARRYING_REASONS = (REASON_COMPACT,)


class SessionLineageUnreadable(RuntimeError):
    """계보 파일이 있는데 읽을 수 없다 — 초기화하지 않고 드러낸다."""


@dataclass(frozen=True)
class LineageOutcome:
    kind: str
    reason: str = ""


@dataclass(frozen=True)
class Lineage:
    """현재 키의 선행 키들(가까운 순)과 상한에 잘렸는가."""

    predecessors: Tuple[SupplyScope, ...]
    truncated: bool


class SessionLineageFile:
    """저장소 옆 계보 파일 하나 — 간선 기록과 조회."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._clock = clock

    @classmethod
    def beside(cls, database_path: str) -> Optional["SessionLineageFile"]:
        if not database_path or database_path.startswith(":"):
            return None
        return cls(Path(database_path).resolve().parent / LINEAGE_FILE_NAME)

    # ------------------------------------------------------------ 기록

    def record(
        self,
        previous: SupplyScope,
        current: SupplyScope,
        boundary_event_id: str,
        reason: str,
        timeout_seconds: Optional[float] = None,
    ) -> LineageOutcome:
        """간선 하나 — 명시된 이전·새 키와 경계 사건이 있을 때만."""
        if not previous.is_known() or not current.is_known():
            return LineageOutcome(LINEAGE_REFUSED, "both keys have to be known")
        if not boundary_event_id or not reason:
            return LineageOutcome(LINEAGE_REFUSED, "a boundary event id and a reason are required")
        if previous == current:
            return LineageOutcome(LINEAGE_REFUSED, "a session cannot precede itself")
        if (previous.source_namespace, previous.host) != (current.source_namespace, current.host):
            return LineageOutcome(LINEAGE_REFUSED, "source namespace and host have to match")
        with exclusive_file_lock(self.path.with_suffix(".lock"), timeout=self._timeout(timeout_seconds)):
            state = self._read() or {"edges": {}}
            edges: Dict[str, Dict[str, Any]] = state["edges"]
            standing = edges.get(current.text())
            if standing is not None:
                if standing.get("previous") == previous.text():
                    return LineageOutcome(LINEAGE_IDEMPOTENT)
                return LineageOutcome(
                    LINEAGE_REFUSED,
                    f"session {current.text()} already has a predecessor {standing.get('previous')}",
                )
            # 순환: previous 의 선행을 따라가다 current 를 만나면 거절한다.
            walked = previous.text()
            visited = {current.text()}
            while walked in edges:
                if walked in visited:
                    return LineageOutcome(LINEAGE_REFUSED, "the edge would close a cycle")
                visited.add(walked)
                walked = str(edges[walked].get("previous", ""))
            if walked in visited:
                return LineageOutcome(LINEAGE_REFUSED, "the edge would close a cycle")
            edges[current.text()] = {
                "previous": previous.text(),
                "previous_scope": previous.as_dict(),
                "event_id": boundary_event_id,
                "reason": reason,
                "at": self._clock(),
            }
            if len(edges) > MAX_EDGES:
                logger.warning(
                    "session lineage holds %d edges (over %d) — nothing is evicted; a "
                    "disposal policy has to say which edges may go", len(edges), MAX_EDGES,
                )
            self._write(state)
        logger.info(
            "session lineage recorded — %s <- %s (event %s · %s)",
            current.text(), previous.text(), boundary_event_id, reason,
        )
        return LineageOutcome(LINEAGE_RECORDED)

    # ------------------------------------------------------------ 조회

    def lineage_of(self, current: SupplyScope, hops: int = LINEAGE_HOPS) -> Lineage:
        """현재 키의 선행 키들 — 가까운 것부터, 방문 집합으로 순환을 막고 상한에 잘린다."""
        state = self._read()
        if state is None:
            return Lineage((), False)
        edges = state["edges"]
        found: List[SupplyScope] = []
        visited = {current.text()}
        walked = current.text()
        while walked in edges:
            edge = edges[walked]
            previous = SupplyScope.from_dict(edge.get("previous_scope") or {})
            if not previous.is_known() or previous.text() in visited:
                break
            if len(found) >= hops:
                return Lineage(tuple(found), True)
            found.append(previous)
            visited.add(previous.text())
            walked = previous.text()
        return Lineage(tuple(found), False)

    # ------------------------------------------------------------ 내부

    @staticmethod
    def _timeout(timeout_seconds: Optional[float]) -> float:
        if timeout_seconds is None:
            return LOCK_TIMEOUT_SECONDS
        return max(0.0, min(LOCK_TIMEOUT_SECONDS, timeout_seconds))

    def _read(self) -> Optional[Dict[str, Any]]:
        try:
            if not self.path.exists():
                return None
            raw = read_text(self.path)
        except OSError as unreadable:
            raise SessionLineageUnreadable(
                f"session lineage could not be read — {self.path} ({unreadable})"
            ) from unreadable
        try:
            parsed = json.loads(raw)
        except ValueError as broken:
            raise SessionLineageUnreadable(
                f"session lineage is not JSON — {self.path} ({broken})"
            ) from broken
        if not (isinstance(parsed, dict) and isinstance(parsed.get("edges"), dict)):
            raise SessionLineageUnreadable(f"session lineage has an unknown shape — {self.path}")
        return parsed

    def _write(self, state: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        replace_text(self.path, json.dumps(state, ensure_ascii=False, separators=(",", ":")),
                     durability=DURABILITY_NONE, mode=0o600)


__all__ = [
    "LINEAGE_HOPS",
    "LINEAGE_IDEMPOTENT",
    "LINEAGE_RECORDED",
    "LINEAGE_REFUSED",
    "Lineage",
    "LineageOutcome",
    "SessionLineageFile",
    "SessionLineageUnreadable",
]
