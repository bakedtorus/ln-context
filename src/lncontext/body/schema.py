"""저장 형태 설치 — 0.3 본체의 사건 열 다섯 + 프로젝트 루트.

바닥은 append-only 사건 열이고 현행 투영·전선·검색 색인은 전부 그 열에서 언제든
재구축되는 파생물이다. 그래서 **사건 열에는** «상태 표식» 칸이 없다 —
물러남·닫힘·수정됨은 사건으로 저장하지 않는다(저장하면 재판단을 막는다).

세운 것:

- ``item_revision`` — 항목 판 열. 정체성 = ``birth``, 판 서수 = ``ordinal``.
- ``derivation`` — 파생 간선. 항목당 최대 1행·**(생성·현재) 부모 쌍**.
- ``derivation_migration`` — 이행 사건 — 옮겨 간 항목마다 한 줄.
- ``citation`` — 근거 인용 간선 + 그때-판 스탬프. 확정의 ``cited_nos`` 로만 눕는다.
- ``related_link`` — 대면의 related 답이 남긴 연결. 칸은 인용과 같고 방향 없이
  읽는다. 옛 확정이 인용에 섞어 눕힌 related 답은 상향이 이 표로 옮긴다
  (:mod:`~lncontext.body.related_link_split`).
- ``citation_role_event`` — 이미 누운 인용에 나중에 더하는 **역할 사건**.
  새 간선이 아니라서 ``citation`` 표는 그대로이고, 역할 값은
  ``reflection_followup`` 하나다.
- ``coverage_claim_event`` · ``work_disposition_event`` · ``work_priority_event`` ·
  ``work_deferral_event`` — 일의 **판단 원장** 넷. 지우지 않는
  사건 열이고 지금 값(덮임·대기·끝남·차례)은 계산한다. 처분만 접기에 닿는다.
- ``parallel`` — 병립 간선 {대체·보완}. 대체는 근거 매듭 보유가 CHECK.
- ``reservation_event`` — 예약 원장 사건 여섯.
- ``tree_state`` · ``tree_state_watermark`` — **파생 상태 표**.
  사건 열이 아니라 그 넷의 계산 결과이고, 워터마크가 사건 열의 현재 끝과 어긋나면
  통째로 다시 선다. 그래서 내보내기에 실리지 않고(:func:`expected_shape` 의
  기본값), 되붓기와 «워터마크 행이 없는 저장소»의 설치가 그것을 다시 세운다.

★``body_digest`` 칸과 ``knot_ref`` 역참조 색인은 수정 동사의 구현이 미뤄져도
**같이 미룰 수 없다**(문단) — 소급 구축을 피하려면 판 열과 함께 선다.

★**판의 동사가 넷이 된다 — 재분류(``retag``)**(2026-08-13): 층 태그는 간선이
아니라 **판에** 살아서, 판을 하나 세우지 않고는 바꿀 수 없다. 그래서 «재배치는 판을
만들지 않는다»가 **태그를 함께 바꿀 때만** 깨진다 — 부모만 옮길 땐 정말 아무 속성도
안 바뀌지만, 태그가 바뀌면 항목 자신이 달라진 것이다(정직한 예외). 그 판이 ``note``
칸에 **사유**를 싣는다(자유 산문 — 옛→새 태그 쌍이 이미 «어떤 오분류인가»를 말하므로
남는 «왜 그렇게 봤었나»를 닫힌 어휘로 가두면 정보만 준다 · .

★**옛 저장소는 상향된다 — 형태 변경마다 함수 하나**(:func:`_upgrade_item_revision`
· :func:`_upgrade_derivation_migration` · :func:`_upgrade_migration_reason`).
``CREATE TABLE IF NOT EXISTS`` 는 이미 선 표에 닿지 못해서, 상향 없이는 «새 문이
옛 저장소에서만 죽는» 침묵이 된다(dogfood 저장소가 바로 그 자리다). 표를 다시
세워 행을 옮기고 행 수를 대조한다 — 어긋나면 loud raise. 상향들은 **차례로** 도는데,
앞의 것이 표를 새 DDL로 다시 세우면 뒤의 것은 자기 칸이 이미 있음을 보고 멱등으로
비켜난다(표식은 언제나 «그 칸이 있는가»다).

★재배치의 신설이 바꾼 표는 **둘**이다 — 판 열(동사 어휘 ``retag`` · ``note`` 칸)과
이행 사건 열(``cause`` 칸). 2026-08-13 실 사고: 상향이 판 열에만 붙어 있어서, 위의
경고가 예견한 바로 그 죽음이 옆 표에서 났다(dogfood 저장소의 첫 재배치가
``no column named cause``). **형태를 바꾸는 커밋은 그 표의 상향을 함께 세운다.**

★재배치의 **두 갈래 모두 사유를 요구하게 되면서** 이행 사건 열에
``reason`` 칸이 하나 더 섰다 — 부모만 옮기는 이사는 판을 안 세우므로 그 사유가
실릴 자리가 여기뿐이다. CHECK가 «재배치 ⇔ 사유 있음»을 지고, 상향은 옛 재배치 행을
:data:`UNRECORDED_RELOCATION_REASON` 으로 채워 그 CHECK를 만족시킨다(지어낸 사유가
아니라 «그 시절엔 안 물었다»는 사실의 표기다 — 채우지 않으면 옛 저장소가 통째로
CHECK에 걸려 안 열린다).

★**반성 후속 연결의 상향은 덧붙이기만 한다**(:func:`_upgrade_followup_closure`):
새 표 하나(``CREATE TABLE IF NOT EXISTS``)와 기존 파생 표 둘의 새 칸
셋(``ALTER TABLE ADD COLUMN`` — 상태 표의 ``close_basis`` 는 NULL 허용, 워터마크의
``citation_role_seq``·``fold_rule_version`` 은 기본값 0)이다. 행을 옮기지 않으므로
옛 코드가 같은 저장소를 함께 쓰는 동안에도 깨지는 것이 없다: 옛 코드는 칸 이름을
명시해 읽고 쓰며, 옛 코드가 워터마크를 다시 찍으면 새 두 칸이 기본값 0으로 돌아가
새 코드가 «옛 규칙의 표»를 알아보고 전량을 다시 세운다. 남는 하나는 옛 코드가
설치를 **다시** 부르는 자리다 — 그 코드의 형태 대조가 모르는 칸을 보고 loud로
멈춘다(조용히 이어 쓰지 않는다).

★**판 열의 호출자 key 칸도 덧붙이기다**(:func:`_upgrade_revision_caller_key`).
규칙이 같다 — 칸이 생기기 전의 판은 NULL(귀속 미상)로 남고, 옛 코드가 설치를
다시 부르면 형태 대조가 모르는 칸을 보고 멈춘다.

FK를 선언하지 않는 이유는 보고 대상이다(«설계 공백» — §1은 «DB 실 FK»를 적었으나
저장 형태에는 항목 번호의 유일 키 테이블이 없고, sqlite의 ``PRAGMA
foreign_keys``는 연결 국소라 켜지지 않은 연결에서 조용히 무력해진다). 조용히 반쯤
도는 제약보다 없는 편이 낫다 — 참조 무결성은 2b의 WriteValidator가 진다.
"""

from __future__ import annotations

import hashlib
import logging
import json
import re
import sqlite3
import time
from typing import Dict, Mapping, Sequence

from lncontext.body.migration_event import (
    CAUSE_RELOCATION,
    CAUSE_SUPERSESSION,
)
from lncontext.body.process_definition import DEFAULT_DISPOSITION_VOCABULARY, ProcessDefinition
from lncontext.body.noun_stage_upgrade import upgrade_noun_chain
from lncontext.body.structured_spec_table import STRUCTURED_SPEC_DDL, STRUCTURED_SPEC_TABLE  # noqa: F401 — re-export
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.related_link_split import RELATED_LINK_TABLE, split_related_citations
from lncontext.body.request_outcome import REQUEST_DDL, REQUEST_FIRST_SENT_COLUMN
from lncontext.body.store_identity import IDENTITY_DDL, bootstrap_identity
from lncontext.body.project_message import PROJECT_MESSAGE_DDL, PROJECT_MESSAGE_READ_DDL
from lncontext.body.project_message_order_upgrade import upgrade_project_message_order
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_store import (
    STAGE_DEFINITION_DDL,
    STAGE_DEFINITION_TABLE,
    StageDefinitionStore,
)
from lncontext.body.store_label import LABEL_DDL
from lncontext.body.input_confrontation_store import INPUT_CONFRONTATION_DDL
from lncontext.body.tree_status import STORED_TREE_STATES
from lncontext.interface_text import (
    CANCEL_ALREADY_COVERED,
    CITATION_ROLE_RENAMED_FROM,
    CITATION_ROLE_TOKENS,
    CLOSE_BASIS_LEGACY,
    CLOSE_BASIS_TOKENS,
    COVERAGE_SCOPE_FULL,
    COVERAGE_SCOPE_PARTIAL,
    COVERAGE_SCOPE_TOKENS,
    DEFERRAL_ACTION_TOKENS,
    MIGRATION_RELOCATION,
    PRIORITY_TOKENS,
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
    WORK_DISPOSITION_TOKENS,
    ROOT_NODE_NO,
    MIGRATION_SUPERSESSION,
    PARALLEL_ATTR_TOKENS,
    PARALLEL_COMPLEMENTS,
    PARALLEL_SUPERSEDES,
    RELATION_COMPLEMENTS,
    RELATION_RELATED,
    RELATION_UNRELATED,
    STATE_OPEN,
    STATE_RESOLVED,
    STATE_SUPERSEDED,
    VERDICT_CHANGED,
    VERDICT_DONE,
)

logger = logging.getLogger(__name__)

# 판의 동사. 이 어휘의 SSOT는 저장 형태 쪽이다 — CHECK가 여기서
# 조립되고 ItemStore가 같은 상수를 읽어 사전 거절 문구를 만든다.
VERB_ADD = "add"
VERB_MODIFY = "modify"
VERB_DELETE = "delete"
# 재분류 — 재배치가 층 태그를 함께 바꿀 때만 서는 판(위 도크).
VERB_RETAG = "retag"
REVISION_VERBS: Sequence[str] = (VERB_ADD, VERB_MODIFY, VERB_DELETE, VERB_RETAG)
# 병립의 속성. «대체»는 근거 매듭 필수(아래 CHECK).
# 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`).
PARALLEL_ATTRIBUTES: Sequence[str] = PARALLEL_ATTR_TOKENS
# 예약 원장의 사건 여섯.
RESERVATION_EVENT_KINDS: Sequence[str] = (
    "opened",
    "presented",
    "answered",
    "committed",
    "cancelled",
    "expired",
)

# 프로젝트 루트 노드 — 내부 구조에 무부모는 이 하나뿐이라 ``derivation``에
# 행이 없다. 번호 0은 NumberIssuer의 발급 범위(1부터) 밖이라 충돌하지 않는다.
# ★**값의 정본은 카탈로그다**: 표면에 뿌리 선언이 없어져 이 번호가
# 부르는 쪽이 직접 적는 값이 됐으므로, 저장의 상수와 인터페이스가 말하는 값이
# 한 자리에서 나와야 한다.
ROOT_ITEM_NO = ROOT_NODE_NO
ROOT_ORDINAL = 1
ROOT_GIST = "프로젝트 루트"
ROOT_BODY = ""
# 루트는 관측된 사건이 아니라 부트스트랩 상수다 — birth·시각을 지어내지 않고
# 바닥값을 쓴다(BirthIssuer는 나노초 벽시계라 이 0과 절대 겹치지 않는다).
ROOT_BIRTH = 0
ROOT_CAPTURED_AT = 0.0

