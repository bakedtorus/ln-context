"""search_settings_step — the installer writes the default embedding address when the search settings file names none.

The search area (:mod:`lncontextservice.search_settings`) has no address of its own in code: search reads
``search_settings.json`` in the profile home. This step gives a fresh machine its first value,
:data:`DEFAULT_EMBED_HOST` — a local ollama — and never touches a value that stands there: the address is the person's.

The step stands before the host wiring, so the MCP server a later step starts reads the file this step wrote.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Mapping, Tuple

from lncontextservice.access.profile_selector import select_profile_home
from lncontextservice.search_settings import (
    EMBED_HOST_KEY,
    search_settings_area,
    search_settings_given,
    search_settings_path,
)
from lninstallbase import progress
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.installer_run import GLOBAL_LAYER, GlobalRun, GlobalStep, raised_outcome, reported
from lninstallbase.step_failure import step_failure_why
from lnsettings.machine_value_writer import write_machine_value

logger = logging.getLogger(__name__)

WHERE = "search settings"
DEFAULT_EMBED_HOST = "http://localhost:11434"


def search_settings_outcome(environ: Mapping[str, str], home: Path) -> InstallOutcome:
    """The one line of the step: the default written, or the standing address left as it is."""
    profile_home = select_profile_home(environ, home).home
    path = search_settings_path(profile_home)
    standing = search_settings_given(profile_home).get(EMBED_HOST_KEY)
    if standing is not None:
        return InstallOutcome.unchanged(WHERE, f"{EMBED_HOST_KEY} is {standing} in {path}")
    write_machine_value(search_settings_area(profile_home), EMBED_HOST_KEY, DEFAULT_EMBED_HOST)
    return InstallOutcome.wrote(WHERE, f"{EMBED_HOST_KEY} {DEFAULT_EMBED_HOST} in {path}",
                                ("the default address of a local ollama; change it in that file",))


def _search_settings(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    progress.step_began(WHERE)
    try:
        outcome = search_settings_outcome(run.environ, run.home)
    except Exception as raised:
        logger.error("%s layer failed — layer=%s kind=%s why=%s", GLOBAL_LAYER, WHERE, type(raised).__name__,
                     step_failure_why(raised), exc_info=True)
        outcome = raised_outcome(WHERE, raised)
    return (reported(outcome),)


SEARCH_SETTINGS_STEP = GlobalStep(WHERE, _search_settings)

__all__ = ["DEFAULT_EMBED_HOST", "SEARCH_SETTINGS_STEP", "WHERE", "search_settings_outcome"]
