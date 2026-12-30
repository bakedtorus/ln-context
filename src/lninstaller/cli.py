"""The whole installation: ``python -m lninstaller`` (global layer), ``project`` (project layer), the store commands
and the help topics, all through :func:`~lninstallbase.installer_run.run_installer`."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence, TextIO

from lncontextservice.installer.entry import PLAN as service
from lninstallbase.installer_help_topics import HELP_TOPICS, help_topic
from lninstallbase.installer_names import (
    AS_NEW_COPY,
    CODEX_EXECUTABLE_ARGUMENT,
    HELP_VERB,
    INSTALLER_MODULE,
    MAKE_OWN_STORE,
    MOVE_FROM_OLD_PLACE,
    PROJECT_VERB,
    PRUNE_INDEX_VERB,
    RECOVERY_VERB,
    RESTORE_VERB,
    REWIRE_ARGUMENT,
    STAGE_NAMES,
    STAGE_NAMES_ANSWERS,
    STAGES_VERB,
    TEMPLATE_ARGUMENT,
    USE_MAIN_STORE,
    USE_STORE,
)
from lninstallbase.installer_run import run_installer
from lninstaller.store_commands import STORE_COMMANDS

TITLE = "ln(context) installer — the global tools (once per machine)."


def usage_text() -> str:
    """The first level of the help: every command with its arguments, and one line per topic."""
    command = f"python -m {INSTALLER_MODULE}"
    topics = "\n".join(f"  {topic.name:<14}{topic.brief}" for topic in HELP_TOPICS)
    return f"""{TITLE}

usage:
  {command} [{REWIRE_ARGUMENT}] [{CODEX_EXECUTABLE_ARGUMENT} PATH]
      once per machine: registers the MCP server, the hooks and the launcher with the agents found here
  {command} {PROJECT_VERB} [{USE_MAIN_STORE} | {MAKE_OWN_STORE} | {USE_STORE} PATH]
                                 [{TEMPLATE_ARGUMENT} NAME] [{STAGE_NAMES} {"|".join(STAGE_NAMES_ANSWERS)}]
                                 [{AS_NEW_COPY} | {MOVE_FROM_OLD_PLACE}]
      once per project, in its directory: the store site and the onboarding block
  {command} {STAGES_VERB} ...        read and change the stages and roles of one store
  {command} {RESTORE_VERB} ...       pour a backup into an empty store
  {command} {RECOVERY_VERB} ...      hand another store's backup to a recovery merge
  {command} {PRUNE_INDEX_VERB}       remove old search index generations
      each prints its own usage with --help
  {command} {HELP_VERB} <topic>

topics:
{topics}
"""


def topic_details(name: str) -> str:
    """One topic's details; an unknown name is a ValueError naming the topics."""
    return help_topic(name).details()


PLAN = replace(service, global_title=TITLE, usage=usage_text, delegates=STORE_COMMANDS, topic_details=topic_details)


def main(argv: Optional[Sequence[str]] = None, sink: Optional[TextIO] = None, home: Optional[Path] = None,
         cwd: Optional[Path] = None, scripts: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None,
         platform: Optional[str] = None, seams: Optional[Mapping[str, Any]] = None,
         run_log_directory: Optional[Path] = None) -> int:
    return run_installer(PLAN, argv, sink=sink, home=home, cwd=cwd, scripts=scripts, environ=environ,
                         platform=platform, seams=seams, run_log_directory=run_log_directory)


__all__ = ["PLAN", "main", "topic_details", "usage_text"]