# 상향이 옛 재배치 행의 사유 칸에 채우는 **고정 문구**. 지어낸 사유가
# 아니라 «그 시절엔 묻지 않았다»는 사실의 표기다 — 사유가 필수가 되기 전의 이사는
# 실제로 아무도 그 «왜»를 적지 않았고, 그것을 빈칸으로 두면 CHECK가 거짓이 되어
# 저장소 자체가 안 열린다.
UNRECORDED_RELOCATION_REASON = "(moved before a reason was recorded)"
# 그 문구의 옛 꼴 — 어휘 상향이 이 값을 위 문구로 갈아 끼운다.
LEGACY_UNRECORDED_RELOCATION_REASON = "(상향 전 이동 — 사유 미기록)"
LEGACY_DISPOSITIONS: Mapping[str, str] = {
    "완료": VERDICT_DONE,
    "변경": VERDICT_CHANGED,
}
LEGACY_PARALLEL_ATTRIBUTES: Mapping[str, str] = {
    "supersede": PARALLEL_SUPERSEDES,
    "complement": PARALLEL_COMPLEMENTS,
}
LEGACY_MIGRATION_CAUSES: Mapping[str, str] = {
    "대체이행": MIGRATION_SUPERSESSION,
    "재배치": MIGRATION_RELOCATION,
}
LEGACY_MIGRATION_REASONS: Mapping[str, str] = {
    LEGACY_UNRECORDED_RELOCATION_REASON: UNRECORDED_RELOCATION_REASON,
}
LEGACY_TREE_STATES: Mapping[str, str] = {
    "열림": STATE_OPEN,
    "닫힘": STATE_RESOLVED,
    "물러남": STATE_SUPERSEDED,
}
# 예약 원장 페이로드 안의 두 어휘 — 히트 응답(``answered``)과 취소 사유
# (``cancelled``). 페이로드는 자유 JSON이라 CHECK가 없고, 그래서 이 둘만은
# 표를 다시 세우지 않고 행을 고쳐 쓴다.
LEGACY_HIT_RESPONSES: Mapping[str, str] = {
    "관련": RELATION_RELATED,
    "무관": RELATION_UNRELATED,
    "보완": RELATION_COMPLEMENTS,
}
LEGACY_CANCEL_REASONS: Mapping[str, str] = {
    "이미 다룸": CANCEL_ALREADY_COVERED,
}

# 파생 상태 표 둘 — 항목마다 한 행인 상태 표와 워터마크 한 행.
# **저장 형태의 일부이지만 진실이 아니다**: 사건 열 넷에서 언제든 전량 재계산되는
# 파생물이다. 보관물에는 다른 표와 같이 실리고, 되붓기가 워터마크를
# 대조해 어긋날 때만 다시 세운다.
TREE_STATE_TABLE = "tree_state"
TREE_STATE_WATERMARK_TABLE = "tree_state_watermark"
# 인용의 역할 사건 열 — 사건 열이라 보관물에 실리고, 이 표가
# **없는** 옛 보관물은 «역할 사건이 하나도 없던 저장소»로 읽어 빈 표로 받는다.
CITATION_ROLE_EVENT_TABLE = "citation_role_event"
# 일의 판단 원장 넷 — 덮임 신고·처분·우선순위·먼저 할 것. 모두
# 지우지 않는 사건 열이고 지금 값은 계산한다. 인용 역할 사건 열과 같은 처지라 보관물에
# 실리고, 이 표가 **없는** 옛 보관물은 «그 사건이 하나도 없던 저장소»로 읽는다.
COVERAGE_CLAIM_EVENT_TABLE = "coverage_claim_event"
WORK_DISPOSITION_EVENT_TABLE = "work_disposition_event"
WORK_PRIORITY_EVENT_TABLE = "work_priority_event"
WORK_DEFERRAL_EVENT_TABLE = "work_deferral_event"
WORK_LEDGER_TABLES: Sequence[str] = (
    COVERAGE_CLAIM_EVENT_TABLE,
    WORK_DISPOSITION_EVENT_TABLE,
    WORK_PRIORITY_EVENT_TABLE,
    WORK_DEFERRAL_EVENT_TABLE,
)
DERIVED_TABLES: Sequence[str] = (TREE_STATE_TABLE, TREE_STATE_WATERMARK_TABLE)

# 복구 병합의 표 둘 — 출처 대응과 적용 영수증. 사건 열이
# 아니라 «다른 저장소에서 온 항목이 어느 번호로 섰나»의 영속 사실이고, 파생물도
# 아니다(사건에서 다시 계산할 수 없다). 그래서 보관물에 실리고, 이 표들이 **없는**
# 옛 보관물은 «복구가 한 번도 없었다»로 읽어 빈 표로 받는다(:mod:`~lncontext.
# archive.store_archive`). 반대로 이 표를 모르는 옛 코드는 새 보관물의 그 표를
# 미지의 표로 거절한다 — 그것이 «구버전 거절 계약에 포함시킨다»의 실물이다.
RECOVERY_PROVENANCE_TABLE = "recovery_provenance"
RECOVERY_RECEIPT_TABLE = "recovery_receipt"
# 원본의 stage 글자에 사람이 준 답 — 같은 출처의 다음 계획이 마지막 답을 다시 쓴다.
RECOVERY_STAGE_ANSWER_TABLE = "recovery_stage_answer"
RECOVERY_TABLES: Sequence[str] = (
    RECOVERY_PROVENANCE_TABLE,
    RECOVERY_RECEIPT_TABLE,
    RECOVERY_STAGE_ANSWER_TABLE,
)
# 출처 대응의 종류 둘 — 원본 항목이 새 번호로 **편입**됐다 · 원본 항목이 대상의
# 기존 번호와 **대응**한다고 검토자가 판정했다(행은 안 섰다).
PROVENANCE_IMPORTED = "imported"
PROVENANCE_CORRESPONDED = "corresponded"
PROVENANCE_KINDS: Sequence[str] = (PROVENANCE_IMPORTED, PROVENANCE_CORRESPONDED)
# 영수증의 색인 상태 둘 — DB 확정 뒤 색인 반영은 별도 재시도 가능한 단계다.
INDEX_STATE_PENDING = "pending"
INDEX_STATE_VERIFIED = "verified"
INDEX_STATES: Sequence[str] = (INDEX_STATE_PENDING, INDEX_STATE_VERIFIED)


class StageDefinitionAbsent(RuntimeError):
    """정의의 판이 하나도 없는 저장소 — 설치기가 옮기기 전에는 열지 않는다."""


# 첫 판의 부른 이 — 저장소를 세운 설치 자신이다.
INSTALLED_BY = "store installation"


def install_schema(
    connection: sqlite3.Connection,
    initial_definition: StageDefinition = PRODUCT_DEFINITION,
) -> None:
    """저장 형태를 세우고 프로젝트 루트 노드를 심는다 — **멱등**.

    정의는 저장소의 것이다. *initial_definition* 은 **빈 저장소**의 첫 판이
    될 때만 쓰이고, 판이 이미 있으면 보지 않는다. 판이 하나도 없이 node 가 선 저장소(이행
    앞의 저장소)는 열지 않는다 — 손대기 전에 :class:`StageDefinitionAbsent` 로 멈춘다.


    ★**멱등은 «겹쳐도 무해»여야 한다**: 저장소를 여러 프로세스가
    받으면 기동이 **동시에** 겹치는데, 상향과 루트 부트스트랩은 둘 다 «보고 나서
    쓰는» 꼴이라 그 사이가 벌어지면 둘이 같은 것을 심는다(실측: 빈 저장소에 서버
    넷이 동시에 붙어 ``UNIQUE constraint failed: item_revision.birth``). 그래서
    **DDL 뒤의 전부가 한 트랜잭션**이고, 그 트랜잭션은 쓰기 의도를 선두에 선언
    하고 선다 — 확인과 심기 사이에 형제가 끼어들 자리가 없어진다.

    실패하면 되돌리고 그대로 올린다: 반쯤 선 형태를 «섰다»로 접으면 그 저장소는
    다음 문에서 죽는다. 되돌리는 것 자체가 더 중요한 몫이다 — 열어 둔
    트랜잭션은 쓰기 잠금을 쥔 채라 형제 프로세스 전량을 막는다.

    ★**파생 상태 표는 여기서 선다**: 워터마크 행이 없는 저장소는
    이 형태를 처음 받는 옛 저장소라, 그 자리에서 전량 재구축이 돈다 — 같은 설치
    트랜잭션 안이므로 반쯤 선 표가 밖에서 보이지 않는다. 워터마크가 이미 있으면
    아무것도 안 한다(멱등).
    """
    refuse_store_without_definition(connection)
    connection.executescript(_ddl())
    connection.execute("BEGIN IMMEDIATE")
    try:
        # 상향은 표마다 하나씩이고 **둘 다** 돈다 — 앞의 것이 참이라고 뒤를
        # 건너뛰면(or 단락) 한 저장소가 반만 올라가 병이 다음 문에서 되살아난다.
        upgraded = _upgrade_item_revision(connection)
        # 덧붙이기만 하는 상향(새 칸)이라 upgraded 에 섞지 않는다. 어휘 재구축이
        # 판 열의 칸 목록 전부를 옮기므로 그보다 **앞에** 돈다.
        _upgrade_revision_caller_key(connection)
        upgraded = _upgrade_derivation_migration(connection) or upgraded
        upgraded = _upgrade_migration_reason(connection) or upgraded
        upgraded = _upgrade_vocabulary_tokens(connection) or upgraded
        # 옛 확정의 related 답 인용을 제 표로 옮긴다 — 페이로드 어휘가 토큰이
        # 된 뒤라야 related 답을 읽는다. 표식이 확정마다라 열 때마다 돈다(옮길 것이 없으면 무동작).
        split_related_citations(connection)
        # 덧붙이기만 하는 상향이라(새 칸) 색인을 다시 세울 일이 없다 — upgraded
        # 표식에 섞지 않는다.
        _upgrade_followup_closure(connection)
        # 역할 어휘가 넓어지면 표를 다시 세운다 — 행은 그대로이고 UNIQUE는 표에 붙어 있다.
        upgraded = _upgrade_citation_role_vocabulary(connection) or upgraded
        # 처분 눈금은 덧붙이기지만 닫힘 근거의 CHECK를 넓히려면 상태 표를 다시
        # 세운다 — 색인이 함께 사라지므로 upgraded 에 섞는다.
        upgraded = _upgrade_work_ledgers(connection) or upgraded
        # 처분 표의 제약만 바꾸는 재구축이라(행은 그대로) 색인과 무관하다.
        _upgrade_work_disposition_unique(connection)
        # 보낸 함의 차례 열 — 행을 그대로 옮기는 재구축이고 색인은 이 상향이 세운다.
        upgrade_project_message_order(connection)
        _upgrade_request_first_sent(connection, time.time())
        _verify_shape(connection)
        bootstrap_identity(connection)
        process_definition = _bootstrap_definition(connection, initial_definition)
        _bootstrap_root(connection, process_definition)
        _bootstrap_tree_state(connection, process_definition)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    if upgraded:
        # 표를 다시 세우면 그 표의 색인이 함께 사라진다 — 같은 DDL을 한 번 더
        # 태워 되세운다(전부 IF NOT EXISTS라 나머지는 no-op). 트랜잭션 **밖**
        # 인 것은 ``executescript`` 가 열린 트랜잭션을 먼저 커밋해 버려서다 —
        # 색인 재생성은 되돌릴 것이 없는 멱등 DDL이라 그 자리가 안전하다.
        connection.executescript(_ddl())
        _verify_shape(connection)


