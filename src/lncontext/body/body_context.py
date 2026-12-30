"""BodyContext — 라이터 스레드가 소유한 **0.3 본체** 자원 묶음.

계승한 :class:`~lncontext.store.durable_context.DurableContext` 는 연결과 birth
발급기만 나른다(v0.2 스토어 다섯은 이식 때 잘렸다). 0.3의 op들이 쓰는 자원은
2a의 저장 핵이므로 그 묶음을 여기서 세운다 — sqlite는 thread-affine이라 자원은
**라이터 스레드 안에서** 태어나야 하고(팩토리 = :mod:`~lncontext.body.
body_assembly`), 스토어들이 **같은 연결**을 공유해야 검증과 쓰기가 한 트랜잭션에
든다(«검증은 op 안, 쓰기와 한 트랜잭션»).

★**커밋 seam이 여기 산다.** 2a의 스토어들은 커밋하지 않는다(각 docstring) —
트랜잭션 경계는 op의 몫이고, op은 이 봉투의 :meth:`commit` ·
:meth:`~lncontext.store.durable_context.DurableContext.rollback` 으로만 그
경계를 만진다. 원시 연결은 밖으로 새지 않는다.

★**여기 사는 것이 durable 자원만은 아니다**: :class:`~lncontext.body.
reserved_drafts.ReservedDrafts` 는 저장소가 아니라 **프로세스 메모리**이고, 이
봉투에 앉는 이유가 그 소유·수명이다 — 라이터 스레드가 이 봉투를 혼자 만지므로
초안 장부도 같은 스레드의 것이 되어 락이 필요 없고, 봉투가 죽으면 초안도 함께
사라진다(그 부재는 등록 검증이 loud로 말한다).

라이터는 이 봉투를 **불투명하게** 다룬다(``DurableWriter`` 는 스토어를 모른다).
그래서 op이 받는 정적 타입은 여전히 ``DurableContext`` 이고, 본체 자원이 필요한
op은 :meth:`of` 로 좁힌다 — 좁히기가 실패하면 조용히 넘기지 않고 loud raise
한다(0.3 op이 v0.2 ctx 위에서 도는 일은 배선 사고이지 폴백할 상황이 아니다).
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Optional

from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.number_issuer import NumberIssuer
from lncontext.body.live_process_definition import LiveProcessDefinition
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.input_confrontation_store import InputConfrontationStore
from lncontext.body.project_message import ProjectMessageStore
from lncontext.body.projection import Projection
from lncontext.body.recovery_store import RecoveryStore
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.request_form import FormRequest, RequestForm
from lncontext.body.request_outcome import RequestOutcomeStore, retire_request_outcomes
from lncontext.body.reservation_ledger import STATE_OPEN, ReservationLedger
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.store_label import StoreLabel, read_label, rename_label, write_label_if_absent
from lncontext.body.reserved_drafts import ReservedDrafts
from lncontext.body.tree_state_table import TreeStateTable
from lncontext.body.work_ledger_store import WorkLedgerStore
from lncontext.body.write_validator import WriteValidator
from lncontext.store.birth_issuer import BirthIssuer
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)


class BodyContext(DurableContext):
    """0.3 본체의 durable 자원 — op이 골라 쓰고 라이터는 불투명하게 다룬다."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        birth_issuer: BirthIssuer,
        process_definition: LiveProcessDefinition,
    ) -> None:
        super().__init__(connection, birth_issuer)
        self._process = process_definition
        # 정의의 판 열 — 이 연결의 정의표가 어느 판에 앉았는지는 손잡이가, 저장소의 판은 이 창구가 답한다.
        self._definitions = StageDefinitionStore(connection)
        self._items = ItemStore(connection)
        self._edges = EdgeStore(connection)
        self._ledger = ReservationLedger(connection)
        # 예약 초안은 **연결이 아니라 이 봉투**에 산다(ReservedDrafts):
        # 확정 재료는 한 서버 수명의 것이라 영구 사건 열에 적을 사실이 아니고,
        # 이 봉투가 라이터 스레드 소유라 그 수명·소유가 정확히 일치한다.
        self._drafts = ReservedDrafts()
        self._numbers = NumberIssuer()
        # 인용의 역할 사건 열과 반성 종결 술어 — 접기·쓰기 검증·
        # 조회가 같은 한 벌을 쓰도록 Projection에 꽂는다.
        self._roles = CitationRoleStore(connection)
        # 일의 판단 원장 넷 — 처분만 닫힘 술어에 닿는다.
        self._work_ledgers = WorkLedgerStore(connection)
        self._closure = ReflectionClosure(
            self._items,
            self._edges,
            self._roles,
            process_definition,
            self._work_ledgers,
            self._ledger,
        )
        self._projection = Projection(self._items, self._edges, self._closure)
        # 파생 상태 표 — 쓰기 폼이 같은 트랜잭션에서 갱신하고 조회 표면이 읽는다.
        # 같은 연결을 쓰는 것이 그 «같은 트랜잭션»의 전부다.
        self._tree_state = TreeStateTable(connection, self._projection)
        # 복구 병합의 표 둘과 대상 지문 — 복구 op 만 쓴다.
        self._recovery = RecoveryStore(connection)
        self._validator = WriteValidator(
            process_definition,
            self._projection,
            self._items,
            self._edges,
            self._ledger,
            self._drafts,
            self._closure,
        )

    @classmethod
    def of(cls, ctx: DurableContext) -> "BodyContext":
        """라이터가 준 봉투를 본체 봉투로 좁힌다 — 아니면 loud raise."""
        if not isinstance(ctx, BodyContext):
            raise TypeError(
                "a 0.3 body op received an envelope that is not a "
                f"BodyContext: {type(ctx).__name__}. Check the factory "
                "wiring in lncontext.body.body_assembly"
            )
        return ctx

    # ------------------------------------------------------------ 자원

    def items(self) -> ItemStore:
        """항목 판 열."""
        return self._items

    def edges(self) -> EdgeStore:
        """간선 세 종류와 대체 이행."""
        return self._edges

    def citation_roles(self) -> CitationRoleStore:
        """인용의 역할 사건 열 — 결론 인수의 표시가 눕는 자리."""
        return self._roles

    def project_messages(self) -> ProjectMessageStore:
        """프로젝트 사이 메시지의 보낸 함 — 같은 연결 위의 창구다."""
        return ProjectMessageStore(self._connection)

    def input_confrontations(self) -> InputConfrontationStore:
        """The confrontations a function's run opened under its inputs."""
        return InputConfrontationStore(self._connection)

    def work_ledgers(self) -> WorkLedgerStore:
        """일의 판단 원장 넷 — 덮임 신고·처분·우선순위·먼저 할 것."""
        return self._work_ledgers

    def closure(self) -> ReflectionClosure:
        """반성 종결 술어 — Projection이 같은 한 벌을 쓴다."""
        return self._closure

    def reservations(self) -> ReservationLedger:
        """예약 사건 열."""
        return self._ledger

    def drafts(self) -> ReservedDrafts:
        """예약 초안 장부 — 이 서버 수명의 확정 재료(저장되지 않는다)."""
        return self._drafts

    def projection(self) -> Projection:
        """술어 한 벌 — 쓰기 검증의 조회원."""
        return self._projection

    def tree_state(self) -> TreeStateTable:
        """파생 상태 표 — 쓰기 폼의 갱신 자리이자 읽기의 원장.

        폼이 사건을 눕힌 **직후 같은 트랜잭션에서** 영향 노드의 사슬을 되세우고
        (:meth:`~lncontext.body.tree_state_table.TreeStateTable.refresh_chains`),
        조회 표면은 :class:`~lncontext.body.tree_state_gate.TreeStateGate` 를
        통해 이 표를 읽는다 — 그 게이트가 워터마크 대조와 재구축을 진다.
        """
        return self._tree_state

    def recovery(self) -> RecoveryStore:
        """복구 병합의 출처 대응·영수증·대상 지문(:mod:`~lncontext.body.recovery_store`)."""
        return self._recovery

    def store_identity(self) -> StoreIdentity:
        """Read durable owner identity; a process restart does not change it."""
        return StoreIdentity.read(self._connection)

    def store_label(self) -> Optional[StoreLabel]:
        """The store's project name, ``None`` without one."""
        return read_label(self._connection)

    def set_store_label(self, name: str, set_by: str, at: float, *, only_if_absent: bool) -> bool:
        """Set the store's project name in the open transaction; whether it was written. The caller's op commits."""
        if only_if_absent:
            return write_label_if_absent(self._connection, name, set_by, at)
        rename_label(self._connection, name, set_by, at)
        return True

    def request_outcomes(
        self, *, store_id: str, incarnation: str, authorized_scope: str
    ) -> RequestOutcomeStore:
        """Receipt port on this form's connection.

        The owner, not request payload, supplies these verified binding values.
        Merely constructing this port does not enable transport replay support.
        """
        return RequestOutcomeStore(
            self._connection, store_id=store_id, incarnation=incarnation,
            authorized_scope=authorized_scope,
        )

    def retire_request_outcomes(self, cutoff: float) -> int:
        """Delete receipts first sent before *cutoff*, keeping those of open drafts.

        The open-draft test is the reservation ledger's own state, not a copy.
        The caller's op owns the commit.
        """
        reservations = self.reservations()
        return retire_request_outcomes(
            self._connection, cutoff, lambda no: reservations.state(no) == STATE_OPEN,
        )

    def request_form(self, request: FormRequest | None, method: str) -> RequestForm:
        """Enter the form's receipt boundary before validation."""
        try:
            return RequestForm(self._connection, request, method, commit=self.commit)
        except BaseException:
            self.rollback()
            raise

    def validator(self) -> WriteValidator:
        """쓰기 검증 전수 — 판정만 한다."""
        return self._validator

    def process_definition(self) -> ProcessDefinition:
        """층 어휘·전이 표의 SSOT — 이 연결이 지금 앉은 판의 표다(:meth:`follow_definition`)."""
        return self._process

    def stage_definitions(self) -> StageDefinitionStore:
        """정의의 판 열 — 판의 읽기와 덧붙이기."""
        return self._definitions

    def definition_revision_no(self) -> int:
        """이 연결이 앉은 판의 번호 — 저장소의 마지막 판이 아니라 지금 호출이 쓰는 판이다."""
        return self._process.revision_no()

    def follow_definition(self) -> int:
        """저장소의 마지막 판으로 옮겨 앉고 그 번호를 답한다 — 호출과 쓰기 폼의 첫머리에서만 부른다.

        판이 그대로면 번호 하나를 읽을 뿐이다. 판을 읽지 못하면 옛 판으로 이어 가지 않고 크게 실패한다.
        """
        latest = self._definitions.latest_no()
        if latest != self._process.revision_no():
            revision = self._definitions.revision(latest)
            self._process.adopt(revision.definition.process_definition(), revision.revision_no)
        return latest

    # ---------------------------------------------------- 번호·트랜잭션

    def issue_item_number(self) -> int:
        """다음 항목 번호(NumberIssuer) — 발급 사실은 op이 눕힌다.

        발급기가 상태를 갖지 않고 **저장된 최대**에서 읽으므로, 발급과 예약
        사건 append가 한 트랜잭션 안에 있기만 하면 경합이 없다 — 그 트랜잭션이
        쓰기 의도를 선두에 선언하고 서므로(``BEGIN IMMEDIATE``)
        이 읽기가 형제 프로세스의 쓰기 잠금 뒤에 놓인다.
        """
        return self._numbers.next_number(self._connection)

    def commit(self) -> None:
        """op의 트랜잭션을 닫는다 — 성공 경로에서만 부른다."""
        self._connection.commit()
        logger.debug("body transaction committed")
