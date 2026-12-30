"""shown_nos_ledger — a direct connection's ledger that also tells the prompt recall hook what was shown.

The hook of a direct store is another process and cannot read this server's ledgers. So the numbers whose whole text a
tool call gave are collected here and written once, at the end of that call, to the caller's entry of the session state
file. A number is collected when the ledger took it as whole; a cut text and a text given while the ledger is suspended
are not.

One way only: this object never reads those numbers back, so what the tools fold stays the ledgers' own memory. A
failed write is logged and the call's answer is unchanged.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Union

from lncontextservice.surface.call_attribution import active_caller
from lncontextservice.surface.caller_ledgers import CallerScopedBodies
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import EpochSource
from lncontextservice.surface.session_state import SessionStateFile

logger = logging.getLogger(__name__)

Door = Callable[[Mapping[str, Any]], Dict[str, Any]]


class ShownNosLedger(CallerScopedBodies):
    """The ledgers of one connection, and the numbers of the running calls not yet written to the state file."""

    def __init__(
        self,
        source: Union[CompactionMark, EpochSource, None],
        caller_epochs: Callable[[str], EpochSource],
        state: Optional[SessionStateFile],
        context_id: str,
    ) -> None:
        super().__init__(source, caller_epochs)
        self._state = state
        self._context = context_id
        self._collected: Dict[str, List[int]] = {}
        self._collected_lock = threading.Lock()

    def record(self, item_no: int, ordinal: int, *, whole: bool = True) -> None:
        super().record(item_no, ordinal, whole=whole)
        if whole:
            self._collect(item_no, ordinal)

    def record_read(self, item_no: int, ordinal: int) -> None:
        super().record_read(item_no, ordinal)
        self._collect(item_no, ordinal)

    def record_read_part(self, item_no: int, ordinal: int, start: int, end: int, *, last: bool) -> None:
        super().record_read_part(item_no, ordinal, start, end, last=last)
        if last:
            self._collect(item_no, ordinal)

    def _collect(self, item_no: int, ordinal: int) -> None:
        if self._state is None or not self.remembers_whole(item_no, ordinal):
            return
        with self._collected_lock:
            self._collected.setdefault(active_caller(), []).append(item_no)

    def written_after(self, door: Door) -> Door:
        """*door* followed by the write of what it showed."""

        def call(arguments: Mapping[str, Any]) -> Dict[str, Any]:
            try:
                return door(arguments)
            finally:
                self._write_collected()

        return call

    def _write_collected(self) -> None:
        caller = active_caller()
        with self._collected_lock:
            nos = self._collected.pop(caller, None)
        if not nos or self._state is None:
            return
        try:
            session = caller or self._state.bound_session_of(self._context)
            if session:
                self._state.note_shown_for(session, nos)
            else:
                logger.debug("shown nodes %s not noted — context %s is not bound yet", nos, self._context)
        except Exception as failed:  # noqa: BLE001 — the read already answered; only the hook's exclusion is lost.
            logger.error(
                "shown nodes %s could not be noted for context %s — %s (the prompt recall may put them in again)",
                nos, self._context, failed)


__all__ = ["ShownNosLedger"]
