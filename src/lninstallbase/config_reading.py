"""config_reading — the one call that parses a configuration file the global wiring reads.

A configuration file that cannot be parsed (not JSON, not TOML, not UTF-8) is reported as «the config could not be
read». That words belong to this failure only: the installer's report used to give them to any ValueError of any
layer, so a layer that reads no config at all was reported as an unreadable config. Raising :class:`ConfigUnreadable`
at the parsing call is what lets the report tell this failure from every other one.

:class:`ConfigUnreadable` is a ValueError, so a caller that already catches ValueError (the project layer) acts as
before.
"""

from __future__ import annotations

import json
import logging
import tomllib
from pathlib import Path
from typing import Any, Dict

from lnportableio.preserved_text import decode_exact
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

# The words the installer's report gives this failure, and only this failure.
CONFIG_UNREADABLE_WORDS = "the config could not be read"


class ConfigUnreadable(ValueError):
    """A configuration file's text could not be parsed — the path and the parser's words are in the message."""


def parse_json_config(path: Path, text: str) -> Any:
    """*text* of the configuration file *path* as JSON; :class:`ConfigUnreadable` when it is not JSON."""
    try:
        return json.loads(text)
    except ValueError as unparsable:
        logger.error("config could not be read — path=%s kind=%s why=json_unparsable", path,
                     type(unparsable).__name__)
        raise ConfigUnreadable(f"{path} — {unparsable}") from unparsable


def parse_toml_config(path: Path, text: str) -> Dict[str, Any]:
    """*text* of the configuration file *path* as TOML; :class:`ConfigUnreadable` when it is not TOML."""
    try:
        return tomllib.loads(text)
    except ValueError as unparsable:
        logger.error("config could not be read — path=%s kind=%s why=toml_unparsable", path,
                     type(unparsable).__name__)
        raise ConfigUnreadable(f"{path} — {unparsable}") from unparsable


def read_config_text(path: Path) -> str:
    """The UTF-8 text of *path*; :class:`ConfigUnreadable` when it is not UTF-8. An OSError passes through."""
    try:
        return read_text(path)
    except UnicodeDecodeError as undecodable:
        raise _not_utf8(path, undecodable) from undecodable


def decode_config_bytes(path: Path, data: bytes) -> str:
    """*data*, bytes already read from the configuration file *path*, as UTF-8 text; :class:`ConfigUnreadable` when
    they are not UTF-8.

    For a caller that keeps the bytes it read (to back them up and to compare them before replacing the file) and so
    must decode that very snapshot, line endings untouched, rather than read the file a second time.
    """
    try:
        return decode_exact(data)
    except UnicodeDecodeError as undecodable:
        raise _not_utf8(path, undecodable) from undecodable


def _not_utf8(path: Path, undecodable: UnicodeDecodeError) -> ConfigUnreadable:
    """The one refusal of a configuration file that is not UTF-8, with its error line."""
    logger.error("config could not be read — path=%s why=not_utf8", path)
    return ConfigUnreadable(f"{path} — {undecodable}")
