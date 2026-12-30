"""The second level an agent opens stands in the plugin skill's ``references/``.

SKILL.md's «Further guidance» names each topic file, the installer's list of them is the same set, and the onboarding
bridge points at that directory.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lncontextservice.installer import project_wiring
from lncontextservice.installer.project_wiring import onboarding_block
from lninstallbase.locations import SKILL_TOPIC_FILES, InstallerLocations

REPOSITORY = Path(__file__).resolve().parents[2]
SKILL_DIRECTORY = REPOSITORY / "src/lncontext/skills/software-design/ln-context-plugin"
LEVEL_ONE_REFERENCES = {"roles.md", "hermes.md", "mcp-guide.md"}


def test_the_further_guidance_list_is_the_set_of_topic_files() -> None:
    skill = (SKILL_DIRECTORY / "SKILL.md").read_text(encoding="utf-8")
    listed = re.findall(r"`references/([a-z-]+\.md)` — ", skill.split("## Further guidance", 1)[1])
    standing = {path.name for path in (SKILL_DIRECTORY / "references").glob("*.md")} - LEVEL_ONE_REFERENCES
    assert listed == list(SKILL_TOPIC_FILES)
    assert set(listed) == standing


def test_every_topic_file_is_prose_that_names_no_manual_file() -> None:
    for name in SKILL_TOPIC_FILES:
        text = (SKILL_DIRECTORY / "references" / name).read_text(encoding="utf-8")
        assert text.startswith("# "), name
        assert "README" not in text, name


def test_the_bridge_names_the_references_directory_that_stands() -> None:
    locations = InstallerLocations.from_runtime()
    block = onboarding_block(locations.onboarding_skill(), locations.skill_references())
    [line] = [one for one in block.splitlines() if one.startswith("- **What belongs in each stage**")]
    assert f"`{locations.skill_references()}`" in line
    assert Path(locations.skill_references()).is_dir()
    assert all(path.is_file() for path in locations.skill_topic_files())


def test_a_missing_topic_file_is_a_warning_of_the_bridge_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locations = InstallerLocations.from_runtime()
    missing = tmp_path / "no-such-topic.md"
    monkeypatch.setattr(InstallerLocations, "skill_topic_files", lambda self: (missing,))
    warnings = project_wiring._notes(locations)
    assert any(f"the skill topic file is not at {missing}" in one for one in warnings)
