"""The injected text must carry the duty to read an open reflection, not just its closing mechanism."""

from lncontext.interface_text import text
from lncontextservice.plugin_skill import role_guidance


def test_injected_manual_gives_open_reflections_next_work_and_header_does_not_deny_followups():
    # 역할 지침은 역할을 선언할 때 나간다 — 세션 매뉴얼이 아니라 그 글이 설계자의 의무를 나른다.
    for manual in (role_guidance(),):
        designer = manual.split("**Designer**", 1)[1].split("**Implementer and tester**", 1)[0]
        assert "Every reflection without a verdict is on your agenda" in designer
        assert "design the next work: what was not done" in designer
        assert "its scope and the condition that finishes it" in designer
        assert "followed_up_reflection_nos" in designer
        assert "when the work takes over all of it" in designer
    assert "the only way a leaf closes" not in text("hook.supply.open_work_header").lower()