def _item_revision_table(name: str, dispositions: str) -> str:
    """항목 판 열의 CREATE 문 하나 — 표 이름만 갈아 상향에서도 쓴다.

    상향(:func:`_upgrade_item_revision`)이 새 형태의 표를 임시 이름으로 세워야
    하는데, 그 DDL을 거기 다시 적으면 형태의 진실이 둘이 된다.
    """
    verbs = _sql_vocabulary(REVISION_VERBS)
    return f"""
    CREATE TABLE IF NOT EXISTS {name} (
        birth       INTEGER PRIMARY KEY,
        item_no     INTEGER NOT NULL,
        ordinal     INTEGER NOT NULL CHECK (ordinal >= 1),
        verb        TEXT    NOT NULL CHECK (verb IN ({verbs})),
        -- 태그를 싣는 판은 둘 — 출생(add)과 **재분류**(retag §6.1). 수정·삭제
        -- 판에는 실릴 수 없고(태그는 내용의 개정으로 바뀌지 않는다) 재분류
        -- 판에는 **반드시** 실린다(태그 없는 재분류는 아무것도 재분류하지 않는다).
        stage_id    TEXT    CHECK (
                        (verb IN ('{VERB_ADD}', '{VERB_RETAG}')
                         OR stage_id IS NULL)
                        AND (verb <> '{VERB_RETAG}' OR stage_id IS NOT NULL)
                    ),
        gist        TEXT    NOT NULL,
        body        TEXT    NOT NULL,
        -- 무절단 sha256·정규화 없음. delete 판은 직전 현행의 digest를 승계.
        -- retag 판도 승계한다(내용이 안 바뀌었으므로 값이 같다).
        body_digest BLOB    NOT NULL,
        knot_ref    INTEGER,
        -- 매듭 항목의 add 판만 채운다(§2.1). 태그와의 정합은 등록 검증(2b).
        disposition TEXT    CHECK (
                        (verb = '{VERB_ADD}' OR disposition IS NULL)
                        AND (disposition IS NULL
                             OR disposition IN ({dispositions}))
                    ),
        -- §6.1 재분류의 **사유**(자유 산문·필수). 재분류 판에만 있다 — 칸을
        -- 다른 판에도 열어 두면 «어느 판의 사유인가»가 흐려지고, 비워 둘 수
        -- 있게 하면 «왜 성격이 바뀌었나»가 조용히 빈칸이 된다.
        note        TEXT    CHECK (
                        (verb = '{VERB_RETAG}') = (note IS NOT NULL)
                    ),
        captured_at REAL    NOT NULL,
        actor       TEXT,
        -- 그 판을 쓴 호출의 호출자 key — actor(자기 신고)와 따로.
        -- 귀속되지 않은 호출·루트·내부 쓰기는 NULL. 옛 저장소는 ADD COLUMN으로
        -- 맨 뒤에 붙으므로 새 저장소도 같은 자리(맨 뒤)에 둔다.
        caller_key  TEXT,
        UNIQUE (item_no, ordinal)
    );
    """


def _derivation_migration_table(name: str) -> str:
    """이행 사건 열의 CREATE 문 하나 — 표 이름만 갈아 상향에서도 쓴다.

    :func:`_item_revision_table` 과 같은 이유로 헬퍼다 — 상향이 새 형태의 표를
    임시 이름으로 세워야 하는데 그 DDL을 거기 다시 적으면 형태의 진실이 둘이 된다.
    """
    return f"""
    -- §2.2·§4.3 이행 사건 — 옮겨 간 항목마다 한 줄(«어쩌다 여기 매달렸나»의 답).
    -- cause 어휘 둘: «대체이행»(시스템이 말없이 데려감 · 근거 = 대체 간선의 두
    -- 끝점) ⊥ «재배치»(행위자가 명시로 옮김 · 근거 간선이 없어 두 칸이 NULL).
    -- 두 사실은 사유가 다르므로 한 칸에 뭉개지 않는다 — NULL을 의미로 읽는 대신
    -- cause가 스스로 말한다.
    -- reason은 **재배치의 사유**(자유 산문·필수). 재배치는 갈래
    -- 둘 다 사유를 요구하므로(부모만 옮기든 태그까지 바꾸든) 그 사유가 판이
    -- 아니라 이 사건 열에 산다 — 부모만 옮기는 이사는 판을 세우지 않기 때문이다.
    -- 대체이행에는 사유 칸이 없다: 그건 행위자가 부른 이동이 아니라 대체가
    -- 데려간 것이고, 그 «왜»는 대체 간선의 근거 매듭이 답한다.
    CREATE TABLE IF NOT EXISTS {name} (
        seq        INTEGER PRIMARY KEY AUTOINCREMENT,
        child_no   INTEGER NOT NULL,
        old_parent INTEGER NOT NULL,
        new_parent INTEGER NOT NULL,
        cause      TEXT    NOT NULL,
        ground_from INTEGER,
        ground_to   INTEGER,
        reason     TEXT    CHECK (
                       (cause = '{CAUSE_RELOCATION}') = (reason IS NOT NULL)
                   ),
        at         REAL    NOT NULL
    );"""


def _parallel_table(name: str) -> str:
    """병립 간선 표의 CREATE 문 하나 — 표 이름만 갈아 상향에서도 쓴다.

    :func:`_item_revision_table` 과 같은 이유로 헬퍼다: 속성 어휘가 CHECK에
    박혀 있어 어휘 상향이 이 표를 다시 세워야 한다.
    """
    attributes = _sql_vocabulary(PARALLEL_ATTRIBUTES)
    return f"""
    CREATE TABLE IF NOT EXISTS {name} (
        seq         INTEGER PRIMARY KEY AUTOINCREMENT,
        from_no     INTEGER NOT NULL,
        to_no       INTEGER NOT NULL,
        attr        TEXT    NOT NULL CHECK (attr IN ({attributes})),
        ground_knot INTEGER CHECK (
                        attr <> '{PARALLEL_SUPERSEDES}'
                        OR ground_knot IS NOT NULL
                    ),
        at          REAL    NOT NULL
    );"""


def _tree_state_table(name: str, states: str) -> str:
    """파생 상태 표의 CREATE 문 하나 — 표 이름만 갈아 상향에서도 쓴다.

    :func:`_item_revision_table` 과 같은 이유로 헬퍼다: 어휘 상향이 이 표를
    새 CHECK로 다시 세워야 하는데(상태 낱말이 바뀌었다) 그 DDL을 거기 다시
    적으면 형태의 진실이 둘이 된다.
    """
    return f"""
    CREATE TABLE IF NOT EXISTS {name} (
        item_no          INTEGER PRIMARY KEY,
        state            TEXT    NOT NULL CHECK (state IN ({states})),
        close_no         INTEGER,
        is_open_leaf     INTEGER NOT NULL CHECK (is_open_leaf IN (0, 1)),
        child_knot_count INTEGER NOT NULL CHECK (child_knot_count >= 0),
        successor_no     INTEGER,
        {_close_basis_column()}
    );"""


_WORK_DISPOSITION_INDEX = "work_disposition_event_by_node"
_WORK_DISPOSITION_COLUMNS: Sequence[str] = (
    "seq", "node_no", "disposition_tag", "reason_text", "successor_no", "at",
)


def _citation_role_table(name: str) -> str:
    """인용 역할 사건 표의 DDL — 역할 어휘가 CHECK에 박혀 있어 어휘 상향이 이 표를 다시 세운다."""
    roles = _sql_vocabulary(CITATION_ROLE_TOKENS)
    return f"""CREATE TABLE IF NOT EXISTS {name} (
        seq          INTEGER PRIMARY KEY AUTOINCREMENT,
        citation_seq INTEGER NOT NULL,
        role         TEXT    NOT NULL CHECK (role IN ({roles})),
        at           REAL    NOT NULL,
        UNIQUE (citation_seq, role)
    );"""


_CITATION_ROLE_COLUMNS: Sequence[str] = ("seq", "citation_seq", "role", "at")


def _upgrade_citation_role_vocabulary(connection: sqlite3.Connection) -> bool:
    """역할 표의 CHECK가 지금 역할 어휘를 다 받지 않으면 표를 다시 세운다 — 세웠으면 참.

    역할이 더해지기 전의 저장소는 CHECK가 reflection_followup 하나만 받고, probe로 이름이 바뀌기 전의 저장소는 premise를
    받는다. 행은 다 옮기되, 옛 이름의 역할(:data:`CITATION_ROLE_RENAMED_FROM`)은 지금 이름으로 옮긴다.
    """
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (CITATION_ROLE_EVENT_TABLE,)
    ).fetchone()
    if row is None or all(_sql_literal(role) in str(row[0]) for role in CITATION_ROLE_TOKENS):
        return False
    logger.info("schema upgrade — widening the citation role vocabulary to %s", list(CITATION_ROLE_TOKENS))
    _rebuilt(
        connection,
        CITATION_ROLE_EVENT_TABLE,
        _citation_role_table(f"{CITATION_ROLE_EVENT_TABLE}_upgraded"),
        _CITATION_ROLE_COLUMNS,
        tuple(_renamed_role_expression() if column == "role" else column for column in _CITATION_ROLE_COLUMNS),
    )
    return True


def _renamed_role_expression() -> str:
    """옮기는 role 칸의 식 — 옛 이름은 지금 이름으로, 나머지는 그대로."""
    branches = " ".join(
        f"WHEN {_sql_literal(old)} THEN {_sql_literal(new)}" for old, new in CITATION_ROLE_RENAMED_FROM.items()
    )
    return f"CASE role {branches} ELSE role END"


def _work_disposition_table(name: str) -> str:
    """처분 표 한 벌의 CREATE 문 — 상향이 같은 문으로 새 표를 세운다."""
    dispositions = _sql_vocabulary(WORK_DISPOSITION_TOKENS)
    return f"""CREATE TABLE IF NOT EXISTS {name} (
        seq             INTEGER PRIMARY KEY AUTOINCREMENT,
        node_no         INTEGER NOT NULL,
        disposition_tag TEXT    NOT NULL
            CHECK (disposition_tag IN ({dispositions})),
        reason_text     TEXT,
        successor_no    INTEGER,
        at              REAL    NOT NULL,
        UNIQUE (node_no, successor_no),
        CHECK ((disposition_tag = '{WORK_DISPOSITION_LEGACY}'
                AND reason_text IS NOT NULL AND successor_no IS NULL)
            OR (disposition_tag = '{WORK_DISPOSITION_TAKEOVER}'
                AND successor_no IS NOT NULL))
    );"""


