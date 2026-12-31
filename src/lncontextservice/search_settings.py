"""The search settings area — where ln-context's search reaches its embedding server, its reranker and its managed
ollama runtime.

The area is ``search``. Its keys are :data:`EMBED_HOST_KEY`, :data:`RERANK_HOST_KEY`,
:data:`MANAGED_OLLAMA_DIRECTORY_KEY` and, for each of the two servers, the four keys of its :class:`SearchTarget`: where
its API key comes from (``*_api_key_env`` or ``*_api_key_file``), the header that carries it (``*_api_key_header``) and
the CA bundle of its certificate (``*_ca_bundle``). None has a value of its own: an unset key is ``None``. The API key
itself never stands in the settings: ``embed_api_key`` and ``rerank_api_key`` are refused. The machine layer is ``search_settings.json`` in the
profile home (:func:`search_settings_path`); the area has no local layer. An environment isolated by its own profile
home has its own file.

Each reader asks :func:`shared_reader` at every use, so an edited file stands at the next call; a broken file is a
:class:`~lnsettings.layered_policy.LayeredPolicyError` naming the layer and the file, never the previous values.

The Hermes plugin area takes the same keys and checks through :data:`SEARCH_DEFAULTS` and
:func:`search_value_refusal`, with its own layer.

:func:`connection_from_values` turns the values into an :class:`~lncontext.search.endpoint_connection.EndpointConnection`,
reading the key's variable from the environment it is given and the key's file at every call, so a renewed key stands at
the next search. Its refusals name the place, the settings key and the remedy, never the API key.

Module boundary: :mod:`lnsettings`, :mod:`lnportableio`, the search connection and the two search clients of the core, and
the profile home type only; the process environment is an argument.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from lncontext.search.endpoint_connection import EndpointConnection, is_sendable_api_key, tls_context_of
from lncontext.search.region_embedder import EmbeddingAuthError
from lncontext.search.reranker_client import HostFollowingReranker, RerankerAuthError
from lnportableio.text_file import read_text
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


@dataclass(frozen=True)
class SearchTarget:
    """One server search reaches, by the prefix its settings keys share."""

    prefix: str

    @property
    def host_key(self) -> str:
        return f"{self.prefix}_host"

    @property
    def api_key_env_key(self) -> str:
        return f"{self.prefix}_api_key_env"

    @property
    def api_key_file_key(self) -> str:
        return f"{self.prefix}_api_key_file"

    @property
    def api_key_header_key(self) -> str:
        return f"{self.prefix}_api_key_header"

    @property
    def ca_bundle_key(self) -> str:
        return f"{self.prefix}_ca_bundle"

    @property
    def plaintext_key(self) -> str:
        """The key that would hold the API key itself — refused."""
        return f"{self.prefix}_api_key"

    def connection_keys(self) -> Tuple[str, ...]:
        return (self.api_key_env_key, self.api_key_file_key, self.api_key_header_key, self.ca_bundle_key)


EMBED_TARGET = SearchTarget("embed")
RERANK_TARGET = SearchTarget("rerank")
_TARGETS = (EMBED_TARGET, RERANK_TARGET)

SEARCH_DEFAULTS: Mapping[str, Any] = {
    EMBED_HOST_KEY: None, RERANK_HOST_KEY: None, MANAGED_OLLAMA_DIRECTORY_KEY: None,
    **{key: None for target in _TARGETS for key in target.connection_keys()},
}
# The keys that would hold an API key in plain text, each with what to write instead.
REFUSED_SEARCH_KEYS: Mapping[str, str] = {
    target.plaintext_key: (f"{target.plaintext_key} is refused: an API key does not stand in the settings in plain "
                           f"text; name the environment variable that holds it with {target.api_key_env_key}, or the "
                           f"file that holds it with {target.api_key_file_key}")
    for target in _TARGETS
}
_ENVIRONMENT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_HEADER_NAME = re.compile(r"[A-Za-z0-9-]+")

# What to do when embed_host is missing: the installer writes it, and the help topic says where each value stands.
MISSING_EMBED_HOST_ACTION = ("the global installer writes it: run the global layer again (python -m lninstaller), or "
                             "set the key in that file yourself (python -m lninstaller help embedding says what it "
                             "holds)")


def search_value_refusal(key: str, value: Any) -> Optional[str]:
    """Why *value* cannot stand for the search key *key*, ``None`` when it stands. ``None`` (JSON ``null``) is the
    unset value of every key — the code default — and stands. The refusal of a key about the API key does not repeat the
    value: a person may have put the API key itself there."""
    if key in REFUSED_SEARCH_KEYS:
        return REFUSED_SEARCH_KEYS[key]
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
    if key in (EMBED_TARGET.api_key_env_key, RERANK_TARGET.api_key_env_key):
        if not isinstance(value, str) or _ENVIRONMENT_NAME.fullmatch(value) is None:
            return (f"{key} must be the name of an environment variable (letters, digits and _, not starting with a "
                    "digit), not the API key itself")
        return None
    if key in (EMBED_TARGET.api_key_file_key, RERANK_TARGET.api_key_file_key):
        if not isinstance(value, str) or not Path(value.strip()).is_absolute():
            return f"{key} must be the absolute path of the file that holds the API key, not the API key itself"
        return None
    if key in (EMBED_TARGET.api_key_header_key, RERANK_TARGET.api_key_header_key):
        if not isinstance(value, str) or _HEADER_NAME.fullmatch(value) is None:
            return f"{key} must be an HTTP header name (letters, digits and -), not the API key itself"
        return None
    if key in (EMBED_TARGET.ca_bundle_key, RERANK_TARGET.ca_bundle_key):
        if not isinstance(value, str) or not Path(value.strip()).is_absolute():
            return f"{key} must be the absolute path of a PEM file of CA certificates, not {value!r}"
        return None
    return f"{key} is not a search setting"


def _text_of(values: Mapping[str, Any], key: str) -> Optional[str]:
    value = values[key]
    return None if value is None else str(value).strip()


def _api_key_from_environment(target: SearchTarget, name: str, place: str, environ: Mapping[str, str]) -> str:
    # No text here repeats *name*: an API key of letters, digits and _ put there by mistake passes for a variable's name.
    named = f"the environment variable {target.api_key_env_key} in {place} names"
    api_key = environ.get(name, "").strip()
    if not api_key:
        raise ValueError(f"{named} is not set or empty: set that variable in the environment that starts ln-context, or "
                         f"name a file with {target.api_key_file_key} instead ({target.api_key_env_key} takes the "
                         "variable's name, not the API key itself)")
    if not is_sendable_api_key(api_key):
        raise ValueError(f"{named} does not hold one line of printable ASCII, so it cannot be sent as an API key: set "
                         "it to the API key alone")
    return api_key


def _api_key_from_file(target: SearchTarget, path: str, place: str) -> str:
    named = f"the API key file {path} ({target.api_key_file_key} in {place})"
    try:
        api_key = read_text(path).strip()
    except OSError as unreadable:
        raise ValueError(f"{named} cannot be read ({type(unreadable).__name__}: {unreadable.strerror}): check that it "
                         "exists and that this user may read it") from unreadable
    except UnicodeDecodeError:
        # Not chained: the decoding error holds the file's bytes.
        raise ValueError(f"{named} is not UTF-8 text: write the API key alone in it, on one line") from None
    if not api_key:
        raise ValueError(f"{named} is empty: write the API key in it, on one line")
    if not is_sendable_api_key(api_key):
        raise ValueError(f"{named} does not hold one line of printable ASCII: write the API key alone in it, on one "
                         "line")
    return api_key


def connection_from_values(target: SearchTarget, values: Mapping[str, Any], place: str,
                           environ: Mapping[str, str]) -> Optional[EndpointConnection]:
    """The connection of *target* the search *values* give, ``None`` when they name no address for it.

    *place* names where the values stand (a file, or an entry of a file) and *environ* is the process environment. Two
    sources of the API key at once, a header without a source, and a source that yields no key are each a
    :class:`ValueError` naming the place and the remedy; its text never holds the API key.
    """
    host = _text_of(values, target.host_key)
    if host is None:
        return None
    variable, file = _text_of(values, target.api_key_env_key), _text_of(values, target.api_key_file_key)
    header = _text_of(values, target.api_key_header_key)
    if variable is not None and file is not None:
        raise ValueError(f"{target.api_key_env_key} and {target.api_key_file_key} are both set in {place}: the API key "
                         "has one source, so remove one of them")
    if header is not None and variable is None and file is None:
        raise ValueError(f"{target.api_key_header_key} is set in {place} without an API key to send in it: set "
                         f"{target.api_key_env_key} or {target.api_key_file_key} too, or remove it")
    api_key: Optional[str] = None
    if variable is not None:
        api_key = _api_key_from_environment(target, variable, place, environ)
    elif file is not None:
        api_key = _api_key_from_file(target, file, place)
    return EndpointConnection(host, api_key, header, _text_of(values, target.ca_bundle_key), place)


def checked_embed_connection(values: Mapping[str, Any], place: str,
                             environ: Mapping[str, str]) -> Optional[EndpointConnection]:
    """The embedding server's connection for a start: :func:`connection_from_values`, and its CA bundle is read once, so
    a key or a bundle that cannot be used is a :class:`ValueError` before anything is opened."""
    connection = connection_from_values(EMBED_TARGET, values, place, environ)
    if connection is not None:
        tls_context_of(connection, EMBED_TARGET.prefix)
    return connection


def embed_connection_of_values(values_of: Callable[[], Mapping[str, Any]], place: str, environ: Mapping[str, str],
                               missing_host: Callable[[], ValueError]) -> Callable[[], EndpointConnection]:
    """The reader the embedder asks at every call while it runs. An API key that cannot be resolved any more is an
    :class:`~lncontext.search.region_embedder.EmbeddingAuthError`: search answers from words and says why. Settings that
    cannot be read at all and a missing address (*missing_host* makes its error) stop loudly."""
    def connection() -> EndpointConnection:
        values = values_of()
        try:
            resolved = connection_from_values(EMBED_TARGET, values, place, environ)
        except ValueError as unresolved:
            raise EmbeddingAuthError(str(unresolved)) from unresolved
        if resolved is None:
            raise missing_host()
        return resolved

    return connection


def reranker_of_values(values_of: Callable[[], Mapping[str, Any]], place: str,
                       environ: Mapping[str, str]) -> HostFollowingReranker:
    """The reranker that asks *values_of* at every rerank. An API key that cannot be resolved is a
    :class:`~lncontext.search.reranker_client.RerankerAuthError`: retrieve answers without the reranker and says why.
    Settings that cannot be read at all stop loudly, as they do for the embedder."""
    def connection() -> Optional[EndpointConnection]:
        values = values_of()
        try:
            return connection_from_values(RERANK_TARGET, values, place, environ)
        except ValueError as unresolved:
            raise RerankerAuthError(str(unresolved)) from unresolved

    return HostFollowingReranker(connection, f"{RERANK_HOST_KEY} is not set in {place}")


def search_settings_path(home: "ProfileHome") -> Path:
    """The machine layer of the search area in the profile home *home* — whether it exists or not."""
    return home.root() / SEARCH_SETTINGS_FILE_NAME


def search_settings_area(home: "ProfileHome") -> SettingsArea:
    """The search area whose machine layer is ``search_settings.json`` in *home*."""
    return SettingsArea(SEARCH_AREA_NAME, SEARCH_DEFAULTS, search_value_refusal,
                        global_source=FileLayer(search_settings_path(home)),
                        refused_keys=REFUSED_SEARCH_KEYS)


def _values(home: "ProfileHome") -> Mapping[str, Any]:
    return shared_reader(search_settings_area(home)).values().values


def _value(home: "ProfileHome", key: str) -> Optional[str]:
    return _text_of(_values(home), key)


def embed_host_if_set(home: "ProfileHome") -> Optional[str]:
    """The embedding server address the file in *home* names now, ``None`` when it names none."""
    return _value(home, EMBED_HOST_KEY)


def required_embed_host(home: "ProfileHome") -> str:
    """The embedding server address the file in *home* names now — a loud :class:`ValueError` naming the file and the
    key when it names none; no address is invented."""
    host = embed_host_if_set(home)
    if host is None:
        raise _missing_embed_host(home)
    return host


def _missing_embed_host(home: "ProfileHome") -> ValueError:
    return ValueError(f"{EMBED_HOST_KEY} is not set in {search_settings_path(home)}; it has no default that can be "
                      f"invented — {MISSING_EMBED_HOST_ACTION}")


def required_embed_connection(home: "ProfileHome", environ: Mapping[str, str]) -> EndpointConnection:
    """What a start asks: the embedding server's connection the file in *home* gives now — a loud :class:`ValueError`
    when it names no address (:func:`required_embed_host`) or its API key or CA bundle cannot be used
    (:func:`checked_embed_connection`)."""
    connection = checked_embed_connection(_values(home), str(search_settings_path(home)), environ)
    if connection is None:
        raise _missing_embed_host(home)
    return connection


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


def embed_connection_reader(home: "ProfileHome", environ: Mapping[str, str]) -> Callable[[], EndpointConnection]:
    """A reader the real embedder asks at every call: the connection the file in *home* gives then
    (:func:`embed_connection_of_values`)."""
    return embed_connection_of_values(lambda: _values(home), str(search_settings_path(home)), environ,
                                      lambda: _missing_embed_host(home))


def reranker_following(home: "ProfileHome", environ: Mapping[str, str]) -> HostFollowingReranker:
    """The reranker that asks the file in *home* at every rerank (:func:`reranker_of_values`); with no address,
    retrieve answers without it and the warning names the file."""
    return reranker_of_values(lambda: _values(home), str(search_settings_path(home)), environ)


def search_settings_given(home: "ProfileHome") -> Mapping[str, Any]:
    """The keys the file in *home* sets, in the file's own order (for a writer that compares before it writes)."""
    return shared_reader(search_settings_area(home)).layer_values(LAYER_GLOBAL)


__all__ = [
    "EMBED_HOST_KEY",
    "EMBED_TARGET",
    "MANAGED_OLLAMA_DIRECTORY_KEY",
    "MISSING_EMBED_HOST_ACTION",
    "REFUSED_SEARCH_KEYS",
    "RERANK_HOST_KEY",
    "RERANK_TARGET",
    "SEARCH_AREA_NAME",
    "SEARCH_DEFAULTS",
    "SEARCH_SETTINGS_FILE_NAME",
    "SearchTarget",
    "checked_embed_connection",
    "connection_from_values",
    "embed_connection_of_values",
    "embed_connection_reader",
    "embed_host_if_set",
    "embed_host_reader",
    "managed_ollama_directory_if_set",
    "required_embed_connection",
    "required_embed_host",
    "reranker_following",
    "reranker_of_values",
    "rerank_host_if_set",
    "search_settings_area",
    "search_settings_given",
    "search_settings_path",
    "search_value_refusal",
]
