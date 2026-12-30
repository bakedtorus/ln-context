"""The local socket ingress: one owner-only Unix socket serving one service.

JSON Lines, one answer line per
request line, one thread per connection reading in short slices that look at the closing mark (a blocked read is never
relied on to be woken), a request line bounded while it is read, a stale socket file of a dead owner replaced and a
non-socket file at the path refused, and only the socket this listener bound unlinked at close. The owner-only checks
and the platform's stream (POSIX AF_UNIX, the Windows AF_UNIX adapter) are :mod:`lnservicepattern.local_socket_access`.

A connection proves its identity with its first frame, ``{"id", "method": "authenticate", "credential"}``; the answer
is ``{"id", "ok": true, "credential_ref", "scope"}`` or an ``unauthorized`` refusal (the connection stays open for
another try). Every later frame is ``{"id", "door", "payload"}`` plus ``request_id`` and ``first_sent_at`` for a
durable door, answered with the door answer of :mod:`lnservicepattern.door_answer` and the same ``id``.

Drain: :meth:`LocalSocketListener.stop_accepting` stops the accept loop and closes the listening socket, so a new
connection is refused; requests in flight finish on their connections; :meth:`LocalSocketListener.close` then ends the
connection threads and removes the socket file.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lnservicepattern.credential_table import OPEN_LOCAL_SENDER, VerifiedSender
from lnservicepattern.door_answer import refusal
from lnservicepattern.local_socket_access import (
    LocalSocketNotPrivate,
    is_socket_file,
    make_socket_file_private,
    new_stream_socket,
    require_path_fits,
    require_private_directory,
    require_same_socket,
    require_supported_platform,
)
from lnservicepattern.service_mount import ServiceMount
from lnservicepattern.service_settings import INGRESS_THREAD_JOIN_SECONDS
from lnservicepattern.service_wire import (
    AUTHENTICATE_METHOD,
    REASON_BAD_REQUEST,
    REASON_UNAUTHORIZED,
)

logger = logging.getLogger(__name__)

_SLICE_SECONDS = 0.2
_RECV_CHUNK_BYTES = 64 * 1024
REQUEST_LINE_MAX_BYTES = 16 * 1024 * 1024


class LocalSocketListener:
    """One socket path, one service."""

    def __init__(self, socket_path: Path, mount: ServiceMount) -> None:
        self._path = socket_path
        self._mount = mount
        self._listener: socket.socket | None = None
        self._identity: tuple[int, int] | None = None
        self._accepting = threading.Event()
        self._closing = threading.Event()
        self._accept_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._connections: list[socket.socket] = []
        self._threads: list[threading.Thread] = []

    @property
    def socket_path(self) -> Path:
        return self._path

    def open(self) -> None:
        require_supported_platform()
        require_path_fits(self._path)
        require_private_directory(self._path.parent)
        try:
            info = self._path.lstat()
        except FileNotFoundError:
            info = None
        if info is not None:
            if not is_socket_file(info):
                raise LocalSocketNotPrivate(f"{self._path} exists and is not a socket — not touching it")
            logger.warning("removing the stale socket %s left by an earlier owner", self._path)
            self._path.unlink()
        listener = new_stream_socket()
        try:
            listener.bind(str(self._path))
            make_socket_file_private(self._path)
            bound = self._path.lstat()
            self._identity = (bound.st_dev, bound.st_ino)
            listener.listen(16)
            listener.settimeout(_SLICE_SECONDS)
        except BaseException:
            listener.close()
            raise
        self._listener = listener
        self._accepting.set()
        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True,
                                               name=f"lnservice-local-accept-{self._mount.settings.service_name}")
        self._accept_thread.start()
        logger.info("local socket ingress open — service=%s path=%s", self._mount.settings.service_name, self._path)

    def stop_accepting(self) -> None:
        """Refuse new connections from now on; connections already open keep being served."""
        self._accepting.clear()
        if self._accept_thread is not None and self._accept_thread is not threading.current_thread():
            self._accept_thread.join(INGRESS_THREAD_JOIN_SECONDS)
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        logger.info("local socket ingress stopped accepting — path=%s", self._path)

    def close(self) -> None:
        self.stop_accepting()
        self._closing.set()
        with self._lock:
            for connection in self._connections:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            threads = list(self._threads)
        for thread in threads:
            thread.join(INGRESS_THREAD_JOIN_SECONDS)
        self._unlink_own_socket()
        logger.info("local socket ingress closed — path=%s", self._path)

    def _unlink_own_socket(self) -> None:
        if self._identity is None:
            return
        try:
            info = self._path.lstat()
        except FileNotFoundError:
            return
        if (info.st_dev, info.st_ino) != self._identity:
            logger.error("%s is no longer the socket this listener bound — leaving it", self._path)
            return
        self._path.unlink()
        self._identity = None

    def _accept_loop(self) -> None:
        listener = self._listener
        assert listener is not None
        while self._accepting.is_set():
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                if not self._accepting.is_set():
                    return
                logger.exception("accept failed on the local socket ingress %s", self._path)
                continue
            try:
                assert self._identity is not None
                require_same_socket(self._path, self._identity)
            except (OSError, LocalSocketNotPrivate):
                logger.error("connection refused at accept — %s is not this listener's owner-only socket", self._path)
                connection.close()
                continue
            connection.settimeout(_SLICE_SECONDS)
            thread = threading.Thread(target=self._serve_connection, args=(connection,), daemon=True,
                                      name=f"lnservice-local-connection-{self._mount.settings.service_name}")
            with self._lock:
                self._connections.append(connection)
                self._threads.append(thread)
            thread.start()

    def _serve_connection(self, connection: socket.socket) -> None:
        lines = _RequestLines(connection, self._closing.is_set)
        presented: str | None = None
        try:
            while True:
                raw = lines.next_line()
                if not raw:
                    return
                if len(raw) > REQUEST_LINE_MAX_BYTES:
                    logger.error("request line over %d bytes — closing the connection", REQUEST_LINE_MAX_BYTES)
                    return
                line = raw.strip()
                if not line:
                    continue
                presented = self._answer(presented, line, lambda answer: _write_answer(connection, answer))
        except OSError as dropped:
            if not self._closing.is_set():
                logger.warning("a local socket connection dropped: %s", dropped)
        finally:
            with self._lock:
                if connection in self._connections:
                    self._connections.remove(connection)
                current = threading.current_thread()
                if current in self._threads:
                    self._threads.remove(current)
            connection.close()

    def _answer(self, presented: str | None, line: bytes, write: Callable[[dict[str, Any]], None]) -> str | None:
        """Answer one frame through *write*; answers the credential the connection now holds (*presented* or ``None``).

        A door frame is judged against the credential again: a credential the service revoked after the
        connection authenticated — an issued connection grant — is ``unauthorized`` from its next frame on. A door's
        answer is written inside the mount's in-flight count.
        """
        try:
            frame: object = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as unreadable:
            write(refusal(REASON_BAD_REQUEST, f"not a JSON line: {unreadable}").body | {"id": None})
            return presented
        if not isinstance(frame, dict):
            write(refusal(REASON_BAD_REQUEST, "a frame has to be one JSON object").body | {"id": None})
            return presented
        frame_id = frame.get("id")
        if frame.get("method") == AUTHENTICATE_METHOD:
            credential = frame.get("credential")
            verified = self._mount.authenticate(credential)
            if verified is None or not isinstance(credential, str):
                logger.debug("local socket authentication refused — service=%s", self._mount.settings.service_name)
                write(refusal(REASON_UNAUTHORIZED, "the credential is missing or wrong").body | {"id": frame_id})
                return presented
            logger.debug("local socket connection authenticated — service=%s credential=%s",
                         self._mount.settings.service_name, verified.credential_ref)
            write({"id": frame_id, "ok": True, "credential_ref": verified.credential_ref, "scope": verified.scope})
            return credential
        if presented is None:
            if self._mount.settings.open_local:
                # an open ingress takes the frame; the owner-only socket was its gate.
                self._mount.call(OPEN_LOCAL_SENDER, frame.get("door"), frame,
                                 lambda answer: write(answer.body | {"id": frame_id}))
                return presented
            write(refusal(REASON_UNAUTHORIZED, "authenticate first").body | {"id": frame_id})
            return presented
        sender: VerifiedSender | None = self._mount.authenticate(presented)
        if sender is None:
            logger.warning("local socket request refused — service=%s; the credential this connection authenticated "
                           "with is no longer accepted", self._mount.settings.service_name)
            write(refusal(REASON_UNAUTHORIZED, "the credential is no longer accepted").body | {"id": frame_id})
            return None
        self._mount.call(sender, frame.get("door"), frame, lambda answer: write(answer.body | {"id": frame_id}))
        return presented


def _write_answer(connection: socket.socket, answer: dict[str, Any]) -> None:
    """Write one answer line; the read slice is lifted for the write so a slow reader is not cut by it."""
    connection.settimeout(None)
    try:
        connection.sendall((json.dumps(answer, ensure_ascii=False) + "\n").encode("utf-8"))
    finally:
        connection.settimeout(_SLICE_SECONDS)


class _RequestLines:
    """One connection's lines read in slices that look at a stop mark; no buffered file."""

    def __init__(self, connection: socket.socket, stopped: Callable[[], bool]) -> None:
        self._connection = connection
        self._stopped = stopped
        self._buffer = bytearray()
        self._scanned = 0

    def next_line(self) -> bytes | None:
        """A line with its newline, the unterminated rest at EOF, ``b""`` at EOF, ``None`` when stopped."""
        limit = REQUEST_LINE_MAX_BYTES
        while True:
            newline = self._buffer.find(b"\n", self._scanned)
            if newline >= 0:
                if newline + 1 > limit:
                    return bytes(self._buffer[:limit + 1])
                return self._take(newline + 1)
            self._scanned = len(self._buffer)
            if len(self._buffer) > limit:
                return bytes(self._buffer[:limit + 1])
            if self._stopped():
                return None
            try:
                chunk = self._connection.recv(min(_RECV_CHUNK_BYTES, limit + 1 - len(self._buffer)))
            except TimeoutError:
                continue
            if not chunk:
                return self._take(len(self._buffer))
            self._buffer.extend(chunk)

    def _take(self, size: int) -> bytes:
        line = bytes(self._buffer[:size])
        del self._buffer[:size]
        self._scanned = 0
        return line


__all__ = ["REQUEST_LINE_MAX_BYTES", "LocalSocketListener"]
