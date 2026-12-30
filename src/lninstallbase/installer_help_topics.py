"""installer_help_topics — the installer's help, gathered in one table.

The installer is where a person or an agent learns how to install, configure and repair ln-context:
``python -m lninstaller --help`` gives every argument and every topic in one line each, and
``python -m lninstaller help <topic>`` gives one topic's details and examples. This module holds the topics: a row is
its name, its one-line brief and its detail text, and the detail text is the file ``help_topics/<name>.txt`` beside
this module (package data). Every help text the installer prints comes from here; a new topic is a new row and a new
file here, never a paragraph written where it is printed.

Module boundary: standard library only. It knows no installer step and no other module of ln-context; the installer
entry (:mod:`lninstallbase.installer_run`) and the whole installation (:mod:`lninstaller.cli`) read it.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Tuple

from lnportableio.text_file import read_text


@dataclass(frozen=True)
class HelpTopic:
    """One topic of the installer's help: its name, its one-line brief, and the file its details stand in."""

    name: str
    brief: str

    def details(self) -> str:
        """The topic's detail text — the file beside this module; a missing file fails loudly (it ships with us)."""
        return read_text(Path(str(resources.files(__package__).joinpath("help_topics", f"{self.name}.txt"))))


# The topics, in the order the first level lists them.
HELP_TOPICS: Tuple[HelpTopic, ...] = (
    HelpTopic("project", "the project command, worktrees and where a project's record belongs"),
    HelpTopic("upgrade", "what to run after new code arrives, and --rewire when the checkout or Python moves"),
    HelpTopic("agents", "what differs for Claude Code, Codex, Antigravity CLI, Hermes and Windows"),
    HelpTopic("embedding", "the embedding server and reranker search uses, and the search settings file that names them"),
    HelpTopic("logs", "where the installer, the server, and the hooks write what went wrong"),
    HelpTopic("stages", "a store's stage definition: export, preview, apply"),
    HelpTopic("backup", "the text backup in git, restoring a lost store, merging a split store"),
    HelpTopic("profile-home", "where this environment keeps its settings, and its runtime area"),
)


def help_topic(name: str) -> HelpTopic:
    """The topic of that name — a name outside the table is a ValueError naming the topics."""
    for topic in HELP_TOPICS:
        if topic.name == name:
            return topic
    raise ValueError(f"unknown topic {name!r} — topics: {', '.join(topic.name for topic in HELP_TOPICS)}")


__all__ = ["HELP_TOPICS", "HelpTopic", "help_topic"]
