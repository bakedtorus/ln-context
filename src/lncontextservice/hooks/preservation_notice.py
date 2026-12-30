"""PreservationNotice — ``PreCompact`` 가 압축기에게 내는 **보존 지시**.

자매인 :class:`~lncontextservice.hooks.session_supply_notice.SessionSupplyNotice` 와 재료는
같고 화행이 다르다:

| 자리 | 언제 | 무엇을 말하나 |
|---|---|---|
| ``SessionStart`` | 세션이 **열릴 때** | *"지금 좌표가 이렇다"* — 정보 |
| ★이 자리(``PreCompact``) | 대화가 **접힐 때** | *"이건 요약에서 지우지 마라"* — 지시 |

★**CC 무대의 번역**: 이 무대에서는 창을 우리가 다시 쓸 수 없다. 호스트가 요약을
만들고 우리는 그 앞에 한 번 말할 기회를 얻을 뿐이다. 그래서 «문서화 경계 prune»은
**지시**로 번역된다 — «마지막 문서화 이후는 원형 보존, 그 앞은 눕힌 항목 지칭으로».

★**경계는 압축기가 찾는다**: 지시문이 **앵커**(등재류 도구 이름)를 명시하고, 그
호출을 대화에서 찾는 일은 압축기가 한다. 우리가 시각을 계산해 «몇 시 이후»로
적으면, 그 시각과 압축기가 보는 대화의 좌표계가 다르므로 지시가 겉돈다. 이름은
대화 안에 문자 그대로 있으므로 좌표계가 하나다.

★**등재가 없던 세션은 그 항이 성립하지 않는다**: 그때는 경계가 없으므로 접을 앞
구간도 없다. 훅은 전사를 읽지 않아 그 사실을 미리 모르므로(그것이 이 자리의 알려진
경계다), 지시문이 그 조건을 **조건절로** 나른다 — 앵커를 못 찾은 압축기는 그 항을
건너뛰고 기본 동작으로 접는다. 실패가 아니라 후퇴다.

★**done/완료 판정을 싣지 않는다**: 보존 재료로 동반하는 것은 **열린 일**뿐이다.
요약 안에 «끝났다»가 한 줄 박히면 그 줄은 다음 세대의 전제가 되어, 아무도 그 일을
다시 검증하지 않는다 — 거짓 확신이 검증을 막는다.

★**평문만 낸다**: 실측(계승 무대)으로 요약문 안에 들어가는 채널은 평문 stdout
하나이고, ``hookSpecificOutput.additionalContext`` 로 내면 JSON이 원문 텍스트로
대화에 눕기만 한다.

★**덧붙임이지 대체가 아니다**: 사용자가 ``/compact <문구>`` 로 준
``custom_instructions`` 는 호스트가 이미 요약기에 건넨다. 우리가 그것을 되풀이하면
같은 말이 두 번 실려 가중치가 이중이 된다 — 우리는 우리 것만 말한다.
"""

from __future__ import annotations

from typing import List, Tuple

from lncontextservice.hooks.supply_material import SupplyMaterial
from lncontext.interface_text import text

# 문서화의 앵커 — 이 이름들이 대화에 문자 그대로 있다. MCP 도구는 호스트 전사에서
# ``mcp__<서버>__<이름>`` 꼴로도 나타나므로 지시문이 두 꼴을 함께 말한다.
REGISTRATION_ANCHORS: Tuple[str, ...] = (
    "commit_draft",
    "modify_and_commit_draft",
    "commit_draft_as_verdict",
    "modify_and_commit_draft_as_verdict",
    # 명사·컨셉의 다듬은 확정도 node를 세운다.
    "modify_and_commit_noun_draft",
    "modify_and_commit_concept_draft",
    "supersede_node_by_newer_leaf",
    # node 둘을 세우는 split도 저장소를 바꾸는 기록이다.
    "split_node_by_chunks",
    # 반성의 결론 인수를 기존 인용에 표시하는 문도 저장소를 바꾸는 기록이다.
    "mark_citation_as_reflection_followup",
    # 일의 판단 원장을 쓰는 문 넷도 저장소를 바꾸는 기록이다.
    "claim_parent_coverage",
    "set_node_priority",
    "defer_node_until",
    "cancel_node_deferral",
    "close_node_as_legacy",
    "mark_citation_as_takeover",
    # 프로젝트 사이 메시지 보내기도 저장소를 바꾸는 기록이다.
    "send_project_message",
    "export_to_backup",
    # 이름이 갈리기 전 전사와 압축 경계를 잃지 않는 유산 앵커 — 옛 전사에는 이
    # 이름들이 문자 그대로 남아 있고, 지우면 그 대화에서 경계가 사라진다.
    "register_reserved_item",
    "register_edited_item",
    "register_item",
    "supersede_with_existing",
    "export_backup",
    # 0.3이 세웠다가 내린 두 문 — 같은 이유로 앵커는 남는다.
    "amend_resolved_node",
    "delete_leaf",
)

# 문면은 카탈로그의 ``hook.preservation.*`` 다 — 여기 사는 것은 키뿐이다.
# ``BOUNDARY_INSTRUCTION`` 만 자리표시자를 쥐므로 부르는 자리에서 짓는다.
HEADER = text("hook.preservation.header")
FOLD_INSTRUCTION = text("hook.preservation.fold")
MATERIAL_INSTRUCTION = text("hook.preservation.material")
NO_MATERIAL_NOTE = text("hook.preservation.no_material")


class PreservationNotice:
    """재료 한 벌 → 압축기에게 줄 평문 지시."""

    def __init__(self, material: SupplyMaterial) -> None:
        self._material = material

    def text(self) -> str:
        """보존 지시 평문.

        ★**지도가 비어도 침묵하지 않는다** — 자매와 갈리는 자리다. 경계 지시
        두 항(1·2)은 지도와 무관하게 성립하고, 그 둘이야말로 이 무대에서 창을
        줄이는 유일한 계산이다. 지도가 없다고 함께 삼키면 «등재가 없던 세션»이
        곧 «보존 지시 없는 압축»이 되어, 가장 재료가 날것인 세션에서 지시가
        사라진다.
        """
        anchors = " · ".join(REGISTRATION_ANCHORS)
        sections: List[str] = [
            HEADER,
            text("hook.preservation.boundary", anchors=anchors),
            FOLD_INSTRUCTION,
        ]
        if self._material.has_open_work():
            sections.append(MATERIAL_INSTRUCTION)
            sections.append(self._material.open_work)
            if self._material.boundary:
                sections.append(self._material.boundary)
        else:
            sections.append(NO_MATERIAL_NOTE)
        sections.extend(self._material.notes)
        return "\n\n".join(sections)
