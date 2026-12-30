"""RoleGate — 쓰기 문과 역할 경계 판정 사이의 얇은 seam.

쓰기 문은 이 자리 하나만 부른다: 쓰려는 stage·부모 번호·verdict 유무를 주면 이 자리가 호출자가 선언한 역할
(:class:`RoleSlot` — 호출 귀속이 고른 칸)을 지금 판의 역할로 풀고 부모의 stage(행 하나 조회)를 모아 순수 판정
(:mod:`~lncontext.body.role_boundary`)을 부르고, 거절이면 ``FIX_ARGUMENT``(expected = 그 stage 를 쓰는 역할의 이름)로
옮긴다. 저장소의 강도 설정(:class:`RolePolicy`)은 역할 변경의 판정에만 든다.

역할을 선언하는 문(``declare_roles``)의 판정도 여기서 옮긴다 — 이름은 표면의 입구가 식별자로 바꾸었고,
변경 규칙은 순수 판정이 진다. 판에서 사라진 역할은 미선언으로 읽힌다.

★**강도 설정은 사람의 자리다**: 저장소 옆 ``role_policy.json`` 의
``boundary`` 하나(``warn`` 기본 · ``refuse``)이고 MCP 문으로는 바꿀 수 없다. 파일이
없으면 ``warn`` 이고, 있는데 꼴·키·값이 틀리면 조용히 기본값으로 접지 않고 크게
실패한다(:class:`~lncontextservice.hooks.reminder_policy.ReminderPolicy` 와 같은 선례) —
그 예외는 문의 사고 경계가 ``internal_fault`` 로 드러낸다.

declare_roles 의 설명이 안내하는 정책도 여기서 읽는다 —
:func:`announced_role_policy` 가 카탈로그가 설명을 지을 때 한 번 읽어 ``warn``·``refuse``·
``unknown``(저장소 없음)·``unreadable``(파일이 깨짐) 가운데 하나를 답하고, 깨진 파일은
기동을 막지 않고 error 로그로 띄운다. 문의 호출은 그 값을 받아 지금 정책과 견주고, 다르면
``role_policy_changed`` 고지(통과)나 거절의 두 값(``role_change_needs_clear``)으로 알린다.

의존은 쓰기 문 → 이 seam → 역할 판정 → stage 작업 한 방향이다. 이 모듈과 판정
모듈을 빼면 조립의 한 줄(:class:`~lncontextservice.surface.service_assembly.SurfaceParts`)
만 함께 빠지고, 쓰기 문은 seam 없이(판정 없이) 그대로 돈다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.notice import Notice
from lncontext.body.refusal import Refusal
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.role_boundary import (
    BASIS_UNDECLARED,
    BASIS_VERDICT_OUTSIDE,
    BOUNDARY_REFUSE,
    BOUNDARY_TOKENS,
    BOUNDARY_WARN,
    CHANGE_CHANGED,
    CHANGE_REFUSED,
    CHANGE_SET,
    CHANGE_UNCHANGED,
    REFUSE,
    judge,
    judge_change,
)
from lncontext.body.role_table import RoleId, RoleSet
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_retirement import unspoken_stages
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    NOTICE_ROLE_POLICY_CHANGED,
    REASON_ROLE_CHANGE_NEEDS_CLEAR,
    REMEDY_CLEAR,
    ROLE_POLICY_ANNOUNCED_UNKNOWN,
    ROLE_POLICY_ANNOUNCED_UNREADABLE,
    TOOL_DECLARE_ROLES,
    VALUE_PREVIOUS_ROLE_NAMES,
)
from lncontextservice.designer_asking_policy import DesignerAskingPolicy
from lncontextservice.surface.designer_asking import DESIGNER_ASKING_POLICY, asking_row, designs
from lncontextservice.surface.stage_guides import STAGE_GUIDES, grouped, guide_rows, guides_of
from lncontextservice.surface.session_writes import RoleSlot
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lnsettings.settings_area import FileLayer, SettingsArea, check_by_value_object
from lnsettings.settings_reader import shared_reader

logger = logging.getLogger(__name__)

ROLE_POLICY_NAME = "role_policy.json"
ROLE_POLICY_KEY = "boundary"
# 역할 정책의 설정 구역 이름.
ROLE_POLICY_AREA_NAME = "role_policy"
# 설정 파일의 크기 상한 — 키 하나짜리 파일이다.
ROLE_POLICY_MAX_BYTES = 4096

# 역할 밖의 거절은 판정 근거마다 제 경우다 — 대처가 다르다.
_OUTSIDE_CASES = {
    BASIS_UNDECLARED: "role_unset",
    BASIS_VERDICT_OUTSIDE: "role_verdict_outside",
}


@dataclass(frozen=True)
class RolePolicy:
    """역할 경계의 강도 — 저장소 설정 하나."""

    boundary: str = BOUNDARY_WARN

    def __post_init__(self) -> None:
        if self.boundary not in BOUNDARY_TOKENS:
            raise ValueError(
                f"{ROLE_POLICY_NAME}: {ROLE_POLICY_KEY} must be one of "
                f"{BOUNDARY_TOKENS}, got {self.boundary!r}"
            )

    @classmethod
    def beside(cls, database_path: Optional[str]) -> "RolePolicy":
        """저장소 옆 설정 — 없으면 ``warn``, 틀렸으면 층과 경로를 단
        :class:`~lnsettings.layered_policy.LayeredPolicyError`(:class:`ValueError`).

        구역 «role_policy» 는 지역 층(저장소 옆 파일)만 있다. 부를 때마다 리더에 묻고, 리더는 파일이
        바뀐 때만 다시 읽는다.
        """
        if not database_path or database_path.startswith(":"):
            return cls()
        path = Path(database_path).resolve().parent / ROLE_POLICY_NAME
        area = SettingsArea(
            ROLE_POLICY_AREA_NAME, {ROLE_POLICY_KEY: BOUNDARY_WARN},
            check_by_value_object(lambda values: cls(**values)), local_source=FileLayer(path),
            max_bytes=ROLE_POLICY_MAX_BYTES,
        )
        return cls(**shared_reader(area).values().values)


def announced_role_policy(database_path: Optional[str]) -> str:
    """설명이 안내할 정책 하나 — 카탈로그가 설명을 지을 때 한 번 부른다.

    저장소가 없으면(*database_path* ``None``) ``unknown`` 이다. 정책 파일이 깨졌으면
    기동을 막지 않는다 — 막으면 클라이언트에는 연결이 끊긴 사실만 남는다. 대신 error
    로그로 띄우고 ``unreadable`` 로 안내하며, 그 문의 호출은 지금처럼 ``internal_fault`` 다.
    """
    if database_path is None:
        return ROLE_POLICY_ANNOUNCED_UNKNOWN
    try:
        return RolePolicy.beside(database_path).boundary
    except (ValueError, OSError) as broken:
        logger.error(
            "the role policy beside %s could not be read, so declare_roles "
            "announces it as %s and its calls fail until the file is repaired: %s",
            database_path, ROLE_POLICY_ANNOUNCED_UNREADABLE, broken,
        )
        return ROLE_POLICY_ANNOUNCED_UNREADABLE


class RoleGate:
    """쓰기 문의 역할 판정 seam — 정의표·읽기 연결·저장소 자리.

    *global_asking_policy* 는 설계자가 올리는 법의 전역 파일 자리다 — 없으면 코드 기본과 저장소 옆뿐이다.
    """

    def __init__(
        self, read_ctx: BodyContext, database_path: Optional[str], global_asking_policy: Optional[Path] = None,
    ) -> None:
        self._read = read_ctx
        self._database_path = database_path
        self._global_asking_policy = global_asking_policy

    @property
    def _process(self) -> ProcessDefinition:
        """지금 판의 정의표."""
        return self._read.process_definition()

    def policy(self) -> RolePolicy:
        return RolePolicy.beside(self._database_path)

    def _asking(self, roles: RoleSet) -> Optional[Dict[str, Any]]:
        """설계자가 사람에게 올리는 법의 값과 글 — 설계자의 stage 를 쓰지 않는 역할이면 정책을 읽지 않고 ``None``."""
        if not designs(self._process, roles):
            return None
        policy = DesignerAskingPolicy.beside(self._database_path, self._global_asking_policy)
        logger.debug("designer asking policy — ask_when=%s approval_when=%s sources=%s",
                     policy.ask_when, policy.approval_when, dict(policy.sources))
        return asking_row(policy)

    def held(self, slot: Optional[RoleSlot]) -> RoleSet:
        """호출자가 지금 쥔 역할들의 합 — 대면과 지도의 범위도 이것을 읽는다."""
        return self._process.roles().role_set(() if slot is None else slot.role_ids())

    # ------------------------------------------------------------ 쓰기 판정

    def judge_write(
        self,
        slot: Optional[RoleSlot],
        surface: str,
        stage_tag: str,
        parent_no: Optional[int],
        has_verdict: bool,
        argument_name: str = "stage_name",
        reproduces: bool = False,
    ) -> Tuple[Notice, ...]:
        """쓰기 하나 — 허용이면 빈손, 거절이면 :class:`SurfaceRejection`.

        역할을 수행하려면 그 역할을 선언해야 한다: 선언하지 않은 호출자와 역할 밖
        쓰기는 정책과 상관없이 거절이고, 거절의 expected 는 그 stage 를 쓰는 역할의 이름이다 —
        그대로 선언하면 선언 응답이 그 역할의 지침을 싣는다. 쓰는 역할이 없는 stage 는 expected 가
        비고 문단이 정의를 고치라고 말한다. 칸이 없는 표면(조립 밖의 무대)은 판정하지 않는다.
        """
        if slot is None:
            return ()
        process = self._process
        roles = self._declared(slot)
        parent_stage = (
            None if parent_no is None else self._read.projection().stage_tag_of(parent_no)
        )
        decision = judge(process, roles, stage_tag, parent_stage, has_verdict, reproduces=reproduces)
        logger.debug(
            "role boundary — %s writes %r under %r (verdict %s) with roles %s: %s (%s)",
            surface, stage_tag, parent_stage, has_verdict, list(roles.role_ids),
            decision.kind, decision.basis,
        )
        if decision.kind != REFUSE:
            return ()
        written = (
            process.closing_tag_of(stage_tag) if decision.basis == BASIS_VERDICT_OUTSIDE else None
        ) or stage_tag
        writers = process.roles().writers_of(written)
        logger.warning(
            "%s refused — %r is outside the roles %s (%s); the roles that write it are %s",
            surface, stage_tag, list(roles.role_ids), decision.basis, list(writers),
        )
        case = _OUTSIDE_CASES.get(decision.basis, "role_stage_outside") if writers else "role_stage_unwritten"
        raise SurfaceRejection(surface, self._role_refusal(case, argument_name, slot, writers, stage_tag))

    def _role_refusal(
        self, case: str, argument_name: str, slot: RoleSlot, expected: Sequence[RoleId], actual: Any,
    ) -> Refusal:
        """A role refusal — it names declare_roles, and under refuse the roles this session holds.

        Under refuse a session declares again only the roles recorded for it; when none of the roles the
        refusal expects is among them, the refusal carries them, and its paragraph says others are declared only after
        /clear.
        """
        previous: Optional[List[str]] = None
        if self.policy().boundary == BOUNDARY_REFUSE:
            recorded = self._process.roles().canonical(slot.recorded_role_ids())
            if recorded and recorded != self._process.roles().canonical(expected):
                previous = list(recorded)
        return fix_argument(
            case, argument_name, expected=list(expected), actual=actual,
            next_tool=TOOL_DECLARE_ROLES, **{VALUE_PREVIOUS_ROLE_NAMES: previous},
        )

    def judge_node_write(
        self, slot: Optional[RoleSlot], surface: str, node_no: int,
        argument_name: str = "node_no", parent_no: Optional[int] = None,
    ) -> Tuple[Notice, ...]:
        """이미 누운 node를 바꾸는 문 — 덮임 신고, 대체·나누기·이동·이어받기 표시.

        그 node를 쓸 수 있는 호출자가 그 node를 바꾼다 — 판정은 그 node의 stage를 지금 부모(옮기는 문이면 새
        부모 *parent_no*) 아래 쓰는 것과 같되, 새 재현의 면제는 없다. 없는 node는 판정하지
        않는다(그 거절은 op이 낸다).
        """
        projection = self._read.projection()
        stage = projection.stage_tag_of(node_no)
        if stage is None:
            return ()
        return self.judge_write(
            slot, surface, stage,
            projection.current_parent_of(node_no) if parent_no is None else parent_no, False,
            argument_name=argument_name,
        )

    def judge_ordering_act(
        self, slot: Optional[RoleSlot], surface: str, node_no: int, argument_name: str = "node_no",
    ) -> Tuple[Notice, ...]:
        """우선순위·먼저 할 것·처분 — ``orders_work`` 가 참인 역할만.

        구현자가 스스로 미루는 길이 되지 않게 하는 경계다. 선언하지 않은 호출자와
        그런 역할을 쥐지 않은 호출자는 정책과 상관없이 거절이고, expected 는 그 일을 하는 역할들이다.
        확정의 ``taken_over_nos`` 도 같은 일이라 여기를 지난다 — *argument_name* 이 그 인자다.
        """
        if slot is None:
            return ()
        roles = self._declared(slot)
        if roles.orders_work:
            return ()
        orderers = self._process.roles().orderers()
        logger.warning(
            "%s on node %d refused — roles %s do not order work; %s do",
            surface, node_no, list(roles.role_ids), list(orderers),
        )
        if not orderers:
            case = "role_order_unheld"
        else:
            case = "role_order_outside" if roles.is_declared() else "role_unset"
        raise SurfaceRejection(
            surface, self._role_refusal(case, argument_name, slot, orderers, list(roles.role_ids)),
        )

    def _declared(self, slot: RoleSlot) -> RoleSet:
        """The roles a write is judged by — the caller's slot as it stands; the one seam a test stage opens."""
        return self.held(slot)

    def _guides(self, definition: StageDefinition, roles: RoleSet) -> List[Dict[str, Any]]:
        """쥔 역할이 쓰는 stage 의 안내 — 추종인가 지정인가와 글. 같은 글은 한 번이다."""
        unspoken = unspoken_stages(self._read)
        stages = [one for one in roles.writes if one not in unspoken]
        return guide_rows(grouped(guides_of(definition, self._process, stages)), self._process.names())

    def _stage_lists(self, roles: RoleSet) -> Dict[str, Any]:
        """쥔 역할의 세 목록 — 열린 것이 없는 물러난 stage 는 빠진다."""
        unspoken = unspoken_stages(self._read)
        return {
            key: [one for one in stages if one not in unspoken]
            for key, stages in (
                ("writing_stage_names", roles.writes), ("confronting_stage_names", roles.confronts),
                ("todo_stage_names", roles.todo),
            )
        }

    # ------------------------------------------------------------ 선언

    def declare_roles(
        self, slot: RoleSlot, surface: str, requested: Sequence[str],
        announced: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Tuple[Notice, ...]]:
        """역할을 선언한다 — (결과, 고지). 강제 수준의 변경이면 거절.

        *announced* 는 이 문의 설명이 안내한 정책이다. 판정은 이 호출에서 다시
        읽은 정책으로 하고, 결과의 ``role_policy`` 가 그 값을 싣는다. 안내 값이 ``warn``·
        ``refuse`` 인데 지금 값과 다르면 두 값을 함께 싣는다 — 통과면 고지로, 거절이면 거절의
        값으로. 안내 값이 ``unknown``·``unreadable``·``None`` 이면 견주지 않는다.
        """
        table = self._process.roles()
        wanted = table.canonical(requested)
        # The guides are read before the slot changes: a guidance that cannot be read ends this
        # call loudly with nothing changed. The write surface leaves out those this context was shown.
        definition = self._read.stage_definitions().revision(self._read.definition_revision_no()).definition
        guides = self._guides(definition, table.role_set(wanted))
        # So is what a designer is told of asking the person: a policy file that cannot be read ends a
        # designer's declaration here, and no one else's reads it.
        asking = self._asking(table.role_set(wanted))
        # The change is judged against the roles recorded for this caller, not those this context declared:
        # after compaction the context holds no role yet, but under refuse it may declare again only those.
        standing = table.canonical(slot.role_ids())
        previous = table.canonical(slot.recorded_role_ids())
        boundary = self.policy().boundary
        drift: Dict[str, Any] = {}
        if announced in BOUNDARY_TOKENS and announced != boundary:
            drift = {"announced_role_policy": announced, "role_policy": boundary}
            logger.warning(
                "declare_roles announced the role policy %s but the store's "
                "policy is now %s — this call is judged by %s",
                announced, boundary, boundary,
            )
        change = judge_change(previous, wanted, boundary)
        if change == CHANGE_UNCHANGED and wanted and standing != wanted:
            # The same roles declared again in a new model context — they stand again for this context.
            change = CHANGE_SET
            logger.info("roles %s declared again in a new model context", list(wanted))
        if change == CHANGE_REFUSED:
            logger.warning(
                "role change %s -> %s refused — the store's role policy is "
                "refuse, so declared roles change only after /clear",
                list(previous), list(wanted),
            )
            raise SurfaceRejection(
                surface,
                Refusal(
                    case="role_change_needs_clear",
                    values={
                        "reason_tag": REASON_ROLE_CHANGE_NEEDS_CLEAR,
                        "remedy_command": REMEDY_CLEAR,
                        VALUE_PREVIOUS_ROLE_NAMES: list(previous),
                        **drift,
                    },
                ),
            )
        notices: Tuple[Notice, ...] = ()
        if wanted or change in (CHANGE_SET, CHANGE_CHANGED):
            # The same roles declared again change nothing they answer, but the slot is written: the session that
            # declares them goes on, so a mark that they were carried to another is taken off.
            slot.set_role_ids(wanted)
        if change == CHANGE_CHANGED:
            # A role change is the normal way to take up another role's work; it is logged, not noticed.
            logger.info("roles changed %s -> %s", list(previous), list(wanted))
        if drift:
            notices = (*notices, Notice(kind=NOTICE_ROLE_POLICY_CHANGED, values=drift))
        current = wanted if change in (CHANGE_SET, CHANGE_CHANGED) else standing
        logger.debug("roles %s — %s under role policy %s", list(current), change, boundary)
        holding = table.role_set(current)
        return (
            {
                "role_names": list(current),
                **self._stage_lists(holding),
                "changed_flag": change in (CHANGE_SET, CHANGE_CHANGED),
                "role_policy": boundary,
                STAGE_GUIDES: guides,
                DESIGNER_ASKING_POLICY: asking,
            },
            notices,
        )


__all__ = ["ROLE_POLICY_NAME", "RoleGate", "RolePolicy", "announced_role_policy"]
