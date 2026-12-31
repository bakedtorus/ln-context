"""SettingsArea — a module's own settings area: its keys, their defaults, a check per value, and where each layer lies.


A module declares its area with explicit arguments and this package reads it by the one rule of
:mod:`lnsettings.layered_policy`: the code defaults, then the machine layer (``global``), then the local layer
(``local``), the later overriding the earlier key by key. The keys of *defaults* are the keys the area knows; a layer
naming another key is refused. Where a layer lies is the module's choice:

* :class:`FileLayer` — a JSON object in a file the module names (in ln-context's profile home, or beside
  a store). A missing file is an empty layer, and reading never creates it.
* :class:`MappingLayer` — values a host has already read and hands over (the Hermes plugin entry): *fetch* answers the
  mapping, or ``None`` when the host holds none. *path* and *label* name where they came from in an error.

``None`` for a source means the area has no such layer here. :func:`read_area` reads an area once, from every layer;
:class:`~lnsettings.settings_reader.SettingsReader` reads it again only where a file changed.

A value the check refuses, a key the area does not know, a file over the size cap or not a JSON object, all stop loudly
as :class:`~lnsettings.layered_policy.LayeredPolicyError` naming the layer and the place — the code defaults never stand
in for a broken layer. A refused code default raises :class:`ValueError` as it is: that is the module's own defect.

Module boundary: the standard library and :mod:`lnsettings.layered_policy` only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple, Union

from lnsettings.layered_policy import (
    LAYER_CODE,
    LAYER_GLOBAL,
    LAYER_LOCAL,
    MAX_POLICY_BYTES,
    LayeredPolicyError,
    LayeredValues,
    read_layer,
)

# A check answers the reason a value is refused, or None when it stands; the reason names the key, since the error
# that carries it names only the layer and the place.
ValueCheck = Callable[[str, Any], Optional[str]]


@dataclass(frozen=True)
class FileLayer:
    """A layer that is a JSON object in the file *path*."""

    path: Path


@dataclass(frozen=True)
class MappingLayer:
    """A layer of values a host hands over: *fetch* answers them (``None``: the host holds none)."""

    fetch: Callable[[], Optional[Mapping[str, Any]]]
    path: Path
    label: str


LayerSource = Union[FileLayer, MappingLayer]


@dataclass(frozen=True)
class SettingsArea:
    """One module's settings area."""

    area_name: str
    defaults: Mapping[str, Any]
    check: ValueCheck
    global_source: Optional[LayerSource] = None
    local_source: Optional[LayerSource] = None
    max_bytes: int = MAX_POLICY_BYTES
    # Keys the area does not take, each with the reason a layer naming it is refused with (what to write instead).
    refused_keys: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.area_name:
            raise ValueError("a settings area needs a name")
        if self.max_bytes < 1:
            raise ValueError(f"settings area {self.area_name}: max_bytes must be positive, got {self.max_bytes}")
        for key, value in self.defaults.items():
            reason = self.check(key, value)
            if reason is not None:
                raise ValueError(f"settings area {self.area_name}: the code default of {key} is refused: {reason}")

    def known(self) -> frozenset[str]:
        """The keys this area knows — those of its defaults."""
        return frozenset(self.defaults)

    def layers(self) -> Tuple[Tuple[str, LayerSource], ...]:
        """The layers that stand here, in reading order: ``global`` then ``local``."""
        return tuple((layer, source) for layer, source in ((LAYER_GLOBAL, self.global_source),
                                                           (LAYER_LOCAL, self.local_source))
                     if source is not None)

    def place_key(self) -> Tuple[Any, ...]:
        """What tells two declarations of one area at the same places apart from others — the area name and each
        layer's place."""
        return (self.area_name, tuple((layer, type(source).__name__, str(source.path)) for layer, source in
                                      self.layers()))


def _stop_at_refused_keys(area: SettingsArea, layer: str, path: Path, read: Mapping[str, Any],
                          label: Optional[str]) -> None:
    """Stop when *read* names a key of :attr:`SettingsArea.refused_keys`, with the key's own reason and never its value."""
    reasons = [area.refused_keys[key] for key in sorted(area.refused_keys) if key in read]
    if reasons:
        raise LayeredPolicyError(layer, path, "; ".join(reasons), label)


def read_source(area: SettingsArea, layer: str, source: LayerSource) -> Dict[str, Any]:
    """The values of one layer of *area* — refused loudly when they cannot stand."""
    if isinstance(source, FileLayer):
        read = read_layer(layer, source.path, area.known() | frozenset(area.refused_keys), area.max_bytes)
        _stop_at_refused_keys(area, layer, source.path, read, None)
        return read
    handed = source.fetch()
    if handed is None:
        return {}
    if not isinstance(handed, Mapping):
        raise LayeredPolicyError(layer, source.path, f"not a mapping ({type(handed).__name__})", source.label)
    _stop_at_refused_keys(area, layer, source.path, handed, source.label)
    unknown = sorted(set(handed) - area.known())
    if unknown:
        raise LayeredPolicyError(layer, source.path, f"unknown fields {unknown}", source.label)
    return dict(handed)


def merged_values(area: SettingsArea, read: Mapping[str, Mapping[str, Any]]) -> LayeredValues:
    """*area*'s defaults overridden by the layers *read* holds (layer name → values), each value checked against the
    layer that set it."""
    values: Dict[str, Any] = dict(area.defaults)
    sources: Dict[str, str] = {key: LAYER_CODE for key in area.defaults}
    for layer, _ in area.layers():
        for key, value in read.get(layer, {}).items():
            values[key] = value
            sources[key] = layer
    places = dict(area.layers())
    for key, value in values.items():
        layer = sources[key]
        if layer == LAYER_CODE:
            continue
        reason = area.check(key, value)
        if reason is not None:
            source = places[layer]
            label = source.label if isinstance(source, MappingLayer) else None
            raise LayeredPolicyError(layer, source.path, reason, label)
    return LayeredValues(values, sources)


def read_area(area: SettingsArea) -> LayeredValues:
    """*area* read once from every layer."""
    return merged_values(area, {layer: read_source(area, layer, source) for layer, source in area.layers()})


def check_by_value_object(build: Callable[[Mapping[str, Any]], object]) -> ValueCheck:
    """A check from a value object that raises :class:`ValueError` on a refused value: *build* takes one key's value
    and the reason is the error's text."""

    def check(key: str, value: Any) -> Optional[str]:
        try:
            build({key: value})
        except ValueError as refused:
            return str(refused)
        return None

    return check


__all__ = [
    "FileLayer",
    "LayerSource",
    "MappingLayer",
    "SettingsArea",
    "ValueCheck",
    "check_by_value_object",
    "merged_values",
    "read_area",
    "read_source",
]