def _work_ledger_ddl() -> str:
    """판단 원장 넷의 DDL — 지우지 않는 사건 열 넷.

    CHECK는 형태가 질 수 있는 것만 진다: 어휘, 범위와 남은 형제 목록의 짝, 처분과
    그 재료(legacy ⇒ 사유 · takeover ⇒ 후계)의 짝, 그리고 «같은 node·같은 후계의
    처분은 하나»(UNIQUE). generation은 후계 여럿이 이어받을 수 있고,
    작업 축 node의 «처분은 하나»와 남은 형제가 정말 형제인지·순환이 없는지 같은 관계
    조건은 쓰기 검증이 진다(그 판정은 다른 표를 읽어야 한다). 남은 형제 목록은 JSON 배열 글이다 — 원장은
    그 목록으로 조회하지 않고 계산이 행째 읽는다.
    """
    scopes = _sql_vocabulary(COVERAGE_SCOPE_TOKENS)
    priorities = _sql_vocabulary(PRIORITY_TOKENS)
    actions = _sql_vocabulary(DEFERRAL_ACTION_TOKENS)
    return f"""
    -- 덮임 신고 — 작업 축 node(claimant)가 자기 현재 부모(covered)를
    -- 다 덮었다(full) ⊥ 덮었고 남은 것은 형제들이 진다(partial).
    CREATE TABLE IF NOT EXISTS {COVERAGE_CLAIM_EVENT_TABLE} (
        seq           INTEGER PRIMARY KEY AUTOINCREMENT,
        covered_no    INTEGER NOT NULL,
        claimant_no   INTEGER NOT NULL,
        scope_tag     TEXT    NOT NULL CHECK (scope_tag IN ({scopes})),
        remaining_nos TEXT    NOT NULL,
        at            REAL    NOT NULL,
        CHECK ((scope_tag = '{COVERAGE_SCOPE_FULL}' AND remaining_nos = '[]')
            OR (scope_tag = '{COVERAGE_SCOPE_PARTIAL}' AND remaining_nos <> '[]'))
    );
    CREATE INDEX IF NOT EXISTS coverage_claim_event_by_covered
        ON {COVERAGE_CLAIM_EVENT_TABLE} (covered_no);

    -- 처분 — legacy(사유) ⊥ takeover(후계). 같은 node·같은 후계는 하나.
    {_work_disposition_table(WORK_DISPOSITION_EVENT_TABLE)}
    CREATE INDEX IF NOT EXISTS {_WORK_DISPOSITION_INDEX}
        ON {WORK_DISPOSITION_EVENT_TABLE} (node_no);

    -- 우선순위 — node 하나에 거는 값. 지금 값은 마지막 사건이다.
    CREATE TABLE IF NOT EXISTS {WORK_PRIORITY_EVENT_TABLE} (
        seq          INTEGER PRIMARY KEY AUTOINCREMENT,
        node_no      INTEGER NOT NULL,
        priority_tag TEXT    NOT NULL CHECK (priority_tag IN ({priorities})),
        at           REAL    NOT NULL
    );

    -- 먼저 할 것 — waiting은 first가 끝난 뒤에 한다(add) ⊥ 그 간선을 푼다.
    CREATE TABLE IF NOT EXISTS {WORK_DEFERRAL_EVENT_TABLE} (
        seq        INTEGER PRIMARY KEY AUTOINCREMENT,
        waiting_no INTEGER NOT NULL,
        first_no   INTEGER NOT NULL,
        action_tag TEXT    NOT NULL CHECK (action_tag IN ({actions})),
        at         REAL    NOT NULL
    );"""


def _close_basis_column() -> str:
    """상태 표의 닫힘 근거 칸 하나 — 새 표와 상향의 ADD COLUMN이 같이 쓴다.

    NULL을 허용하는 이유는 둘이다: 열림·물러남에는 근거가 없고, 이 칸을 모르는
    옛 코드가 행을 쓰면 이 칸이 비어 남는다(그 표는 워터마크의 규칙 판으로 걸러져
    다시 선다). 근거와 상태의 정합은 행 값객체가 진다.
    """
    bases = _sql_vocabulary(CLOSE_BASIS_TOKENS)
    return (
        "close_basis      TEXT    CHECK (close_basis IS NULL"
        f" OR close_basis IN ({bases}))"
    )


# 워터마크의 새 칸 둘 — 새 표와 상향이 같은 정의를 쓴다. 기본값 0이
# 옛 코드가 다시 찍은 워터마크의 표식이 된다(:mod:`~lncontext.body.tree_fold` 의
# ``FOLD_RULE_VERSION`` 은 1부터다).
_WATERMARK_FOLLOWUP_COLUMNS: Sequence[str] = (
    "citation_role_seq INTEGER NOT NULL DEFAULT 0",
    "fold_rule_version INTEGER NOT NULL DEFAULT 0",
)
# 워터마크의 처분 눈금 — 처분 사건은 상태를 바꾸는 다섯째 사건 열이다.
# 기본값 0과 규칙 판의 상향이 «처분을 모르는 코드가 찍은 표»를 가른다.
_WATERMARK_DISPOSITION_COLUMNS: Sequence[str] = (
    "work_disposition_seq INTEGER NOT NULL DEFAULT 0",
)


def _ddl() -> str:
    states = _sql_vocabulary(STORED_TREE_STATES)
    kinds = _sql_vocabulary(RESERVATION_EVENT_KINDS)
    watermark_followup = ",\n        ".join(
        (*_WATERMARK_FOLLOWUP_COLUMNS, *_WATERMARK_DISPOSITION_COLUMNS)
    )
    dispositions = _sql_vocabulary(DEFAULT_DISPOSITION_VOCABULARY)
    provenance_kinds = _sql_vocabulary(PROVENANCE_KINDS)
    index_states = _sql_vocabulary(INDEX_STATES)
    return f"""
    {REQUEST_DDL}
    {STAGE_DEFINITION_DDL}
    {IDENTITY_DDL}
    {LABEL_DDL}
    {PROJECT_MESSAGE_DDL}
    {PROJECT_MESSAGE_READ_DDL}
    {INPUT_CONFRONTATION_DDL}
    -- §2.1 항목 판 열 — 이력은 별도 저장소가 아니라 이 한 열이다.
    {_item_revision_table("item_revision", dispositions)}
    CREATE INDEX IF NOT EXISTS item_revision_by_item
        ON item_revision (item_no);
    CREATE INDEX IF NOT EXISTS item_revision_by_digest
        ON item_revision (body_digest);
    -- §2.1 «역참조 색인 필수» — 검수 diff의 유일 재료라 판 열과 함께 세운다.
    CREATE INDEX IF NOT EXISTS item_revision_by_knot
        ON item_revision (knot_ref);

    -- §2.2 파생 — 항목당 최대 1(PK가 그 «최대 1»이다) · 생성 부모 불변.
    CREATE TABLE IF NOT EXISTS derivation (
        item_no        INTEGER PRIMARY KEY,
        born_parent    INTEGER NOT NULL,
        current_parent INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS derivation_by_current_parent
        ON derivation (current_parent);
    CREATE INDEX IF NOT EXISTS derivation_by_born_parent
        ON derivation (born_parent);

    {_derivation_migration_table("derivation_migration")}
    CREATE INDEX IF NOT EXISTS derivation_migration_by_child
        ON derivation_migration (child_no);

    -- §2.2 인용 — 눕는 순간 대상의 현행 판 서수를 스탬프(그때-판 고정).
    CREATE TABLE IF NOT EXISTS citation (
        seq            INTEGER PRIMARY KEY AUTOINCREMENT,
        from_no        INTEGER NOT NULL,
        to_no          INTEGER NOT NULL,
        target_ordinal INTEGER NOT NULL CHECK (target_ordinal >= 1),
        at             REAL    NOT NULL
    );
    CREATE INDEX IF NOT EXISTS citation_by_from ON citation (from_no);
    CREATE INDEX IF NOT EXISTS citation_by_to ON citation (to_no);

    -- The design related 연결 — 대면의 related 답이 눕는 제 표. 칸은 인용과 같고
    -- (from = 답한 초안, to = 대상, 그때-판 스탬프), 읽는 쪽은 방향 없이 읽는다.
    CREATE TABLE IF NOT EXISTS {RELATED_LINK_TABLE} (
        seq            INTEGER PRIMARY KEY AUTOINCREMENT,
        from_no        INTEGER NOT NULL,
        to_no          INTEGER NOT NULL,
        target_ordinal INTEGER NOT NULL CHECK (target_ordinal >= 1),
        at             REAL    NOT NULL
    );
    CREATE INDEX IF NOT EXISTS related_link_by_from ON {RELATED_LINK_TABLE} (from_no);
    CREATE INDEX IF NOT EXISTS related_link_by_to ON {RELATED_LINK_TABLE} (to_no);

    {STRUCTURED_SPEC_DDL}

    -- 인용의 역할 사건 — 이미 누운 인용에 나중에 더하는 유일한
    -- 사건이다. 새 간선이 아니라 인용의 순번을 가리키고, 지우지 않는다. 같은 인용에
    -- 같은 역할은 한 번만 눕는다(재호출은 무변경 성공).
    {_citation_role_table(CITATION_ROLE_EVENT_TABLE)}

    {_work_ledger_ddl()}

    -- §2.2 병립 — 신 → 구 · 대체는 근거 매듭 보유(CHECK가 그 요구를 형태로).
    {_parallel_table("parallel")}
    CREATE INDEX IF NOT EXISTS parallel_by_from ON parallel (from_no);
    CREATE INDEX IF NOT EXISTS parallel_by_to ON parallel (to_no, attr);

    -- §2.4 예약 원장 — 사건 여섯. 상태는 칸이 아니라 이 열의 계산이다.
    CREATE TABLE IF NOT EXISTS reservation_event (
        seq     INTEGER PRIMARY KEY AUTOINCREMENT,
        res_no  INTEGER NOT NULL,
        kind    TEXT    NOT NULL CHECK (kind IN ({kinds})),
        at      REAL    NOT NULL,
        payload TEXT    NOT NULL
    );
    CREATE INDEX IF NOT EXISTS reservation_event_by_res
        ON reservation_event (res_no);

    -- 파생 상태 표 — 항목마다 한 행. 사건이 아니라 계산이고,
    -- 아래 워터마크가 «어디까지 반영했나»를 스스로 말한다. 미상이 앉을 수 없는
    -- 것은 표를 세우는 계산에 잘림이 없기 때문이다.
    {_tree_state_table(TREE_STATE_TABLE, states)}
    CREATE INDEX IF NOT EXISTS tree_state_by_open_leaf
        ON {TREE_STATE_TABLE} (is_open_leaf);

    -- 워터마크 한 행 — 반영한 마지막 사건의 좌표 셋. 행 자체가 없는 것이 «옛
    -- 저장소»의 표식이고, 그 자리에서 전량 재구축이 돈다.
    CREATE TABLE IF NOT EXISTS {TREE_STATE_WATERMARK_TABLE} (
        only_row      INTEGER PRIMARY KEY CHECK (only_row = 1),
        birth         INTEGER NOT NULL,
        migration_seq INTEGER NOT NULL,
        parallel_seq  INTEGER NOT NULL,
        {watermark_followup}
    );

    -- 복구 병합의 출처 대응 — 원본 (출처, 번호) 하나가 대상의
    -- 번호 하나에 대응한다. 같은 출처의 같은 번호를 다른 계획으로 다시 편입하는
    -- 것을 이 PK가 막고, 대상 번호의 역조회가 «이 항목이 어디서 왔나»를 답한다.
    CREATE TABLE IF NOT EXISTS {RECOVERY_PROVENANCE_TABLE} (
        source_id   TEXT    NOT NULL,
        source_no   INTEGER NOT NULL,
        target_no   INTEGER NOT NULL,
        recovery_id TEXT    NOT NULL,
        kind        TEXT    NOT NULL CHECK (kind IN ({provenance_kinds})),
        PRIMARY KEY (source_id, source_no)
    );
    CREATE INDEX IF NOT EXISTS recovery_provenance_by_target
        ON {RECOVERY_PROVENANCE_TABLE} (target_no);

    -- 적용 영수증 — 복구 건 하나에 한 행. 같은 건의 재호출은 이
    -- 행을 조회하고, 같은 건·다른 계획은 거절한다. 색인 상태는 DB 확정과 별도의
    -- 단계라 칸으로 갈린다.
    CREATE TABLE IF NOT EXISTS {RECOVERY_RECEIPT_TABLE} (
        recovery_id     TEXT    PRIMARY KEY,
        plan_digest     TEXT    NOT NULL,
        source_id       TEXT    NOT NULL,
        mapping_digest  TEXT    NOT NULL,
        node_count      INTEGER NOT NULL,
        revision_count  INTEGER NOT NULL,
        citation_count  INTEGER NOT NULL,
        parallel_count  INTEGER NOT NULL,
        migration_count INTEGER NOT NULL,
        applied_at      REAL    NOT NULL,
        index_state     TEXT    NOT NULL CHECK (index_state IN ({index_states}))
    );

    -- 원본의 stage 이름에 사람이 준 답 — 덧붙기만 하고, 같은 출처의 같은
    -- 글자는 마지막 줄이 선다. entry_name 은 새 stage 로 들어올 때의 이름이다.
    CREATE TABLE IF NOT EXISTS {RECOVERY_STAGE_ANSWER_TABLE} (
        seq         INTEGER PRIMARY KEY AUTOINCREMENT,
        source_name TEXT    NOT NULL,
        source_word TEXT    NOT NULL,
        stage_id    TEXT    NOT NULL,
        entry_name  TEXT,
        answered_at REAL    NOT NULL,
        answered_by TEXT
    );
    """


