"""write_machine_value — the installer's one way to set a key in an area's machine layer file.

Only an installer writes a settings file; every other module only reads. The writer takes the
area's own declaration, so a key the area does not know and a value its check refuses are refused here, before any
byte is written, with the same reason a reader would give. It reads the machine layer as the reader reads it (a
broken file is refused the same way and is left as it is), sets the one key, keeps every other key and its order, and
replaces the file through a temporary file in the same directory (:func:`lnportableio.replacing_file.replace_text`),
so a reader sees either the old file or the new one. The file and its directory are made when absent, the file with
mode 0600.

Module boundary: :mod:`lnsettings` and the :mod:`lnportableio` leaf only.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnsettings.layered_policy import LAYER_GLOBAL, LayeredPolicyError, read_layer
from lnsettings.settings_area import FileLayer, SettingsArea

logger = logging.getLogger(__name__)


def write_machine_value(area: SettingsArea, key: str, value: Any) -> Path:
    """Set *key* to *value* in *area*'s machine layer file and answer the file's path (module doc).

    Raises :class:`ValueError` when the area's machine layer is not a file, the key is unknown or the check refuses the
    value, and :class:`~lnsettings.layered_policy.LayeredPolicyError` when the file stands broken.
    """
    source = area.global_source
    if not isinstance(source, FileLayer):
        raise ValueError(f"settings area {area.area_name}: its machine layer is not a file, nothing to write")
    if key not in area.known():
        raise ValueError(f"settings area {area.area_name}: {key} is not one of its keys {sorted(area.known())}")
    reason = area.check(key, value)
    if reason is not None:
        raise ValueError(f"settings area {area.area_name}: {reason}")
    path = Path(source.path)
    current = read_layer(LAYER_GLOBAL, path, area.known(), area.max_bytes)
    updated = dict(current)
    updated[key] = value
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    replace_text(path, json.dumps(updated, indent=2, ensure_ascii=False) + "\n", durability=DURABILITY_NONE,
                 mode=0o600)
    logger.info("settings written — area=%s key=%s file=%s", area.area_name, key, path)
    return path


__all__ = ["LayeredPolicyError", "write_machine_value"]
