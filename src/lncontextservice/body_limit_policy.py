"""The project's body limit — how many characters a node body may hold in this store.


One key, ``body_max_chars``, in the settings area «body_limit». Its code default is the unset limit of 900 Korean
characters (:data:`~lncontext.body.write_thresholds.BODY_MAX_CHARS_DEFAULT`); the only layer is the local one, the file
:data:`BODY_LIMIT_FILE_NAME` beside the store. The value is an integer from 1 to the embedder's context window in tokens
(:data:`~lncontext.body.corpus_assembly.EMBED_CONTEXT_WINDOW_TOKENS`), read as the same number of Korean characters.

The one value sets the write limit of the three body-taking doors, the one-piece rule of the node index, the
confrontation query cap and the per-node quote cap. So it is read **once**, by the assembly that opens the store, and
held for the server's lifetime: the tool schema is advertised once, and a value read again mid-lifetime would let the
schema, the index and the quotes disagree. A changed file takes effect at the next start.

★**A broken file stops loudly**: a value out of range, not an integer, an unknown key or a file that is
not a JSON object raises :class:`~lnsettings.layered_policy.LayeredPolicyError` naming the layer and the path; the
default of 900 never stands in for it.

Module boundary: the settings device (:mod:`lnsettings`) and the two constants it bounds the value with. It takes the
store's path as an explicit argument and reads no environment.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping, Optional

from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lnsettings.settings_area import FileLayer, SettingsArea, read_area

logger = logging.getLogger(__name__)

BODY_LIMIT_FILE_NAME = "body_limit.json"
# This policy's settings area name.
BODY_LIMIT_AREA_NAME = "body_limit"
BODY_MAX_CHARS_KEY = "body_max_chars"
BODY_LIMIT_DEFAULTS: Mapping[str, Any] = {BODY_MAX_CHARS_KEY: BODY_MAX_CHARS_DEFAULT}


def body_limit_value_refusal(key: str, value: Any) -> Optional[str]:
    """Why *value* cannot be the body limit, or ``None`` when it stands."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= EMBED_CONTEXT_WINDOW_TOKENS:
        return f"{key} must be an integer from 1 to {EMBED_CONTEXT_WINDOW_TOKENS}, got {value!r}"
    return None


def body_limit_file(database: Optional[str]) -> Optional[Path]:
    """The local layer's file beside the store *database*; ``None`` for a store that is not a file."""
    if not database or str(database).startswith(":"):
        return None
    return Path(str(database)).resolve().parent / BODY_LIMIT_FILE_NAME


def read_body_max_chars(database: Optional[str]) -> int:
    """The body limit of the store *database*, read once from the file beside it (module doc)."""
    local = body_limit_file(database)
    area = SettingsArea(BODY_LIMIT_AREA_NAME, BODY_LIMIT_DEFAULTS, body_limit_value_refusal,
                        None, None if local is None else FileLayer(local))
    merged = read_area(area)
    value = int(merged.values[BODY_MAX_CHARS_KEY])
    logger.info("body limit %d from %s (%s)", value, merged.sources[BODY_MAX_CHARS_KEY],
                local if local is not None else "no store file")
    return value


__all__ = [
    "BODY_LIMIT_AREA_NAME",
    "BODY_LIMIT_DEFAULTS",
    "BODY_LIMIT_FILE_NAME",
    "BODY_MAX_CHARS_KEY",
    "body_limit_file",
    "body_limit_value_refusal",
    "read_body_max_chars",
]