def _verify_shape(connection: sqlite3.Connection) -> None:
    """열린 저장소가 **기대 형태와 정확히 같은가** — 아니면 loud raise .

    ★**왜 이 검사가 생겼나**: 2026-08-13 사고의 형태는 «상향 함수가 표마다 개별이라
    하나를 빠뜨려도 조용하다»였다. 빠뜨린 표는 기동에서 아무 말도 안 하고, 몇 시간
    뒤 그 표를 처음 만지는 문에서 죽는다 — 그것도 dogfood 저장소에서만. 검사가 서면
    같은 빠뜨림이 «기동 즉시, 어느 표의 어느 칸이 없다»로 뜬다. 규칙 14의 결이다:
    **선행조건은 기억을 요구하지 않는다**(«상향을 잊지 말자»는 경고문은 이미 한 번
    졌다 — :func:`_upgrade_item_revision` 의 도크가 바로 그 경고였다).

    기대 형태는 :func:`_ddl` **하나**에서 나온다 — 빈 메모리 저장소에 같은 DDL을
    태워 읽는다. 목록을 손으로 베끼면 형태의 진실이 둘이 되어, 검사기 자신이 다음
    번 빠뜨림의 자리가 된다.

    누락도 잉여도 똑같이 raise 한다. 잉여는 «새 코드가 만든 저장소를 옛 코드로
    열었다»는 신호이고, 그 조합은 조용히 도는 편이 더 위험하다.
    """
    expected = expected_shape()
    for table, columns in sorted(expected.items()):
        actual = {
            str(column[1])
            for column in connection.execute(f"PRAGMA table_info({table})")
        }
        if actual == columns:
            continue
        missing = " · ".join(sorted(columns - actual)) or "(none)"
        extra = " · ".join(sorted(actual - columns)) or "(none)"
        raise RuntimeError(
            f"the schema differs from what is expected — table "
            f"{table!r}: absent columns {missing} · unknown columns "
            f"{extra}. A commit that changed the shape did not add "
            "the upgrade for that table; opening it quietly would "
            "only fail at the first tool that touches the table."
        )
    logger.debug(
        "schema matches — %d tables are as expected", len(expected)
    )


def expected_shape() -> "dict[str, set[str]]":
    """DDL이 세우는 표와 그 칸들 — **기대 형태의 유일한 출처**(공개).

    기동 검사(:func:`_verify_shape`)와 보관(:mod:`~lncontext.archive`)이 같은
    자리에서 형태를 읽는다 — 목록을 두 번 적으면 그중 하나가 반드시 낡는다
    (형태 지식이 둘로 갈려 하나가 낡는 병이 실제로 났던 자리다).

    ★**파생 상태 표 둘도 형태의 일부이고 보관물에 실린다**(사용자
    결정): 사건 열만 남기고 파생 표를 «재구성 가능»으로 미루면 재구성 코드가 곧
    두 번째 형태 지식이 되고, 그것이 낡는 날 복원이 조용히 틀어진다. 되붓기는
    실린 그대로 부은 뒤 워터마크를 사건 열과 대조해 어긋날 때만 다시 세운다.
    :data:`DERIVED_TABLES` 는 보관이 «빈 저장소» 판정에서 설치가 심은 행을 빼고
    되붓기 전에 비우는 자리를 가리킬 뿐, 형태에서 빠지는 이름이 아니다.
    """
    blank = sqlite3.connect(":memory:")
    try:
        blank.executescript(_ddl())
        tables = [
            str(row[0])
            for row in blank.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: {
                str(column[1])
                for column in blank.execute(f"PRAGMA table_info({table})")
            }
            for table in tables
        }
    finally:
        blank.close()


def _upgrade_item_revision(connection: sqlite3.Connection) -> bool:
    """이미 선 판 열을 **재분류를 받는 형태**로 올린다 — 올렸으면 참.

    ``CREATE TABLE IF NOT EXISTS`` 는 이미 있는 표를 쳐다보지도 않으므로, 동사
    어휘(``retag``)와 ``note`` 칸이 옛 저장소에는 영영 안 들어온다. 그러면 새 문이
    **옛 저장소에서만** 죽는다 — 첫 재분류가 ``IntegrityError`` 로 터지는 자리이고,
    그건 설계된 거절이 아니라 사고다(dogfood 저장소가 정확히 그 자리에 있다).

    형태의 표식은 ``note`` 칸의 유무다 — 두 변경이 언제나 함께 들어오므로 칸 하나가
    형태 전체를 말한다. 상향은 «새 표 → 행 복사 → 옛 표 폐기 → 개명»이고, 복사한
    행 수가 다르면 **loud raise** 한다(조용한 부분 이관은 이력의 유실이다).
    """
    columns = connection.execute(
        "PRAGMA table_info(item_revision)"
    ).fetchall()
    if not columns:
        return False  # 방금 세운 새 저장소 — 상향할 것이 없다.
    if any(str(column[1]) == "note" for column in columns):
        return False  # 이미 새 형태다(멱등).
    row = connection.execute(
        "SELECT COUNT(*) FROM item_revision"
    ).fetchone()
    before = int(row[0])
    logger.info(
        "schema upgrade — adding the retag verb and the note column "
        "to the revision series (%d rows)",
        before,
    )
    dispositions = _sql_vocabulary(DEFAULT_DISPOSITION_VOCABULARY)
    # ★``executescript`` 를 쓰지 않는다: 그 함수는 열린 트랜잭션을 **먼저
    # 커밋**하므로, 상향이 :func:`install_schema` 의 한 트랜잭션 안에 있으려면
    # 문장을 하나씩 쳐야 한다(동시 기동에서 상향 둘이 겹치지 않게 하는 것이 그
    # 트랜잭션의 목적이다).
    connection.execute("DROP TABLE IF EXISTS item_revision_upgraded")
    connection.execute(
        _item_revision_table("item_revision_upgraded", dispositions)
    )
    # ★**복사하며 어휘도 갈아 끼운다**: 새 표의 CHECK는 토큰 어휘라, 옛
    # 한국어 처분을 그대로 부으면 이 상향 자체가 IntegrityError로 죽는다.
    # 표 밖의 값은 CASE의 ELSE가 그대로 둔다.
    verdict_case = _sql_case(
        "disposition",
        _translatable(
            LEGACY_DISPOSITIONS,
            frozenset(DEFAULT_DISPOSITION_VOCABULARY),
        ),
    )
    connection.execute(
        "INSERT INTO item_revision_upgraded ("
        " birth, item_no, ordinal, verb, stage_id, gist, body, body_digest,"
        " knot_ref, disposition, note, captured_at, actor, caller_key"
        f") SELECT birth, item_no, ordinal, verb, stage_id, gist, body,"
        f" body_digest, knot_ref, {verdict_case}, NULL, captured_at, actor, NULL"
        " FROM item_revision"
    )
    moved = int(
        connection.execute(
            "SELECT COUNT(*) FROM item_revision_upgraded"
        ).fetchone()[0]
    )
    if moved != before:
        raise RuntimeError(
            f"the revision series upgrade lost rows: old table "
            f"{before} rows -> new table {moved} rows. That is lost "
            "history, so the upgrade stops and the old table stays."
        )
    connection.execute("DROP TABLE item_revision")
    connection.execute(
        "ALTER TABLE item_revision_upgraded RENAME TO item_revision"
    )
    logger.info(
        "schema upgrade done — %d revision rows moved unchanged",
        moved,
    )
    return True


def _upgrade_derivation_migration(connection: sqlite3.Connection) -> bool:
    """이미 선 이행 사건 열에 ``cause`` 칸을 들인다 — 올렸으면 참.

    ★**상향은 표 하나의 일이 아니다**(2026-08-13 실 사고): 재배치의 신설은 표
    **둘**을 바꿨는데(판 열의 ``retag``·``note`` · 이 표의 ``cause``) 상향이 판 열
    에만 붙어 있었다. 그래서 :func:`_upgrade_item_revision` 이 예견한 바로 그 병이
    옆 표에서 그대로 났다 — dogfood 저장소의 첫 재배치가 ``no column named cause``
    로 죽었고, 그 예외가 안 잡혀 **서버 프로세스까지** 내려갔다. 형태를 바꿀 때
    상향을 함께 두는 것은 규율이 아니라 이 함수의 존재가 지는 몫이다.

    형태의 표식은 ``cause`` 칸의 유무다. 옛 행의 사유는 **대체이행**으로 채운다 —
    지어내는 값이 아니라 사실이다(재배치 문이 서기 전의 이행은 대체이행뿐이었다).
    상향은 «새 표 → 행 복사 → 옛 표 폐기 → 개명»이고, 행 수가 다르면 loud raise다.
    """
    columns = connection.execute(
        "PRAGMA table_info(derivation_migration)"
    ).fetchall()
    if not columns:
        return False  # 방금 세운 새 저장소 — 상향할 것이 없다.
    if any(str(column[1]) == "cause" for column in columns):
        return False  # 이미 새 형태다(멱등).
    before = int(
        connection.execute(
            "SELECT COUNT(*) FROM derivation_migration"
        ).fetchone()[0]
    )
    logger.info(
        "schema upgrade — adding the cause column to the migration "
        "event series (%d rows)",
        before,
    )
    # 문장을 하나씩 치는 이유는 :func:`_upgrade_item_revision` 과 같다.
    connection.execute("DROP TABLE IF EXISTS derivation_migration_upgraded")
    connection.execute(
        _derivation_migration_table("derivation_migration_upgraded")
    )
    connection.execute(
        "INSERT INTO derivation_migration_upgraded ("
        " seq, child_no, old_parent, new_parent, cause, ground_from,"
        " ground_to, at"
        ") SELECT seq, child_no, old_parent, new_parent, ?, ground_from,"
        " ground_to, at FROM derivation_migration",
        (CAUSE_SUPERSESSION,),
    )
    moved = int(
        connection.execute(
            "SELECT COUNT(*) FROM derivation_migration_upgraded"
        ).fetchone()[0]
    )
    if moved != before:
        raise RuntimeError(
            f"the migration event upgrade lost rows: old table "
            f"{before} rows -> new table {moved} rows. That is lost "
            "history, so the upgrade stops and the old table stays."
        )
    connection.execute("DROP TABLE derivation_migration")
    connection.execute(
        "ALTER TABLE derivation_migration_upgraded"
        " RENAME TO derivation_migration"
    )
    logger.info(
        "schema upgrade done — %d migration event rows moved "
        "unchanged",
        moved,
    )
    return True


