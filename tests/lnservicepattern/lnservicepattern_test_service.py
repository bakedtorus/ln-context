"""A test service made of settings and handlers only (the design finishing condition 4).

It has no listener, no authentication and no resend code: it states its ingress, credentials and doors, and gives one
handler per door. Its durable handler keeps the consumer contract of the design in its own SQLite file: the message key
is recorded in the same transaction as the effect, and a key already recorded returns the recorded reply with no new
effect. Its recorded reply lookups read that receipt and make nothing. Every handler call is also counted
in a separate commit, so a test can see how many times the handler ran; a test can make the lookup raise.

Test support only; product code never imports it. Child processes import it from this directory.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from lnservicepattern.credential_table import (
    SCOPE_READ,
    SCOPE_WRITE,
    CredentialTable,
    VerifiedSender,
)
from lnservicepattern.service_definition import (
    DurableMessage,
    DurableReply,
    ServiceDefinition,
)
from lnservicepattern.service_settings import (
    INGRESS_LOCAL_SOCKET,
    INGRESS_NETWORK_HTTP,
    INTERACTION_DURABLE_MESSAGE,
    INTERACTION_REQUEST_REPLY,
    DoorSettings,
    DurableMessageSettings,
    IngressSettings,
    ServiceSettings,
)

WRITER_TOKEN = "writer-token-0123456789abcdef"
READER_TOKEN = "reader-token-0123456789abcdef"
CREDENTIALS = {"writer": (WRITER_TOKEN, SCOPE_WRITE), "reader": (READER_TOKEN, SCOPE_READ)}

DOORS = (
    DoorSettings("echo", SCOPE_READ, INTERACTION_REQUEST_REPLY),
    DoorSettings("write_echo", SCOPE_WRITE, INTERACTION_REQUEST_REPLY),
    DoorSettings("slow_echo", SCOPE_READ, INTERACTION_REQUEST_REPLY),
    DoorSettings("append", SCOPE_WRITE, INTERACTION_DURABLE_MESSAGE),
    DoorSettings("explode", SCOPE_WRITE, INTERACTION_DURABLE_MESSAGE),
)


def local_ingress(socket_path: Path, route_name: str = "test") -> IngressSettings:
    return IngressSettings(INGRESS_LOCAL_SOCKET, route_name, socket_path=socket_path)


def network_ingress(port: int = 0, route_name: str = "test", binding_id: str | None = "binding-a",
                    allowed_origins: tuple[str, ...] = ()) -> IngressSettings:
    return IngressSettings(INGRESS_NETWORK_HTTP, route_name, host="127.0.0.1", port=port, binding_id=binding_id,
                           allowed_origins=allowed_origins)


def durable_settings(ledger_path: Path, *, retention: float = 3600.0, reply_wait: float = 5.0,
                     max_attempts: int = 2, backoff: float = 0.05, max_messages: int = 1000) -> DurableMessageSettings:
    return DurableMessageSettings(
        ledger_path=ledger_path, message_identity_retention_seconds=retention, reply_wait_seconds=reply_wait,
        max_attempts=max_attempts, retry_backoff_seconds=backoff, claim_timeout_seconds=60.0,
        identity_retirement_interval_seconds=3600.0, max_messages=max_messages, max_payload_bytes=1_000_000,
        max_pending_messages=max_messages)


class ServiceBodyUnderTest:
    """The service body: handlers over an effect store."""

    def __init__(self, effect_path: Path) -> None:
        self.effect_path = effect_path
        self.request_reply_calls: list[str] = []
        self.slow_release = threading.Event()
        self.slow_entered = threading.Event()
        self.lookup_failure: Exception | None = None
        self.lookups: list[str] = []
        with closing(sqlite3.connect(effect_path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS effect (no INTEGER PRIMARY KEY, message_key TEXT NOT NULL, "
                       "text TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS receipt (message_key TEXT PRIMARY KEY, reply TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS handler_call (no INTEGER PRIMARY KEY, message_key TEXT NOT NULL)")

    # request-reply doors
    def echo(self, sender: VerifiedSender, payload: Any) -> Any:
        self.request_reply_calls.append("echo")
        return {"echo": payload, "sender": sender.credential_ref}

    def write_echo(self, sender: VerifiedSender, payload: Any) -> Any:
        self.request_reply_calls.append("write_echo")
        return {"written": payload}

    def slow_echo(self, sender: VerifiedSender, payload: Any) -> Any:
        self.request_reply_calls.append("slow_echo")
        self.slow_entered.set()
        if not self.slow_release.wait(30):
            raise TimeoutError("slow_echo was never released")
        return {"slow": payload}

    # durable doors
    def append(self, message: DurableMessage) -> DurableReply:
        with closing(sqlite3.connect(self.effect_path)) as db:
            with db:
                db.execute("INSERT INTO handler_call(message_key) VALUES(?)", (message.message_key,))
            with db:
                known = db.execute("SELECT reply FROM receipt WHERE message_key=?", (message.message_key,)).fetchone()
                if known is not None:
                    return DurableReply(json.loads(known[0]))
                cursor = db.execute("INSERT INTO effect(message_key,text) VALUES(?,?)",
                                    (message.message_key, str(message.payload)))
                reply = {"effect_no": cursor.lastrowid, "text": message.payload, "sender": message.sender_ref}
                db.execute("INSERT INTO receipt VALUES(?,?)", (message.message_key, json.dumps(reply)))
        self.after_effect(message)
        return DurableReply(reply)

    def after_effect(self, message: DurableMessage) -> None:
        """A seam a crash test replaces to kill the process right after the effect committed."""

    def explode(self, message: DurableMessage) -> DurableReply:
        raise RuntimeError(f"explode always fails ({message.request_id})")

    # recorded reply lookups
    def recorded_append_reply(self, message_key: str) -> DurableReply | None:
        self.lookups.append(message_key)
        if self.lookup_failure is not None:
            raise self.lookup_failure
        with closing(sqlite3.connect(self.effect_path)) as db:
            known = db.execute("SELECT reply FROM receipt WHERE message_key=?", (message_key,)).fetchone()
        return None if known is None else DurableReply(json.loads(known[0]))

    def recorded_explode_reply(self, message_key: str) -> DurableReply | None:
        self.lookups.append(message_key)
        if self.lookup_failure is not None:
            raise self.lookup_failure
        return None

    def definition(self, name: str, ingress: IngressSettings, ledger_path: Path,
                   **durable: Any) -> ServiceDefinition:
        settings = ServiceSettings(name, ingress, CredentialTable(CREDENTIALS), DOORS,
                                   durable_settings(ledger_path, **durable))
        return ServiceDefinition(
            settings,
            request_reply_handlers={"echo": self.echo, "write_echo": self.write_echo, "slow_echo": self.slow_echo},
            durable_handlers={"append": self.append, "explode": self.explode},
            recorded_reply_lookups={"append": self.recorded_append_reply, "explode": self.recorded_explode_reply})

    def effects(self) -> list[tuple[int, str, str]]:
        with closing(sqlite3.connect(self.effect_path)) as db:
            return [tuple(row) for row in db.execute("SELECT no,message_key,text FROM effect ORDER BY no")]

    def handler_calls(self) -> int:
        with closing(sqlite3.connect(self.effect_path)) as db:
            return int(db.execute("SELECT COUNT(*) FROM handler_call").fetchone()[0])
