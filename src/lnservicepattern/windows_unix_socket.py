"""Windows AF_UNIX address adapter for Python builds without AF_UNIX.

WinSock owns stream buffering, timeouts and select support. Only the address
operations missing in those Python builds use ctypes; ordinary I/O is socket I/O.
The handle is closed only when no operation is using it.
"""
from __future__ import annotations

import contextlib
import ctypes as c
import errno
import logging
import os
import select
import socket
import sys
import threading
import time
from pathlib import Path

from lnservicepattern.windows_security import require_private

logger = logging.getLogger(__name__)

# Every name below is a Windows API: mypy judges the rest of this module per platform, and an import
# anywhere else fails loudly here instead of at the first missing Windows attribute.
if sys.platform != "win32":
    raise ImportError(f"{__name__} is Windows-only; imported on {sys.platform}")

_W = c.WinDLL("Ws2_32")
_SOCKET = c.c_size_t
_INVALID = _SOCKET(-1).value


class Address(c.Structure):
    _fields_ = [("family", c.c_ushort), ("path", c.c_char * 108)]


def _api(name, result, *args):
    function = getattr(_W, name)
    function.restype, function.argtypes = result, args
    return function


_bind = _api("bind", c.c_int, _SOCKET, c.c_void_p, c.c_int)
_connect = _api("connect", c.c_int, _SOCKET, c.c_void_p, c.c_int)
_accept = _api("accept", _SOCKET, _SOCKET, c.c_void_p, c.c_void_p)
_error = _api("WSAGetLastError", c.c_int)
_close = _api("closesocket", c.c_int, _SOCKET)


def _address(path):
    raw = os.fsencode(path)
    if not raw or b"\0" in raw or len(raw) >= 108:
        raise ValueError("Windows Unix socket path must contain 1..107 UTF-8 bytes")
    return Address(1, raw)


class WindowsUnixSocket(socket.socket):
    """An AF_UNIX stream socket whose closed state fails like a POSIX socket and whose handle is never
    used after ``closesocket``.

    A closed socket's ``fileno`` is -1, and select rejects -1 with ValueError instead of OSError, so an operation
    on a closed socket fails with OSError(EBADF) before reaching select. A WinSock handle number freed by
    ``closesocket`` can be given to another socket of this process at once; an operation that read the number before
    a close from another thread would then reach that other socket. So every operation that uses the handle
    (select, accept, recv, send, connect, bind, listen, shutdown and the timeout/blocking mode) counts itself in
    flight under a lock, and :meth:`close` marks the socket closed and calls the real ``closesocket`` only when that
    count is zero — otherwise the last operation in flight calls it when it ends. An operation that starts after the
    mark fails with OSError(EBADF). A close therefore does not abort a blocking call in another thread, and neither
    does ``shutdown``: it sends the peer EOF, but a recv blocked on this socket ends only when the peer closes.
    A wait that another thread must stop runs in short timed slices and checks a stop mark under a
    lock when each slice ends; the waiting thread then closes its own socket.
    """

    def __init__(self, *, fileno=None):
        self._use_lock = threading.Lock()
        self._in_flight = 0
        self._close_marked = False
        super().__init__(1, socket.SOCK_STREAM, fileno=fileno)

    @contextlib.contextmanager
    def _handle_in_use(self):
        """The open handle, counted in flight until the block ends; OSError(EBADF) once the close is marked."""
        with self._use_lock:
            handle = -1 if self._close_marked else self.fileno()
            if handle == -1:
                raise OSError(errno.EBADF, "Bad file descriptor (closed local socket)")
            self._in_flight += 1
        try:
            yield handle
        finally:
            with self._use_lock:
                self._in_flight -= 1
                close_now = self._close_marked and self._in_flight == 0
            if close_now:
                logger.debug("local socket handle %s closed after its last operation in flight", handle)
                super().close()

    def close(self):
        with self._use_lock:
            self._close_marked = True
            in_flight = self._in_flight
        if in_flight:
            logger.debug("local socket close deferred — %s operation(s) in flight on handle %s", in_flight,
                         self.fileno())
            return
        super().close()

    def settimeout(self, value):
        with self._handle_in_use():
            super().settimeout(value)

    def setblocking(self, flag):
        with self._handle_in_use():
            super().setblocking(flag)

    def listen(self, *args):
        with self._handle_in_use():
            super().listen(*args)

    def shutdown(self, how):
        with self._handle_in_use():
            super().shutdown(how)

    def recv(self, *args):
        with self._handle_in_use():
            return super().recv(*args)

    def recv_into(self, *args):
        with self._handle_in_use():
            return super().recv_into(*args)

    def send(self, *args):
        with self._handle_in_use():
            return super().send(*args)

    def sendall(self, *args):
        with self._handle_in_use():
            return super().sendall(*args)

    def bind(self, address):
        require_private(Path(address).parent, directory=True)
        value = _address(address)
        with self._handle_in_use() as handle:
            if _bind(handle, c.byref(value), c.sizeof(value)):
                raise c.WinError(_error())

    def connect(self, address):
        require_private(Path(address).parent, directory=True)
        value = _address(address)
        with self._handle_in_use() as handle:
            if not _connect(handle, c.byref(value), c.sizeof(value)):
                return
            error = _error()
            if error not in (10035, 10036) or self.gettimeout() == 0:
                raise c.WinError(error)
            _, ready, failed = select.select([], [handle], [handle], self.gettimeout())
            if not ready and not failed:
                raise TimeoutError("local socket connect timed out")
            error = self.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            if error:
                raise c.WinError(error)

    def accept(self):
        timeout = self.gettimeout()
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._handle_in_use() as listener:
            while True:
                if timeout is not None and timeout > 0:
                    remaining = max(0, deadline - time.monotonic())
                    if not select.select([listener], [], [], remaining)[0]:
                        raise TimeoutError("local socket accept timed out")
                handle = _accept(listener, None, None)
                if handle != _INVALID:
                    try:
                        peer = WindowsUnixSocket(fileno=handle)
                    except BaseException:
                        _close(handle)
                        raise
                    peer.setblocking(True)
                    return peer, None
                error = _error()
                if error != 10035 or timeout in (None, 0):
                    raise c.WinError(error)