def _upgrade_migration_reason(connection: sqlite3.Connection) -> bool:
    """이미 선 이행 사건 열에 ``reason`` 칸을 들인다 — 올렸으면 참.

    재배치가 **두 갈래 모두** 사유를 요구하게 되면서 생긴 칸이다. 부모만 옮기는
    이사는 판을 세우지 않으므로 그 사유가 실릴 자리가 이 사건 열뿐이고, 저장
    형태의 CHECK가 «재배치 ⇔ 사유 있음»을 진다.

    ★**옛 재배치 행을 그냥 둘 수 없다**: NULL로 옮기면 그 CHECK가 곧바로 거짓이
    되어 상향 자체가 실패하고, 저장소가 안 열린다. 그렇다고 사유를 지어낼 수도
    없으므로 :data:`UNRECORDED_RELOCATION_REASON` — «그 시절엔 묻지 않았다»는
    사실의 표기 — 를 채우고 **몇 행을 그렇게 채웠는지 로그로 띄운다**(:
    조용한 채움은 지어낸 사유와 구별되지 않는다). 대체이행 행은 NULL 그대로다.

    형태의 표식은 ``reason`` 칸의 유무다. :func:`_upgrade_derivation_migration`
    이 먼저 돌아 표를 새 DDL로 다시 세웠다면 이 칸이 이미 있으므로 여기서는
    아무것도 안 한다(멱등).
    """
    columns = connection.execute(
        "PRAGMA table_info(derivation_migration)"
    ).fetchall()
    if not columns:
        return False  # 방금 세운 새 저장소 — 상향할 것이 없다.
    if any(str(column[1]) == "reason" for column in columns):
        return False  # 이미 새 형태다(멱등).
    before = int(
        connection.execute(
            "SELECT COUNT(*) FROM derivation_migration"
        ).fetchone()[0]
    )
    relocations = int(
        connection.execute(
            "SELECT COUNT(*) FROM derivation_migration WHERE cause = ?",
            (CAUSE_RELOCATION,),
        ).fetchone()[0]
    )
    logger.info(
        "schema upgrade — adding the relocation reason column to "
        "the migration event series (%d rows, of which %d old "
        "relocations are filled with %r)",
        before,
        relocations,
        UNRECORDED_RELOCATION_REASON,
    )
    # 문장을 하나씩 치는 이유는 :func:`_upgrade_item_revision` 과 같다.
    connection.execute("DROP TABLE IF EXISTS derivation_migration_upgraded")
    connection.execute(
        _derivation_migration_table("derivation_migration_upgraded")
    )
    # 어휘도 함께 갈아 끼운다 — 새 표의 CHECK는 토큰으로 «재배치 ⇔ 사유 있음»을
    # 지므로, 옛 사유 낱말을 그대로 부으면 그 CHECK가 거짓이 된다.
    cause_case = _sql_case("cause", LEGACY_MIGRATION_CAUSES)
    connection.execute(
        "INSERT INTO derivation_migration_upgraded ("
        " seq, child_no, old_parent, new_parent, cause, ground_from,"
        " ground_to, reason, at"
        f") SELECT seq, child_no, old_parent, new_parent, {cause_case},"
        f" ground_from, ground_to,"
        f" CASE WHEN {cause_case} = ?1 THEN ?2 ELSE NULL END, at"
        " FROM derivation_migration",
        (CAUSE_RELOCATION, UNRECORDED_RELOCATION_REASON),
    )
    moved = int(
        connection.execute(
            "SELECT COUNT(*) FROM derivation_migration_upgraded"
        ).fetchone()[0]
    )
    if moved != before:
        raise RuntimeError(
            f"the migration event upgrade lost rows: old table "
            f"{before} rows -> new table {moved} rows. That is lost "
            "history, so the upgrade stops and the old table stays."
        )
    connection.execute("DROP TABLE derivation_migration")
    connection.execute(
        "ALTER TABLE derivation_migration_upgraded"
        " RENAME TO derivation_migration"
    )
    logger.info(
        "schema upgrade done — %d migration event rows (%d "
        "relocations carry a reason)",
        moved,
        relocations,
    )
    return True


def _translatable(
    table: Mapping[str, str], known: "Sequence[str] | frozenset[str]"
) -> Dict[str, str]:
    """옛 값 → 토큰의 표 중 **이 저장소가 실제로 쓰는 토큰만** 남긴다.

    도메인 정의가 제 어휘를 준 저장소는 기본 사슬의 낱말을 쓰지 않으므로 표에
    걸릴 것이 없다. 그래도 «하필 같은 낱말을 쓰는 도메인»이 있을 수 있어서, 그
    저장소의 어휘 안에 없는 토큰으로는 갈아 끼우지 않는다 — 남의 토큰으로
    바꾸면 그 저장소의 층 판정이 통째로 어긋난다.
    """
    return {old: new for old, new in table.items() if new in known}


def _sql_literal(word: str) -> str:
    """어휘 낱말 하나를 SQL 리터럴로 — 따옴표가 든 낱말은 애초에 거절한다."""
    if "'" in word:
        raise ValueError(
            f"a vocabulary word cannot contain a single quote: "
            f"{word!r}"
        )
    return f"'{word}'"


def _sql_case(column: str, table: Mapping[str, str]) -> str:
    """옛 값 → 토큰의 CASE 식. **표 밖의 값은 그대로 둔다**(ELSE가 그 몫이다).

    표가 비면 칸 이름 그대로 — 갈아 끼울 것이 없는 저장소에서 CASE가 서면 그
    자체가 «무엇인가 일어난다»는 거짓 신호다.
    """
    if not table:
        return column
    whens = " ".join(
        f"WHEN {_sql_literal(old)} THEN {_sql_literal(new)}"
        for old, new in table.items()
    )
    return f"CASE {column} {whens} ELSE {column} END"


def _legacy_count(
    connection: sqlite3.Connection,
    table: str,
    column: str,
    words: Sequence[str],
) -> int:
    """그 칸에 옛 값이 몇 행이나 남아 있는가 — 상향의 표식이자 로그의 재료."""
    if not words:
        return 0
    marks = ", ".join("?" for _ in words)
    row = connection.execute(
        f"SELECT COUNT(*) FROM {table} WHERE {column} IN ({marks})",
        tuple(words),
    ).fetchone()
    return int(row[0])


def _upgrade_vocabulary_tokens(connection: sqlite3.Connection) -> bool:
    """저장된 **어휘 값**을 한국어에서 토큰으로 올린다 — 올렸으면 참.

    ★**칸이 아니라 값이 바뀐 상향이라 표식이 다르다**: 앞의 셋은 «그 칸이
    있는가»로 멱등을 얻지만 여기서는 그럴 칸이 없다. 표식은 **옛 값의 존재**이고,
    한 행이라도 남아 있으면 아직 안 올라간 저장소다. 올린 뒤에는 옛 값이 0행이라
    다시 돌아도 아무것도 안 한다.

    ★**표를 다시 세우는 이유는 CHECK다**: 어휘가 든 칸 넷(``disposition`` ·
    ``parallel.attr`` · ``derivation_migration.reason`` 의 조건 · ``tree_state.
    state``)에는 옛 낱말이 박힌 CHECK가 서 있어서, 제자리 UPDATE는 그 CHECK에
    걸려 죽는다. 그래서 «새 표 → 값을 갈아 끼우며 복사 → 옛 표 폐기 → 개명»이고,
    행 수가 어긋나면 loud raise 한다(조용한 부분 이관은 이력의 유실이다).
    예약 원장의 페이로드만은 CHECK 없는 자유 JSON이라 행을 고쳐 쓴다.

    ★**남의 어휘는 손대지 않는다**: 도메인 정의가 제 어휘를 준 저장소는 기본
    사슬의 아홉 이름을 쓰지 않으므로 표에 걸릴 것이 없고, 그래도 :func:
    `_translatable` 이 «그 토큰이 이 저장소의 어휘 안인가»로 한 번 더 거른다.
    """
    verdicts = _translatable(
        LEGACY_DISPOSITIONS,
        frozenset(DEFAULT_DISPOSITION_VOCABULARY),
    )
    counts = {
        "disposition": _legacy_count(
            connection, "item_revision", "disposition", tuple(verdicts)
        ),
        "parallel.attr": _legacy_count(
            connection,
            "parallel",
            "attr",
            tuple(LEGACY_PARALLEL_ATTRIBUTES),
        ),
        "migration.cause": _legacy_count(
            connection,
            "derivation_migration",
            "cause",
            tuple(LEGACY_MIGRATION_CAUSES),
        ),
        "migration.reason": _legacy_count(
            connection,
            "derivation_migration",
            "reason",
            tuple(LEGACY_MIGRATION_REASONS),
        ),
        "tree_state.state": _legacy_count(
            connection, TREE_STATE_TABLE, "state", tuple(LEGACY_TREE_STATES)
        ),
        "reservation_event.payload": _legacy_payload_count(connection),
    }
    if not any(counts.values()):
        return False
    logger.info(
        "schema upgrade — lifting the stored vocabulary to tokens: "
        "%s",
        " · ".join(
            f"{name} {count} rows" for name, count in counts.items()
        ),
    )
    _rebuild_item_revision_vocabulary(connection, verdicts)
    _rebuild_parallel_vocabulary(connection)
    _rebuild_migration_vocabulary(connection)
    _rebuild_tree_state_vocabulary(connection)
    payloads = _upgrade_reservation_payloads(connection)
    logger.info(
        "schema upgrade done — the vocabulary was lifted to tokens "
        "(%d draft payload rows included)",
        payloads,
    )
    return True


