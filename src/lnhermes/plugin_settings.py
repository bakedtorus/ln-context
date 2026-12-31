"""The Hermes plugin settings area — the search addresses the ln-context plugin reads from its entry in Hermes'
``config.yaml``.

The area is ``hermes_plugin``. Its keys and checks are the search area's (:data:`~lncontextservice.search_settings.
SEARCH_DEFAULTS`, :func:`~lncontextservice.search_settings.search_value_refusal`), not written again here. Its one layer
is the plugin's entry ``plugins.entries.<plugin key>`` of ``config.yaml``, read as a
:class:`~lnsettings.settings_area.MappingLayer`: the profile home's machine layer is not read.

The plugin key is the manifest's ``key`` when it is a non-empty text, else its ``name`` (:func:`plugin_key_of`).
:func:`bind_plugin_settings` declares the area when the plugin registers; :func:`plugin_settings_values` asks the
shared reader at every use, and the entry is fetched again at every ask through Hermes' own ``load_config_readonly``
(cached on the file's mtime), so an edited ``config.yaml`` stands at the next call.

An entry that is not a mapping, a key the area does not know, a value its check refuses — each stops loudly as
:class:`~lnsettings.layered_policy.LayeredPolicyError` naming the key and the ``config.yaml`` path; no default stands in.

Module boundary: :mod:`lnsettings`, the search area's declaration and the connection types it gives; the process
environment is an argument; ``hermes_cli.config`` is imported
inside the fetch only, so this module imports without Hermes.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from lncontext.search.endpoint_connection import EndpointConnection
from lncontext.search.reranker_client import HostFollowingReranker
from lncontextservice.search_settings import (
    EMBED_HOST_KEY,
    REFUSED_SEARCH_KEYS,
    RERANK_HOST_KEY,
    SEARCH_DEFAULTS,
    checked_embed_connection,
    embed_connection_of_values,
    reranker_of_values,
    search_value_refusal,
)
from lnsettings.layered_policy import LAYER_GLOBAL, LayeredPolicyError, LayeredValues
from lnsettings.settings_area import MappingLayer, SettingsArea
from lnsettings.settings_reader import shared_reader

logger = logging.getLogger(__name__)

PLUGIN_AREA_NAME = "hermes_plugin"
ConfigLoader = Callable[[], Mapping[str, Any]]


def plugin_key_of(manifest: Any) -> str:
    """The key Hermes files the plugin under: the manifest's ``key`` when it is a non-empty text, else its ``name``."""
    key = getattr(manifest, "key", None)
    if isinstance(key, str) and key:
        return key
    return str(getattr(manifest, "name"))


def entry_label(plugin_key: str) -> str:
    """How an error and a warning name the entry: ``plugins.entries.<plugin key>``."""
    return f"plugins.entries.{plugin_key}"


def _hermes_config() -> Mapping[str, Any]:
    from hermes_cli.config import load_config_readonly  # type: ignore[import-not-found]

    return load_config_readonly()


def _hermes_config_path() -> Path:
    from hermes_cli.config import get_config_path  # type: ignore[import-not-found]

    return Path(get_config_path())


def entry_fetch(plugin_key: str, config_path: Path, load: ConfigLoader) -> Callable[[], Optional[Mapping[str, Any]]]:
    """The fetch of the entry layer: ``plugins``, ``entries``, *plugin_key* looked up in turn in what *load* answers.

    A missing step is an empty entry (``None``); a step that is there and is not a mapping is refused."""
    label = entry_label(plugin_key)

    def fetch() -> Optional[Mapping[str, Any]]:
        place: Any = load()
        for step in ("plugins", "entries", plugin_key):
            if not isinstance(place, Mapping):
                raise LayeredPolicyError(LAYER_GLOBAL, config_path,
                                         f"{label} in {config_path} must be a mapping", label)
            if step not in place or place[step] is None:
                return None
            place = place[step]
        if not isinstance(place, Mapping):
            raise LayeredPolicyError(LAYER_GLOBAL, config_path, f"{label} in {config_path} must be a mapping", label)
        # A copy: the config Hermes hands out read-only is its cache, and nothing here may write it.
        return dict(place)

    return fetch


def plugin_settings_area(plugin_key: str, config_path: Path, load: ConfigLoader) -> SettingsArea:
    """The plugin area whose one layer is the entry *plugin_key* of the config *load* answers (at *config_path*)."""
    return SettingsArea(PLUGIN_AREA_NAME, SEARCH_DEFAULTS, search_value_refusal,
                        global_source=MappingLayer(entry_fetch(plugin_key, config_path, load), config_path,
                                                   entry_label(plugin_key)),
                        refused_keys=REFUSED_SEARCH_KEYS)


