"""SettingsReader — the code that uses a setting asks each time it needs it, and a layer is read again only when its file
changed.

:meth:`SettingsReader.values` compares each file layer's ``os.stat`` signature (inode, mtime in nanoseconds, size; or
absence) with the one it last read. A layer whose signature is the same is taken as it was only when that read came
more than :data:`RACY_WINDOW_SECONDS` after the file's mtime: a file read within that window of its mtime is read again
even when its signature is the same, so a same-size edit inside one tick of a coarse filesystem clock is not missed
(git's racy-clean rule). When the values read again are the ones read before, nothing is merged or logged. When they
differ — or the file appeared or went away — the reader merges and logs one info line naming the area, the layer, the
place and the keys whose value changed (never the values). A mapping layer is fetched on every call.

A layer that cannot be read again (not a JSON object, an unknown key, a refused value, over the size cap) is read once
more after :data:`SETTLE_SECONDS`, since an in-place write may show a half-written file. When that fails too it raises
:class:`~lnsettings.layered_policy.LayeredPolicyError` and logs one error line. The previous answer is not given, and
the signatures are not updated, so the next call tries again and a repaired file is taken at once.

One reader is safe between threads under one lock. It never writes a file. :func:`shared_reader` keeps one reader per
area and places in this process, so every caller of the same area shares what was read. What this does not do: watch
files (inotify, FSEvents) or take signals (SIGHUP).

Module boundary: the standard library and :mod:`lnsettings` only.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from lnsettings import settings_area
from lnsettings.layered_policy import LayeredPolicyError, LayeredValues
from lnsettings.settings_area import FileLayer, SettingsArea

logger = logging.getLogger(__name__)

# A file's signature: (inode, mtime in nanoseconds, size), or None when it is absent.
Signature = Optional[Tuple[int, int, int]]

# A file read within this many seconds of its mtime is read again even when its signature is the same.
RACY_WINDOW_SECONDS = 2.0
# The pause before a failed read is tried once more.
SETTLE_SECONDS = 0.1


def _signature(source: FileLayer) -> Signature:
    try:
        stat = os.stat(source.path)
    except FileNotFoundError:
        return None
    return (stat.st_ino, stat.st_mtime_ns, stat.st_size)


class SettingsReader:
    """Reads one settings area again only where its files changed."""

    def __init__(self, area: SettingsArea, *, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.time) -> None:
        self._area = area
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._signatures: Dict[str, Signature] = {}
        self._read_at: Dict[str, float] = {}
        self._read: Dict[str, Mapping[str, Any]] = {}
        self._answer: Optional[LayeredValues] = None

    @property
    def area(self) -> SettingsArea:
        return self._area

    def _adopt(self, area: SettingsArea) -> None:
        """Take *area*, a declaration of the same area at the same places, for the next read."""
        with self._lock:
            if area is not self._area:
                self._area = area
                self._answer = None

    def values(self) -> LayeredValues:
        """The area's values now, with the layer each came from."""
        with self._lock:
            return self._values()

    def layer_values(self, layer: str) -> Mapping[str, Any]:
        """What the layer *layer* holds now, as its file gives it (its own keys in its own order) — read and checked
        as :meth:`values` reads it; empty when the layer is absent here or holds nothing. A writer that puts the whole
        file back keeps what it did not touch."""
        with self._lock:
            self._values()
            return dict(self._read.get(layer, {}))

    def _values(self) -> LayeredValues:
        area = self._area
        signed: Dict[str, Signature] = {}
        changed: Dict[str, Signature] = {}
        read: Dict[str, Mapping[str, Any]] = dict(self._read)
        fetched = False
        for layer, source in area.layers():
            if isinstance(source, FileLayer):
                signature = _signature(source)
                if self._settled(layer, signature):
                    continue
                signed[layer] = signature
            else:
                fetched = True
            values = self._read_layer_settling(area, layer, source)
            if isinstance(source, FileLayer) and layer in self._read and values == self._read[layer] \
                    and (signature is None) == (self._signatures.get(layer) is None):
                continue
            read[layer] = values
            if isinstance(source, FileLayer):
                changed[layer] = signed[layer]
        read_at = self._clock()
        if self._answer is not None and not changed and not fetched:
            self._remember(signed, read_at)
            return self._answer
        try:
            answer = settings_area.merged_values(area, read)
        except LayeredPolicyError as refused:
            self._refused(refused)
            raise
        self._report(changed, answer)
        self._remember(signed, read_at)
        self._read = read
        self._answer = answer
        return answer

    def _settled(self, layer: str, signature: Signature) -> bool:
        """Whether *layer* may be taken as last read: its signature is the same, and that read came more than
        :data:`RACY_WINDOW_SECONDS` after the file's mtime (an absent file has no mtime to race)."""
        if layer not in self._signatures or self._signatures[layer] != signature:
            return False
        if signature is None:
            return True
        return self._read_at.get(layer, 0.0) > signature[1] / 1e9 + RACY_WINDOW_SECONDS

    def _read_layer_settling(self, area: SettingsArea, layer: str, source: Any) -> Mapping[str, Any]:
        try:
            return settings_area.read_source(area, layer, source)
        except LayeredPolicyError as first:
            logger.debug("settings area %s: %s — read once more after %ss", area.area_name, first, SETTLE_SECONDS)
        self._sleep(SETTLE_SECONDS)
        try:
            return settings_area.read_source(area, layer, source)
        except LayeredPolicyError as refused:
            self._refused(refused)
            raise

    def _remember(self, signed: Mapping[str, Signature], read_at: float) -> None:
        self._signatures.update(signed)
        for layer in signed:
            self._read_at[layer] = read_at

    def _refused(self, refused: LayeredPolicyError) -> None:
        logger.error("settings area %s: %s — its previous values are not given; the next call reads it again",
                     self._area.area_name, refused)

    def _report(self, changed: Mapping[str, Signature], answer: LayeredValues) -> None:
        if self._answer is None:
            logger.debug("settings area %s read: %s", self._area.area_name, dict(answer.sources))
            return
        keys = sorted(key for key, value in answer.values.items() if self._answer.values.get(key) != value)
        places = dict(self._area.layers())
        for layer in changed:
            logger.info("settings area %s: the %s layer %s changed; keys with a new value: %s",
                        self._area.area_name, layer, places[layer].path, keys)


_SHARED: Dict[Tuple[Any, ...], SettingsReader] = {}
_SHARED_LOCK = threading.Lock()


def shared_reader(area: SettingsArea) -> SettingsReader:
    """The one reader this process keeps for *area* at its places — made at the first ask.

    A later ask with another declaration of the same area at the same places hands the reader that declaration (its
    defaults, check and fetch functions), so the next read follows it; what was read from the files stays.
    """
    key = area.place_key()
    with _SHARED_LOCK:
        reader = _SHARED.get(key)
        if reader is None:
            reader = _SHARED[key] = SettingsReader(area)
        else:
            reader._adopt(area)
        return reader


__all__ = ["RACY_WINDOW_SECONDS", "SETTLE_SECONDS", "SettingsReader", "Signature", "shared_reader"]
