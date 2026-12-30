"""The search settings area — where ln-context's search reaches its embedding server, its reranker and its managed
ollama runtime.

The area is ``search``. Its keys are :data:`EMBED_HOST_KEY`, :data:`RERANK_HOST_KEY` and
:data:`MANAGED_OLLAMA_DIRECTORY_KEY`, none with a value of its own: an unset key is ``None``. The first two must be an
``http`` or ``https`` URL with a host, the third an absolute path. The machine layer is ``search_settings.json`` in the
profile home (:func:`search_settings_path`); the area has no local layer. An environment isolated by its own profile
home has its own file.

Each reader asks :func:`shared_reader` at every use, so an edited file stands at the next call; a broken file is a
:class:`~lnsettings.layered_policy.LayeredPolicyError` naming the layer and the file, never the previous values.

The Hermes plugin area takes the same keys and checks through :data:`SEARCH_DEFAULTS` and
:func:`search_value_refusal`, with its own layer.

Module boundary: :mod:`lnsettings`, the reranker client, and the profile home type only.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from lncontext.search.reranker_client import HostFollowingReranker
from lnsettings.layered_policy import LAYER_GLOBAL
from lnsettings.settings_area import FileLayer, SettingsArea
from lnsettings.settings_reader import shared_reader

if TYPE_CHECKING:
    from lncontextservice.access.profile_home import ProfileHome

SEARCH_AREA_NAME = "search"
EMBED_HOST_KEY = "embed_host"
RERANK_HOST_KEY = "rerank_host"
MANAGED_OLLAMA_DIRECTORY_KEY = "managed_ollama_directory"
SEARCH_SETTINGS_FILE_NAME = "search_settings.json"
SEARCH_DEFAULTS: Mapping[str, Any] = {EMBED_HOST_KEY: None, RERANK_HOST_KEY: None, MANAGED_OLLAMA_DIRECTORY_KEY: None}

# What to do when embed_host is missing: the installer writes it, and the help topic says where each value stands.
MISSING_EMBED_HOST_ACTION = ("the global installer writes it: run the global layer again (python -m lninstaller), or "
                             "set the key in that file yourself (python -m lninstaller help embedding says what it "
                             "holds)")


def search_value_refusal(key: str, value: Any) -> Optional[str]:
    """Why *value* cannot stand for the search key *key*, ``None`` when it stands. ``None`` (JSON ``null``) is the
    unset value of every key — the code default — and stands."""
    if key in SEARCH_DEFAULTS and value is None:
        return None
    if key in (EMBED_HOST_KEY, RERANK_HOST_KEY):
        if not isinstance(value, str):
            return f"{key} must be a string URL, not {value!r}"
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return f"{key} must be an http or https URL with a host, not {value!r}"
        return None
    if key == MANAGED_OLLAMA_DIRECTORY_KEY:
        if not isinstance(value, str) or not value.strip():
            return f"{key} must be a non-empty string path, not {value!r}"
        if not Path(value.strip()).is_absolute():
            return f"{key} must be an absolute path, not {value!r}"
        return None
    return f"{key} is not a search setting"


def search_settings_path(home: "ProfileHome") -> Path:
    """The machine layer of the search area in the profile home *home* — whether it exists or not."""
    return home.root() / SEARCH_SETTINGS_FILE_NAME


def search_settings_area(home: "ProfileHome") -> SettingsArea:
    """The search area whose machine layer is ``search_settings.json`` in *home*."""
    return SettingsArea(SEARCH_AREA_NAME, SEARCH_DEFAULTS, search_value_refusal,
                        global_source=FileLayer(search_settings_path(home)))


def _value(home: "ProfileHome", key: str) -> Optional[str]:
    value = shared_reader(search_settings_area(home)).values().values[key]
    return None if value is None else str(value).strip()


def embed_host_if_set(home: "ProfileHome") -> Optional[str]:
    """The embedding server address the file in *home* names now, ``None`` when it names none."""
    return _value(home, EMBED_HOST_KEY)


def required_embed_host(home: "ProfileHome") -> str:
    """The embedding server address the file in *home* names now — a loud :class:`ValueError` naming the file and the
    key when it names none; no address is invented."""
    host = embed_host_if_set(home)
    if host is None:
        raise ValueError(f"{EMBED_HOST_KEY} is not set in {search_settings_path(home)}; it has no default that can be "
                         f"invented — {MISSING_EMBED_HOST_ACTION}")
    return host


def rerank_host_if_set(home: "ProfileHome") -> Optional[str]:
    """The reranker address the file in *home* names now, ``None`` when it names none (search runs without it)."""
    return _value(home, RERANK_HOST_KEY)


def managed_ollama_directory_if_set(home: "ProfileHome") -> Optional[str]:
    """The managed ollama runtime directory the file in *home* names now, ``None`` when it names none."""
    return _value(home, MANAGED_OLLAMA_DIRECTORY_KEY)


def embed_host_reader(home: "ProfileHome") -> Callable[[], str]:
    """A reader the real embedder asks at every call: the address the file in *home* names then
    (:func:`required_embed_host`)."""
    return lambda: required_embed_host(home)


def reranker_following(home: "ProfileHome") -> HostFollowingReranker:
    """The reranker that asks the file in *home* at every rerank; with no address, retrieve answers without it and
    the warning names the file."""
    return HostFollowingReranker(lambda: rerank_host_if_set(home),
                                 f"{RERANK_HOST_KEY} is not set in {search_settings_path(home)}")


def search_settings_given(home: "ProfileHome") -> Mapping[str, Any]:
    """The keys the file in *home* sets, in the file's own order (for a writer that compares before it writes)."""
    return shared_reader(search_settings_area(home)).layer_values(LAYER_GLOBAL)


__all__ = [
    "EMBED_HOST_KEY",
    "MANAGED_OLLAMA_DIRECTORY_KEY",
    "MISSING_EMBED_HOST_ACTION",
    "RERANK_HOST_KEY",
    "SEARCH_AREA_NAME",
    "SEARCH_DEFAULTS",
    "SEARCH_SETTINGS_FILE_NAME",
    "embed_host_if_set",
    "embed_host_reader",
    "managed_ollama_directory_if_set",
    "required_embed_host",
    "reranker_following",
    "rerank_host_if_set",
    "search_settings_area",
    "search_settings_given",
    "search_settings_path",
    "search_value_refusal",
]