_bound: Optional[SettingsArea] = None
_bound_lock = threading.Lock()


def bind_plugin_settings(plugin_key: str, config_path: Optional[Path] = None,
                         load: Optional[ConfigLoader] = None) -> SettingsArea:
    """Declare the area of this plugin process (the plugin's register does it); *config_path* and *load* default to
    Hermes' own config. Answers the area."""
    global _bound
    area = plugin_settings_area(plugin_key, config_path if config_path is not None else _hermes_config_path(),
                                load if load is not None else _hermes_config)
    with _bound_lock:
        _bound = area
    logger.info("hermes plugin settings — %s in %s", entry_label(plugin_key), area.global_source.path
                if area.global_source is not None else "-")
    return area


def plugin_settings_values() -> LayeredValues:
    """The values the plugin entry gives now — refused loudly when the area was never declared in this process."""
    with _bound_lock:
        area = _bound
    if area is None:
        raise RuntimeError("the Hermes plugin settings area is not declared: the plugin's register declares it "
                           "(bind_plugin_settings) before any store is opened")
    return shared_reader(area).values()


def _value(key: str) -> Optional[str]:
    value = plugin_settings_values().values[key]
    return None if value is None else str(value).strip()


def plugin_place_text() -> str:
    """Where the entry stands, as a failure says it: ``plugins.entries.<key> in <config.yaml path>``."""
    with _bound_lock:
        area = _bound
    if area is None or not isinstance(area.global_source, MappingLayer):
        return "the Hermes plugin entry (not declared)"
    return f"{area.global_source.label} in {area.global_source.path}"


def plugin_embed_host_if_set() -> Optional[str]:
    """The embedding server address the plugin entry names now, ``None`` when it names none."""
    return _value(EMBED_HOST_KEY)


def required_plugin_embed_host() -> str:
    """The embedding server address the plugin entry names now — a loud :class:`ValueError` naming the entry's place
    when it names none."""
    host = plugin_embed_host_if_set()
    if host is None:
        raise _missing_embed_host()
    return host


def _missing_embed_host() -> ValueError:
    place = plugin_place_text()
    return ValueError(f"{EMBED_HOST_KEY} is not set: set {place.replace(' in ', f'.{EMBED_HOST_KEY} in ', 1)}")


def required_plugin_embed_connection(environ: Mapping[str, str]) -> EndpointConnection:
    """What opening a store asks: the embedding server's connection the plugin entry gives now — a loud
    :class:`ValueError` naming the entry's place when it names no address or its API key or CA bundle cannot be used
    (:func:`~lncontextservice.search_settings.checked_embed_connection`). *environ* is the process environment
    ``embed_api_key_env`` names a variable of."""
    connection = checked_embed_connection(plugin_settings_values().values, plugin_place_text(), environ)
    if connection is None:
        raise _missing_embed_host()
    return connection


def plugin_embed_connection_reader(environ: Mapping[str, str]) -> Callable[[], EndpointConnection]:
    """The reader the embedder asks at every call while the store is open (:func:`~lncontextservice.search_settings.
    embed_connection_of_values`)."""
    return embed_connection_of_values(lambda: plugin_settings_values().values, plugin_place_text(), environ,
                                      _missing_embed_host)


def plugin_reranker_following(environ: Mapping[str, str]) -> HostFollowingReranker:
    """The reranker that asks the plugin entry at every rerank (:func:`~lncontextservice.search_settings.
    reranker_of_values`)."""
    return reranker_of_values(lambda: plugin_settings_values().values, plugin_place_text(), environ)


def plugin_rerank_host_if_set() -> Optional[str]:
    """The reranker address the plugin entry names now, ``None`` when it names none."""
    return _value(RERANK_HOST_KEY)


def plugin_managed_ollama_directory_if_set() -> Optional[str]:
    """The managed ollama runtime directory the plugin entry names now, ``None`` when it names none."""
    from lncontextservice.search_settings import MANAGED_OLLAMA_DIRECTORY_KEY

    return _value(MANAGED_OLLAMA_DIRECTORY_KEY)


def reset_plugin_settings() -> None:
    """Forget the declared area (tests)."""
    global _bound
    with _bound_lock:
        _bound = None


__all__ = [
    "PLUGIN_AREA_NAME",
    "bind_plugin_settings",
    "entry_fetch",
    "entry_label",
    "plugin_embed_connection_reader",
    "plugin_embed_host_if_set",
    "plugin_key_of",
    "plugin_managed_ollama_directory_if_set",
    "plugin_place_text",
    "plugin_rerank_host_if_set",
    "plugin_reranker_following",
    "plugin_settings_area",
    "plugin_settings_values",
    "required_plugin_embed_connection",
    "required_plugin_embed_host",
    "reset_plugin_settings",
]
