"""One service on the local socket ingress, mounted and drained.

A process that serves exactly one service on one local socket — the owner of a store — runs this host: it opens the
service's interactions through the one interaction seam, mounts the local socket listener, and drains in order — new connections refused, requests in flight given *grace_seconds*, the interactions stopped,
the listener closed.

A service whose ingress is not a local socket is refused with ``ValueError`` before anything opens.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Optional

from lnservicepattern.interaction_seam import open_service_interactions
from lnservicepattern.local_socket_listener import LocalSocketListener
from lnservicepattern.service_definition import ServiceDefinition
from lnservicepattern.service_mount import ServiceMount
from lnservicepattern.service_settings import INGRESS_LOCAL_SOCKET

logger = logging.getLogger(__name__)


class LocalServiceHost:
    """One mounted local socket service; :meth:`mount` once, :meth:`drain` once (a second drain answers 0)."""

    def __init__(self, *, engine_clock: Callable[[], float] | None = None) -> None:
        self._engine_clock = engine_clock
        self._lock = threading.Lock()
        self._mount: Optional[ServiceMount] = None
        self._listener: Optional[LocalSocketListener] = None

    def mount(self, definition: ServiceDefinition, *, previous_owner_fenced: bool) -> ServiceMount:
        """Start the interactions, then open the local socket; nothing stays open when either fails."""
        settings = definition.settings
        ingress = settings.ingress
        if ingress.kind != INGRESS_LOCAL_SOCKET or ingress.socket_path is None:
            raise ValueError(f"service {settings.service_name!r} is not on a local socket ingress ({ingress.kind}); "
                             "a local service host mounts only that")
        with self._lock:
            if self._mount is not None:
                raise RuntimeError(f"service {self._mount.settings.service_name!r} is already mounted on this host")
            interactions = open_service_interactions(definition, previous_owner_fenced=previous_owner_fenced,
                                                     engine_clock=self._engine_clock)
            mount = ServiceMount(definition, interactions)
            listener = LocalSocketListener(ingress.socket_path, mount)
            try:
                listener.open()
            except BaseException:
                interactions.stop()
                raise
            self._mount, self._listener = mount, listener
        logger.info("local service mounted — service=%s socket=%s doors=%s", settings.service_name,
                    ingress.socket_path, [d.name for d in settings.doors])
        return mount

    def drain(self, *, grace_seconds: float) -> int:
        """Refuse new work, let requests in flight finish, stop the interactions, close the socket; answers those left."""
        with self._lock:
            mount, listener = self._mount, self._listener
            self._mount = self._listener = None
        if mount is None or listener is None:
            return 0
        mount.mark_draining()
        listener.stop_accepting()
        left = mount.wait_idle(grace_seconds)
        if left:
            logger.error("drain grace passed with requests in flight — service=%s left=%s",
                         mount.settings.service_name, left)
        mount.interactions.stop()
        listener.close()
        logger.info("local service drained — service=%s left_in_flight=%s", mount.settings.service_name, left)
        return left


__all__ = ["LocalServiceHost"]
