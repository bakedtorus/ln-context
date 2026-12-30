"""The installer's help comes in two levels from one topic table.

``--help`` (and ``-h``, ``help`` without a topic) is the first level: every command form, every argument and every topic
in one line each, within 4000 characters. ``help <topic>`` prints that topic's details only. An unknown topic exits 2
with the topic list. Help runs no step and writes no run log.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

from lninstaller import cli
from lninstallbase import installer_names
from lninstallbase.installer_help_topics import HELP_TOPICS, help_topic
from lninstallbase.installer_names import DELEGATED_VERBS, HELP_VERB, PROJECT_VERB, help_command

FIRST_LEVEL_MAX_CHARS = 4000
TOPIC_ORDER = ("project", "upgrade", "agents", "embedding", "logs", "stages", "backup", "profile-home")


def _run(argv: list[str], tmp_path: Path) -> tuple[int, str]:
    sink = io.StringIO()
    code = cli.main(argv, sink=sink, home=tmp_path / "home", cwd=tmp_path, run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


def test_the_topics_stand_in_their_order_and_each_has_details() -> None:
    assert tuple(topic.name for topic in HELP_TOPICS) == TOPIC_ORDER
    for topic in HELP_TOPICS:
        assert topic.brief.strip()
        assert topic.details().strip(), topic.name


def test_the_first_level_is_short_and_names_every_argument_and_topic() -> None:
    text = cli.usage_text()
    assert len(text) <= FIRST_LEVEL_MAX_CHARS
    arguments = [value for name, value in vars(installer_names).items()
                 if name.isupper() and isinstance(value, str) and value.startswith("--")
                 and name not in {"AS_NEW_COPY", "MOVE_FROM_OLD_PLACE"}]
    assert arguments
    for argument in arguments:
        assert argument in text, argument
    for topic in HELP_TOPICS:
        assert f"  {topic.name}" in text, topic.name
    for verb in (PROJECT_VERB, HELP_VERB, *DELEGATED_VERBS):
        assert f"python -m lninstaller {verb}" in text, verb


@pytest.mark.parametrize("argv", [["--help"], ["-h"], ["help"]])
def test_the_three_doors_print_the_same_first_level(argv: list[str], tmp_path: Path) -> None:
    code, out = _run(argv, tmp_path)
    assert code == 0
    assert out == cli.usage_text()
    assert not (tmp_path / "logs").exists()


@pytest.mark.parametrize("topic", TOPIC_ORDER)
def test_help_with_a_topic_prints_only_its_details(topic: str, tmp_path: Path) -> None:
    code, out = _run(["help", topic], tmp_path)
    assert code == 0
    assert out == cli.topic_details(topic)
    assert out.startswith(help_topic(topic).details())
    assert not (tmp_path / "logs").exists()


def test_an_unknown_topic_exits_2_with_the_topic_list(tmp_path: Path) -> None:
    code, out = _run(["help", "nope"], tmp_path)
    assert code == 2
    assert "unknown topic 'nope'" in out
    for topic in TOPIC_ORDER:
        assert topic in out


def test_help_command_builds_the_command_and_refuses_a_topic_outside_the_table() -> None:
    assert help_command("stages") == "python -m lninstaller help stages"
    with pytest.raises(ValueError, match="unknown topic"):
        help_command("nope")


def test_every_installer_command_and_topic_a_topic_names_exists() -> None:
    """A topic's details name only installer verbs, arguments and topics that stand."""
    known_verbs = {PROJECT_VERB, HELP_VERB, *DELEGATED_VERBS}
    known_arguments = {value for name, value in vars(installer_names).items()
                       if name.isupper() and isinstance(value, str) and value.startswith("--")}
    names = {topic.name for topic in HELP_TOPICS}
    for topic in HELP_TOPICS:
        text = cli.topic_details(topic.name)
        for word in re.findall(r"python -m lninstaller ([^\s]+)", text):
            assert word in known_verbs or word in known_arguments, (topic.name, word)
        for word in re.findall(r"python -m lninstaller project (--[\w-]+)", text):
            assert word in known_arguments, (topic.name, word)
        for word in re.findall(r"\bhelp ([a-z][a-z-]+)", text):
            if word in {"topic", "upgrade", "agents"} or word in names:
                continue
            assert word in names, (topic.name, word)