def _rebuilt(
    connection: sqlite3.Connection,
    table: str,
    create: str,
    columns: Sequence[str],
    selected: Sequence[str],
) -> None:
    """표 하나를 새 형태로 다시 세우고 값을 갈아 끼우며 옮긴다 — 행 수 대조까지.

    앞선 상향 셋과 같은 몸짓이고 같은 이유로 ``executescript`` 를 안 쓴다(그
    함수는 열린 트랜잭션을 먼저 커밋한다). 다른 것은 **어느 표든 받는다**는 점
    하나뿐이라, 어휘가 든 표 넷이 각자 같은 스무 줄을 갖지 않는다.
    """
    staging = f"{table}_upgraded"
    before = int(
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    )
    connection.execute(f"DROP TABLE IF EXISTS {staging}")
    connection.execute(create)
    connection.execute(
        f"INSERT INTO {staging} ({', '.join(columns)})"
        f" SELECT {', '.join(selected)} FROM {table}"
    )
    moved = int(
        connection.execute(f"SELECT COUNT(*) FROM {staging}").fetchone()[0]
    )
    if moved != before:
        raise RuntimeError(
            f"the vocabulary upgrade of {table} lost rows: old "
            f"table {before} rows -> new table {moved} rows. That "
            "is lost history, so the upgrade stops and the old "
            "table stays."
        )
    connection.execute(f"DROP TABLE {table}")
    connection.execute(f"ALTER TABLE {staging} RENAME TO {table}")
    logger.info(
        "table rebuild — %s: %d rows moved to the new table",
        table,
        moved,
    )


_ITEM_REVISION_COLUMNS: Sequence[str] = (
    "birth",
    "item_no",
    "ordinal",
    "verb",
    "stage_id",
    "gist",
    "body",
    "body_digest",
    "knot_ref",
    "disposition",
    "note",
    "captured_at",
    "actor",
    "caller_key",
)

_MIGRATION_COLUMNS: Sequence[str] = (
    "seq",
    "child_no",
    "old_parent",
    "new_parent",
    "cause",
    "ground_from",
    "ground_to",
    "reason",
    "at",
)

_PARALLEL_TABLE_COLUMNS: Sequence[str] = (
    "seq",
    "from_no",
    "to_no",
    "attr",
    "ground_knot",
    "at",
)

_TREE_STATE_COLUMNS: Sequence[str] = (
    "item_no",
    "state",
    "close_no",
    "is_open_leaf",
    "child_knot_count",
    "successor_no",
)


def _rebuild_item_revision_vocabulary(
    connection: sqlite3.Connection,
    verdicts: Mapping[str, str],
) -> None:
    """판 열의 처분을 토큰으로 — 표 밖의 값은 그대로 남는다."""
    dispositions = _sql_vocabulary(DEFAULT_DISPOSITION_VOCABULARY)
    selected = list(_ITEM_REVISION_COLUMNS)
    selected[_ITEM_REVISION_COLUMNS.index("disposition")] = _sql_case(
        "disposition", verdicts
    )
    _rebuilt(
        connection,
        "item_revision",
        _item_revision_table("item_revision_upgraded", dispositions),
        _ITEM_REVISION_COLUMNS,
        selected,
    )


def _rebuild_parallel_vocabulary(connection: sqlite3.Connection) -> None:
    """병립의 속성을 토큰으로 — CHECK가 옛 낱말을 물고 있어 표를 다시 세운다."""
    selected = list(_PARALLEL_TABLE_COLUMNS)
    selected[_PARALLEL_TABLE_COLUMNS.index("attr")] = _sql_case(
        "attr", LEGACY_PARALLEL_ATTRIBUTES
    )
    _rebuilt(
        connection,
        "parallel",
        _parallel_table("parallel_upgraded"),
        _PARALLEL_TABLE_COLUMNS,
        selected,
    )


def _rebuild_migration_vocabulary(connection: sqlite3.Connection) -> None:
    """이행 사건의 사유 어휘와 «사유 미기록» 고정 문구를 토큰·새 문구로."""
    selected = list(_MIGRATION_COLUMNS)
    selected[_MIGRATION_COLUMNS.index("cause")] = _sql_case(
        "cause", LEGACY_MIGRATION_CAUSES
    )
    selected[_MIGRATION_COLUMNS.index("reason")] = _sql_case(
        "reason", LEGACY_MIGRATION_REASONS
    )
    _rebuilt(
        connection,
        "derivation_migration",
        _derivation_migration_table("derivation_migration_upgraded"),
        _MIGRATION_COLUMNS,
        selected,
    )


def _rebuild_tree_state_vocabulary(connection: sqlite3.Connection) -> None:
    """파생 상태 표의 상태 낱말을 토큰으로.

    재계산으로 갈음하지 않는 이유는 워터마크다 — 표는 «어디까지 반영했나»를
    스스로 말하고 그 좌표는 어휘와 무관하게 여전히 맞다. 값만 갈아 끼우면
    재구축 없이 그대로 참이 된다.
    """
    selected = list(_TREE_STATE_COLUMNS)
    selected[_TREE_STATE_COLUMNS.index("state")] = _sql_case(
        "state", LEGACY_TREE_STATES
    )
    _rebuilt(
        connection,
        TREE_STATE_TABLE,
        _tree_state_table(
            f"{TREE_STATE_TABLE}_upgraded",
            _sql_vocabulary(STORED_TREE_STATES),
        ),
        _TREE_STATE_COLUMNS,
        selected,
    )
    # 옮긴 칸은 닫힘 근거를 싣지 않는다 — 표를 옛 규칙의 것으로 표시해 같은 설치 트랜잭션의
    # :func:`_bootstrap_tree_state` 가 근거까지 다시 세우게 한다. 근거 없는 resolved 행은 읽기마다 죽는다.
    # 규칙 판 칸이 아직 없는 옛 표면 뒤의 상향(_upgrade_followup_closure)이 기본값 0으로 덧붙이므로 같은 결과다.
    if "fold_rule_version" in _columns_of(connection, TREE_STATE_WATERMARK_TABLE):
        connection.execute(f"UPDATE {TREE_STATE_WATERMARK_TABLE} SET fold_rule_version = 0")


_PAYLOAD_VOCABULARIES: Sequence[str] = tuple(LEGACY_HIT_RESPONSES) + tuple(
    LEGACY_CANCEL_REASONS
)


def _legacy_payload_count(connection: sqlite3.Connection) -> int:
    """옛 어휘가 든 예약 사건이 몇 행인가 — 표식이자 로그의 재료."""
    return sum(
        1
        for _ in _legacy_payload_rows(connection)
    )


def _legacy_payload_rows(
    connection: sqlite3.Connection,
) -> "list[tuple[int, str]]":
    """옛 어휘가 실제로 든 (seq, payload) 행들 — 문자열 포함으로 좁힌 뒤 판정."""
    rows = connection.execute(
        "SELECT seq, payload FROM reservation_event"
        " WHERE kind IN ('answered', 'cancelled')"
    ).fetchall()
    picked = []
    for seq, payload in rows:
        text = str(payload)
        if any(word in text for word in _PAYLOAD_VOCABULARIES):
            picked.append((int(seq), text))
    return picked


def _upgrade_reservation_payloads(connection: sqlite3.Connection) -> int:
    """예약 원장 페이로드 안의 히트 응답·취소 사유를 토큰으로 — 고친 행 수.

    페이로드는 CHECK 없는 자유 JSON이라 표를 다시 세우지 않는다. 문자열 치환이
    아니라 **JSON을 읽어 값만** 갈아 끼운다 — 본문 사본이 실린 옛 페이로드에서
    같은 낱말이 산문으로 등장할 수 있어서, 문자열 치환은 남의 글을 고친다.
    """
    changed = 0
    for seq, text in _legacy_payload_rows(connection):
        payload = json.loads(text)
        if not isinstance(payload, dict):
            continue
        updated = dict(payload)
        responses = updated.get("responses")
        if isinstance(responses, dict):
            updated["responses"] = {
                key: LEGACY_HIT_RESPONSES.get(str(word), word)
                for key, word in responses.items()
            }
        reason = updated.get("reason")
        if isinstance(reason, str):
            updated["reason"] = LEGACY_CANCEL_REASONS.get(reason, reason)
        if updated == payload:
            continue
        connection.execute(
            "UPDATE reservation_event SET payload = ? WHERE seq = ?",
            (json.dumps(updated, ensure_ascii=False), seq),
        )
        changed += 1
    return changed


def _upgrade_followup_closure(connection: sqlite3.Connection) -> bool:
    """파생 표 둘에 반성 후속 연결의 칸 셋을 **덧붙인다** — 붙였으면 참.

    표식은 «그 칸이 있는가»다. 행을 옮기지 않는 ``ALTER TABLE ADD COLUMN`` 이라 옛
    코드가 같은 저장소를 함께 여는 동안에도 안전하다(모듈 도크). 역할 사건 표
    자체는 DDL의 ``CREATE TABLE IF NOT EXISTS`` 가 이미 세웠다.

    붙인 직후의 워터마크는 규칙 판이 0이라, 같은 설치 트랜잭션의
    :func:`_bootstrap_tree_state` 가 그것을 보고 표를 새 규칙으로 다시 세운다.
    """
    added: list[str] = []
    state_columns = _columns_of(connection, TREE_STATE_TABLE)
    if "close_basis" not in state_columns:
        connection.execute(
            f"ALTER TABLE {TREE_STATE_TABLE} ADD COLUMN"
            f" {_close_basis_column()}"
        )
        added.append(f"{TREE_STATE_TABLE}.close_basis")
    mark_columns = _columns_of(connection, TREE_STATE_WATERMARK_TABLE)
    for column in _WATERMARK_FOLLOWUP_COLUMNS:
        name = column.split()[0]
        if name in mark_columns:
            continue
        connection.execute(
            f"ALTER TABLE {TREE_STATE_WATERMARK_TABLE} ADD COLUMN {column}"
        )
        added.append(f"{TREE_STATE_WATERMARK_TABLE}.{name}")
    if added:
        logger.info(
            "schema upgrade — added the reflection follow-up columns %s "
            "(additive: no row moved)",
            " · ".join(added),
        )
    return bool(added)


def _upgrade_work_disposition_unique(connection: sqlite3.Connection) -> bool:
    """처분 표의 «node 하나에 처분 하나»(node_no UNIQUE)를 걷는다 — 다시 세웠으면 참.

    generation은 후계 여럿이 이어받을 수 있으므로 제약은 (node_no, successor_no)의 중복
    금지로 바뀐다. CHECK·UNIQUE는 ``ALTER`` 로 못 바꾸니 새 표를 세워 행을 그대로 옮긴다.
    표식은 «CREATE 문의 node_no 칸에 UNIQUE가 붙었는가»다. node_no 색인은 옛 표와 함께
    사라지므로 다시 세운다.
    """
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (WORK_DISPOSITION_EVENT_TABLE,),
    ).fetchone()
    if row is None or not re.search(
        r"node_no\s+INTEGER\s+NOT\s+NULL\s+UNIQUE", str(row[0])
    ):
        return False
    _rebuilt(
        connection,
        WORK_DISPOSITION_EVENT_TABLE,
        _work_disposition_table(f"{WORK_DISPOSITION_EVENT_TABLE}_upgraded"),
        _WORK_DISPOSITION_COLUMNS,
        _WORK_DISPOSITION_COLUMNS,
    )
    connection.execute(
        f"CREATE INDEX IF NOT EXISTS {_WORK_DISPOSITION_INDEX}"
        f" ON {WORK_DISPOSITION_EVENT_TABLE} (node_no)"
    )
    logger.info(
        "schema upgrade — rebuilt %s so a generation can be taken over by several "
        "successors (unique per node and successor; rows moved as they were)",
        WORK_DISPOSITION_EVENT_TABLE,
    )
    return True


