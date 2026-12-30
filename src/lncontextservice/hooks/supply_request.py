"""SupplyRequest — 세션 연속 공급 한 번의 **요청**과 그 **범위**.

SessionStart 와 어댑터가 같은 요청을 만들고 조립기(:class:`~lncontextservice.
hooks.warm_supply.WarmSupply`)가 그것으로 «어느 세션의 최근 접근인가»를 가른다.
요청은 이유(startup·clear·compact)·호스트·호스트 session_id 를 싣고, 연결 문맥과
경계 사건 ID 는 있을 때만 싣는다.

★**범위 키는 (저장소, 출처 이름공간, 호스트, session_id)다.** 저장소는 요청이
아니라 자리(site)가 정하고, 출처 이름공간은 이 기계의 로컬 출처다 — 요청자가 저장소나 출처를 지정하지 못한다.
호스트와 session_id 는 :class:`~lncontextservice.surface.session_state.SessionKey` 의 두
반쪽 그대로다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

from lncontextservice.surface.session_state import EPOCH_SOURCE_CLEAR, SessionKey

SCHEMA_VERSION = 1

REASON_STARTUP = "startup"
REASON_CLEAR = EPOCH_SOURCE_CLEAR
REASON_COMPACT = "compact"
REASONS = (REASON_STARTUP, REASON_CLEAR, REASON_COMPACT)

# direct 모드의 출처 이름공간 — 저장소를 제 기계에서 여는 자리.
LOCAL_SOURCE = "local"


@dataclass(frozen=True)
class SupplyScope:
    """공급 범위 하나 — (출처 이름공간, 호스트, session_id). 저장소는 자리가 안다."""

    source_namespace: str
    host: str
    session_id: str

    def is_known(self) -> bool:
        return bool(self.source_namespace) and bool(self.host) and bool(self.session_id)

    def session_key(self) -> SessionKey:
        return SessionKey(self.host, self.session_id)

    def text(self) -> str:
        """장부·로그·wire 의 한 줄 — ``출처/호스트:세션``."""
        return f"{self.source_namespace}/{self.session_key().text()}"

    def as_dict(self) -> Dict[str, str]:
        return {
            "source_namespace": self.source_namespace,
            "host": self.host,
            "session_id": self.session_id,
        }

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "SupplyScope":
        return cls(
            str(document.get("source_namespace", "") or ""),
            str(document.get("host", "") or ""),
            str(document.get("session_id", "") or ""),
        )


@dataclass(frozen=True)
class SupplyRequest:
    """공급 요청 하나 — 이유와 호스트 세션 키, 있을 때만 문맥·경계 사건."""

    reason: str
    host: str
    session_id: str
    client_context: str = ""
    boundary_event_id: str = ""
    schema_version: int = SCHEMA_VERSION

    @classmethod
    def for_session(
        cls, reason: str, key: SessionKey,
        client_context: str = "", boundary_event_id: str = "",
    ) -> "SupplyRequest":
        return cls(reason, key.namespace, key.session_id, client_context, boundary_event_id)

    def session_key(self) -> SessionKey:
        return SessionKey(self.host, self.session_id)

    def is_scoped(self) -> bool:
        """세션 키가 온전하고 이유를 아는가 — 아니면 공통 지도와 고지만 공급한다."""
        return self.session_key().is_known() and self.reason in REASONS

    def scope(self, source_namespace: str) -> SupplyScope:
        return SupplyScope(source_namespace, self.host, self.session_id)

    def as_dict(self) -> Dict[str, Any]:
        document: Dict[str, Any] = {
            "schema_version": self.schema_version,
            "reason": self.reason,
            "host": self.host,
            "session_id": self.session_id,
        }
        if self.client_context:
            document["client_context"] = self.client_context
        if self.boundary_event_id:
            document["boundary_event_id"] = self.boundary_event_id
        return document

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> Optional["SupplyRequest"]:
        """wire 의 요청 → 요청. 옛 클라이언트의 빈 요청은 ``None`` 이다."""
        if "schema_version" not in document:
            return None
        version = document.get("schema_version")
        if version != SCHEMA_VERSION:
            raise ValueError(f"unsupported supply request schema_version {version!r}")
        return cls(
            reason=str(document.get("reason", "") or ""),
            host=str(document.get("host", "") or ""),
            session_id=str(document.get("session_id", "") or ""),
            client_context=str(document.get("client_context", "") or ""),
            boundary_event_id=str(document.get("boundary_event_id", "") or ""),
        )


__all__ = [
    "LOCAL_SOURCE",
    "REASONS",
    "REASON_CLEAR",
    "REASON_COMPACT",
    "REASON_STARTUP",
    "SCHEMA_VERSION",
    "SupplyRequest",
    "SupplyScope",
]
