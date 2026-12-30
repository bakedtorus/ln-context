"""Text that sends a reader on points at the installer's help, not at a README section.

The help command is built by ``help_command`` wherever the code may import it; text in a package that may not (the
store core) or in a file (the topic files themselves) writes the command out. Either way the
topic it names must stand in the help table, so a gate reads every ``lninstaller help <topic>`` under
``src``. No text under them points at a README section.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lninstallbase.installer_help_topics import HELP_TOPICS
from lninstallbase.installer_names import help_command

REPOSITORY = Path(__file__).resolve().parents[2]
SUFFIXES = {".py", ".md", ".txt", ".json"}
NAMED_TOPIC = re.compile(r"lninstaller help ([a-z][a-z-]*)")
README_SECTION = re.compile(r"README(?: section)? \d|README\.md#")


def _texts() -> list[tuple[str, str]]:
    found = []
    for root in ("src",):
        for path in sorted((REPOSITORY / root).rglob("*")):
            if path.is_file() and path.suffix in SUFFIXES and ".egg-info" not in path.as_posix() \
                    and "__pycache__" not in path.parts:
                found.append((path.relative_to(REPOSITORY).as_posix(), path.read_text(encoding="utf-8")))
    return found


def test_every_help_topic_a_text_names_stands_in_the_table() -> None:
    topics = {topic.name for topic in HELP_TOPICS}
    named = {(where, topic) for where, text in _texts() for topic in NAMED_TOPIC.findall(text)}
    assert named, "the gate reads nothing"
    assert sorted((where, topic) for where, topic in named if topic not in topics) == []


def test_no_text_points_at_a_readme_section() -> None:
    assert [where for where, text in _texts() if README_SECTION.search(text)] == []


def test_help_command_refuses_a_topic_outside_the_table() -> None:
    assert help_command("stages") == "python -m lninstaller help stages"
    with pytest.raises(ValueError, match="unknown topic"):
        help_command("no-such-topic")