def _upgrade_work_ledgers(connection: sqlite3.Connection) -> bool:
    """처분이 파생 상태 표에 닿는 자리 둘을 올린다 — 상태 표를 다시 세웠으면 참.

    원장 표 넷 자체는 DDL의 ``CREATE TABLE IF NOT EXISTS`` 가 이미 세웠다. 여기는 둘이다.
    워터마크에 처분 눈금 칸을 **덧붙인다**(행을 옮기지 않는다). 그리고 상태 표의 닫힘
    근거 CHECK가 처분의 낱말을 모르면 표를 새 CHECK로 다시 세운다 — CHECK는 ``ALTER``
    로 못 바꾼다. 상태 표는 파생물이라 행을 그대로 옮기고, 같은 설치 트랜잭션의
    :func:`_bootstrap_tree_state` 가 규칙 판의 차이를 보고 새 규칙으로 다시 세운다.
    표식은 «그 칸이 있는가»와 «CHECK 문에 처분 낱말이 있는가»다.
    """
    mark_columns = _columns_of(connection, TREE_STATE_WATERMARK_TABLE)
    for column in _WATERMARK_DISPOSITION_COLUMNS:
        name = column.split()[0]
        if name in mark_columns:
            continue
        connection.execute(
            f"ALTER TABLE {TREE_STATE_WATERMARK_TABLE} ADD COLUMN {column}"
        )
        logger.info(
            "schema upgrade — added %s.%s (additive: no row moved)",
            TREE_STATE_WATERMARK_TABLE,
            name,
        )
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (TREE_STATE_TABLE,),
    ).fetchone()
    if row is None or f"'{CLOSE_BASIS_LEGACY}'" in str(row[0]):
        return False
    columns = (*_TREE_STATE_COLUMNS, "close_basis")
    _rebuilt(
        connection,
        TREE_STATE_TABLE,
        _tree_state_table(
            f"{TREE_STATE_TABLE}_upgraded",
            _sql_vocabulary(STORED_TREE_STATES),
        ),
        columns,
        columns,
    )
    logger.info(
        "schema upgrade — rebuilt %s so its close_basis check takes the "
        "disposition words (derived rows moved as they were)",
        TREE_STATE_TABLE,
    )
    return True


def _upgrade_revision_caller_key(connection: sqlite3.Connection) -> bool:
    """판 열에 호출자 key 칸을 **덧붙인다** — 붙였으면 참.

    표식은 «그 칸이 있는가»다. 행을 옮기지 않는 ``ALTER TABLE ADD COLUMN`` 이고, 칸이
    생기기 전의 판은 호출자를 남기지 않았으므로 NULL(귀속 미상)로 남는다 — 지어낸 key로
    채우지 않는다. 칸을 더한 저장소를 옛 코드가 다시 설치하면 형태 대조가 모르는 칸을
    보고 loud로 멈춘다(:func:`_verify_shape`).
    """
    if "caller_key" in _columns_of(connection, "item_revision"):
        return False
    connection.execute("ALTER TABLE item_revision ADD COLUMN caller_key TEXT")
    logger.info(
        "schema upgrade — added item_revision.caller_key (additive: no row "
        "moved; earlier revisions keep no caller)"
    )
    return True


def _upgrade_request_first_sent(connection: sqlite3.Connection, opened_at: float) -> int:
    """요청 영수증에 최초 전송 시각 칸을 **덧붙이고** 빈 행을 여는 시각으로 채운다.

    표식은 «그 칸이 있는가»다. 행을 옮기지 않는 ``ALTER TABLE ADD COLUMN`` 이다. 칸이
    생기기 전의 영수증(그리고 그 칸이 없는 보관물에서 부은 영수증)은 최초 전송 시각을
    모르므로 여는 시각을 받아 재전송 시한 한 벌을 더 산다 — 지어낸 과거 시각으로 당장
    거두지 않는다. 채운 수를 돌려준다.
    """
    if REQUEST_FIRST_SENT_COLUMN not in _columns_of(connection, "request_outcome"):
        connection.execute(
            f"ALTER TABLE request_outcome ADD COLUMN {REQUEST_FIRST_SENT_COLUMN} REAL"
        )
        logger.info("schema upgrade — added request_outcome.%s (additive)",
                    REQUEST_FIRST_SENT_COLUMN)
    return fill_request_first_sent(connection, opened_at)


def fill_request_first_sent(connection: sqlite3.Connection, opened_at: float) -> int:
    """최초 전송 시각이 빈 영수증에 *opened_at* 을 채운다 — 채운 수(설치·되붓기가 함께 쓴다)."""
    cursor = connection.execute(
        f"UPDATE request_outcome SET {REQUEST_FIRST_SENT_COLUMN} = ?"
        f" WHERE {REQUEST_FIRST_SENT_COLUMN} IS NULL",
        (opened_at,),
    )
    filled = cursor.rowcount if cursor.rowcount is not None else 0
    if filled:
        logger.warning(
            "request receipts — %d receipt(s) had no first-send time; they take the "
            "open time %.3f and live one more retention window", filled, opened_at,
        )
    return filled


def _columns_of(connection: sqlite3.Connection, table: str) -> "set[str]":
    return {
        str(column[1])
        for column in connection.execute(f"PRAGMA table_info({table})")
    }


def _bootstrap_tree_state(
    connection: sqlite3.Connection, process_definition: ProcessDefinition
) -> None:
    """워터마크 행이 없거나 옛 규칙의 것이면 파생 상태 표를 전량 세운다.

    «행이 없다» = 이 형태를 처음 받는 저장소다(옛 저장소의 상향이거나 방금 만든
    빈 저장소). 정보 로그로 알리고 재구축을 돌린다 — 조용히 빈 표로 두면 첫
    읽기가 «열린 일이 하나도 없다»는 거짓말을 하게 된다.

    ★**import를 함수 안에서 한다**: 재구축은 접기 술어를 쓰고, 그 술어의 조회원
    (:class:`~lncontext.body.projection.Projection`)이 판 열·간선 창구를 무는데
    그 둘이 이 모듈의 어휘 상수를 읽는다 — 모듈 최상단에서 부르면 import가
    순환한다. 자리는 여기가 옳으므로(설치 트랜잭션 안) 순환을 import 지연으로
    끊는다.
    """
    from lncontext.body.citation_role_store import CitationRoleStore
    from lncontext.body.edge_store import EdgeStore
    from lncontext.body.item_store import ItemStore
    from lncontext.body.projection import Projection
    from lncontext.body.reflection_closure import ReflectionClosure
    from lncontext.body.reservation_ledger import ReservationLedger
    from lncontext.body.tree_fold import FOLD_RULE_VERSION
    from lncontext.body.tree_state_table import TreeStateTable
    from lncontext.body.work_ledger_store import WorkLedgerStore

    items = ItemStore(connection)
    edges = EdgeStore(connection)
    table = TreeStateTable(
        connection,
        Projection(
            items,
            edges,
            ReflectionClosure(
                items,
                edges,
                CitationRoleStore(connection),
                process_definition,
                WorkLedgerStore(connection),
                ReservationLedger(connection),
            ),
        ),
    )
    mark = table.watermark()
    if mark is not None and mark.fold_rule_version == FOLD_RULE_VERSION:
        logger.debug(
            "the derived state table already stands — skipping the "
            "rebuild (idempotent)"
        )
        return
    if mark is not None:
        # 옛 규칙의 표 — 방금 칸을 덧붙인 상향이거나, 옛 코드가 그 사이 워터마크를
        # 다시 찍은 저장소다. 사건은 그대로라 정보 로그로 충분하다.
        logger.info(
            "the derived state table was built by fold rule version %d, "
            "not %d — rebuilding it in full inside the install transaction",
            mark.fold_rule_version,
            FOLD_RULE_VERSION,
        )
        table.rebuild()
        return
    logger.info(
        "the derived state table has no watermark row — building it "
        "in full inside the install transaction"
    )
    table.rebuild()


def refuse_store_without_definition(connection: sqlite3.Connection) -> None:
    """판 없는 저장소(이행 앞)면 :class:`StageDefinitionAbsent` — 아무것도 세우기 전에 묻는다."""
    columns = _columns_of(connection, "item_revision")
    if not columns:
        return  # a blank store
    if "stage_id" in columns and _columns_of(connection, STAGE_DEFINITION_TABLE):
        if StageDefinitionStore(connection).latest_no() > 0:
            return
        if connection.execute("SELECT 1 FROM item_revision LIMIT 1").fetchone() is None:
            return  # the tables stand and nothing is written yet
    raise StageDefinitionAbsent(
        "this store has no stage definition: its stages are still written as names. Run the project installer "
        "(python3 -m lninstaller project, in the project directory) once — it keeps a copy of the store and "
        "migrates it. Nothing was changed."
    )


def _bootstrap_definition(
    connection: sqlite3.Connection, initial_definition: StageDefinition
) -> ProcessDefinition:
    """빈 저장소면 첫 판을 눕히고, 지금 판의 정의표를 답한다 — 같은 설치 트랜잭션 안이다."""
    store = StageDefinitionStore(connection)
    if store.latest_no() == 0:
        store.append(initial_definition, time.time(), INSTALLED_BY)
    upgrade_noun_chain(connection)  # a product store without the noun chain gets it (idempotent).
    latest = store.latest()
    assert latest is not None
    return latest.definition.process_definition()


def _bootstrap_root(
    connection: sqlite3.Connection, process_definition: ProcessDefinition
) -> None:
    """루트 노드의 add 판 1을 심는다 — 이미 있으면 태그만 대조."""
    root_tag = process_definition.root_tag()
    existing = connection.execute(
        "SELECT stage_id FROM item_revision WHERE item_no = ?",
        (ROOT_ITEM_NO,),
    ).fetchone()
    if existing is not None:
        if existing[0] != root_tag:
            raise ValueError(
                "the stage tag of the project root already in the "
                "store differs from this process definition: "
                f"stored {existing[0]!r} != defined {root_tag!r}. "
                "The store was opened with a different process "
                "definition, so every stage judgement is off."
            )
        logger.debug(
            "the project root already stands — skipping the "
            "bootstrap (idempotent)"
        )
        return
    connection.execute(
        "INSERT INTO item_revision ("
        " birth, item_no, ordinal, verb, stage_id, gist, body,"
        " body_digest, knot_ref, disposition, captured_at, actor, caller_key"
        ") VALUES (?, ?, ?, 'add', ?, ?, ?, ?, NULL, NULL, ?, NULL, NULL)",
        (
            ROOT_BIRTH,
            ROOT_ITEM_NO,
            ROOT_ORDINAL,
            root_tag,
            ROOT_GIST,
            ROOT_BODY,
            hashlib.sha256(ROOT_BODY.encode("utf-8")).digest(),
            ROOT_CAPTURED_AT,
        ),
    )
    logger.info(
        "planted the project root node — number %d · tag %r",
        ROOT_ITEM_NO,
        root_tag,
    )


def _sql_vocabulary(words: Sequence[str]) -> str:
    """닫힌 어휘를 CHECK 절의 문자열 목록으로 — 어휘의 사본을 DDL에 안 박는다."""
    for word in words:
        if "'" in word:
            raise ValueError(
                f"a vocabulary word cannot contain a single quote: "
                f"{word!r}"
            )
    return ", ".join(f"'{word}'" for word in words)
