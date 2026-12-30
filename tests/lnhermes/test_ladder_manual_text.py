"""Review of the ladder text chain on the skill's topic files.

The design changed two rows of the stage table, and the role guidance points at the closing order and the proof of
shared work. HOW_TO_USE.md is gone; its stage rules stand in writing-nodes.md and the two places the
guidance names are the topic files changing-records.md and shared-work.md.
"""

from __future__ import annotations

from pathlib import Path

from lncontextservice.plugin_skill import role_guidance, warm_up_manual

REFERENCES = Path(__file__).resolve().parents[2] / "src/lncontext/skills/software-design/ln-context-plugin/references"


def _bullet(stage: str) -> str:
    text = (REFERENCES / "writing-nodes.md").read_text(encoding="utf-8")
    [line] = [one for one in text.splitlines() if one.startswith(f"- **`{stage}`** — ")]
    return line


def test_the_stage_rules_read_implementation_and_integration_as_logical_work_too() -> None:
    assert "what was built, or the logical implementation: the propositions a conclusion rests on" in _bullet("implementation")
    assert "how it meshed in the real environment, or the logical proof of those propositions" in _bullet("integration")


def test_the_places_the_role_guidance_names_stand_in_the_skill() -> None:
    # 닫는 순서는 설계자 항목에 있어 역할 지침이 나른다; 그것이 가리키는 두 주제 파일이 선다.
    manual = " ".join(warm_up_manual().split()) + " " + " ".join(role_guidance().split())
    assert "(references/changing-records.md)" in manual and "references/shared-work.md)" in manual
    assert (REFERENCES / "changing-records.md").is_file() and (REFERENCES / "shared-work.md").is_file()
