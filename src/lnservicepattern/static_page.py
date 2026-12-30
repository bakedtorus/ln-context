"""A static page a network ingress serves without a credential.

A service that a browser opens gives its page as a :class:`StaticPage`: flat file names to :class:`StaticFile`
values (a content type and the bytes), with one of them the index. The network ingress answers ``GET /<route>/`` with
the index and ``GET /<route>/<name>`` with that file, before and without any credential check, because the page holds
no secret: everything the page does after loading goes through the service's doors, each judged by its credential as
before. The file names are one flat level — no ``/``, no ``..``, nothing empty or edge-spaced — so a request can name
no other file; a wrong shape is refused when the value is built (:class:`~lnservicepattern.service_settings.
ServiceSettingsError`). A file whose bytes follow a value that changes while the page stands open stands in ``computed`` as a function made at each ``GET``.

Module boundary: values only; the settings' error type is its one import.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from lnservicepattern.service_settings import ServiceSettingsError

DEFAULT_INDEX = "index.html"


@dataclass(frozen=True)
class StaticFile:
    """One file of a static page: its content type and its bytes."""

    content_type: str
    body: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.content_type, str) or not self.content_type.strip():
            raise ServiceSettingsError(f"a static file needs a content type, got {self.content_type!r}")
        if not isinstance(self.body, bytes):
            raise ServiceSettingsError("a static file's body has to be bytes")


@dataclass(frozen=True)
class StaticPage:
    """The files of one page by flat name, and the name of its index."""

    files: Mapping[str, StaticFile]
    index: str = DEFAULT_INDEX
    # The page's Content-Security-Policy when the ingress's own does not suit it.
    content_security_policy: str | None = None
    # The files made at each GET, by flat name, apart from ``files``.
    computed: Mapping[str, Callable[[], StaticFile]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, value in self.files.items():
            if not _flat_name(name):
                raise ServiceSettingsError(f"a static file name has to be one flat name without '/', '..' or edge "
                                           f"spaces, got {name!r}")
            if not isinstance(value, StaticFile):
                raise ServiceSettingsError(f"static file {name!r} has to be a StaticFile")
        for name, make in self.computed.items():
            if not _flat_name(name) or name in self.files:
                raise ServiceSettingsError(f"a computed static file name has to be one flat name no fixed file has, "
                                           f"got {name!r}")
            if not callable(make):
                raise ServiceSettingsError(f"computed static file {name!r} has to be a function")
        if self.index not in self.files:
            raise ServiceSettingsError(f"the static page's index {self.index!r} is not one of its files")

    def lookup(self, name: str) -> StaticFile | None:
        """The file *name* names — the index for an empty name — or ``None``. A computed file is made now; one whose
        function answers no :class:`StaticFile` is :class:`ServiceSettingsError`."""
        make = self.computed.get(name)
        if make is None:
            return self.files.get(self.index if name == "" else name)
        made = make()
        if not isinstance(made, StaticFile):
            raise ServiceSettingsError(f"computed static file {name!r} answered {type(made).__name__}, not a "
                                       "StaticFile")
        return made


def _flat_name(name: object) -> bool:
    return (isinstance(name, str) and bool(name) and name.strip() == name and "/" not in name and "\\" not in name
            and name not in (".", "..") and ".." not in name)


__all__ = ["DEFAULT_INDEX", "StaticFile", "StaticPage"]
