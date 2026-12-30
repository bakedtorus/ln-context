"""The token constants of the interface vocabulary (re-exported by :mod:`lncontext.interface_text`).

They are tokens, not prose: the states, bases, relations, kinds and counts the doors answer with and the stores keep.
The catalog of interface text was the one place that held them; they stand here so that the generated catalog keeps
within its size, and :mod:`lncontext.interface_text` re-exports every one of them, so every import of a
token from the catalog still works and still names one definition.
"""

from __future__ import annotations

from typing import Mapping, Tuple

# ============================================================ (a) 토큰 상수

# ---------------------------------------------------------------- 트리 상태
# 열림 ⊥ 닫힘 ⊥ 물러남 ⊥ 미상 — «상태는 사건이 아니라 계산»이라 사건 열 어디에도
# 안 적히고, 파생 상태 표에만 앉는다(미상은 그 표에 앉을 수 없다).
STATE_OPEN = "open"
STATE_RESOLVED = "resolved"
STATE_SUPERSEDED = "superseded"
STATE_UNKNOWN = "unknown"
STATE_TOKENS: Tuple[str, ...] = (
    STATE_OPEN,
    STATE_RESOLVED,
    STATE_SUPERSEDED,
    STATE_UNKNOWN,
)
# 계산에 잘림이 없는 자리(파생 상태 표)에는 미상이 설 길이 구조로 없다.
STORED_STATE_TOKENS: Tuple[str, ...] = (
    STATE_OPEN,
    STATE_RESOLVED,
    STATE_SUPERSEDED,
)

# ------------------------------------------------------------- 닫힘의 근거
# 닫힌 노드가 **무엇으로** 닫혔나 — 자기 verdict ⊥ 결론을
# 이어받은 후속(verdict 없는 reflection만) ⊥ 자식들의 집계. 파생 상태 표의
# ``close_basis`` 칸과 읽기 응답의 같은 이름 칸이 이 어휘를 읽는다. 열림·물러남에는
# 근거가 없다(칸이 빈다).
CLOSE_BASIS_VERDICT = "verdict"
CLOSE_BASIS_FOLLOWUP = "followup"
CLOSE_BASIS_CHILDREN = "children"
# 처분 — legacy 세대의 작업 축 node가 사유와 함께 닫혔다 ⊥ 새
# node가 그 일을 이어받았다. 둘 다 자기 번호로 닫힌다.
CLOSE_BASIS_LEGACY = "legacy"
CLOSE_BASIS_TAKEOVER = "takeover"
CLOSE_BASIS_TOKENS: Tuple[str, ...] = (
    CLOSE_BASIS_VERDICT,
    CLOSE_BASIS_FOLLOWUP,
    CLOSE_BASIS_CHILDREN,
    CLOSE_BASIS_LEGACY,
    CLOSE_BASIS_TAKEOVER,
)

# ------------------------------------------------------------- 일의 판단 원장
# 판단 원장 넷의 닫힌 어휘. 사건 열의 CHECK와 응답 칸이 같은
# 낱말을 읽는다.
# 덮임 신고의 범위 — 다 덮었다 ⊥ 덮었고 남은 것은 형제들이 진다.
COVERAGE_SCOPE_FULL = "full"
COVERAGE_SCOPE_PARTIAL = "partial"
COVERAGE_SCOPE_TOKENS: Tuple[str, ...] = (
    COVERAGE_SCOPE_FULL,
    COVERAGE_SCOPE_PARTIAL,
)
# 처분 — 닫힘 근거와 같은 낱말이다(처분이 곧 그 닫힘의 근거다).
WORK_DISPOSITION_LEGACY = CLOSE_BASIS_LEGACY
WORK_DISPOSITION_TAKEOVER = CLOSE_BASIS_TAKEOVER
WORK_DISPOSITION_TOKENS: Tuple[str, ...] = (
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
)
# 우선순위 — 차례의 첫 열쇠이고 이 순서가 곧 정렬 순서다.
PRIORITY_NOW = "now"
PRIORITY_NORMAL = "normal"
PRIORITY_LATER = "later"
PRIORITY_TOKENS: Tuple[str, ...] = (PRIORITY_NOW, PRIORITY_NORMAL, PRIORITY_LATER)
# 먼저 할 것 — 간선을 건다 ⊥ 푼다.
DEFERRAL_ADD = "add"
DEFERRAL_REMOVE = "remove"
DEFERRAL_ACTION_TOKENS: Tuple[str, ...] = (DEFERRAL_ADD, DEFERRAL_REMOVE)
# node 하나의 일 상태 — get_nodes·get_subtree 의 ``work_state_tag`` 칸.
# 대기 ⊥ 막힘(대기이되 먼저 할 것이 안 끝남) ⊥ 덮임 ⊥ 부분 덮임 ⊥ 처분됨 ⊥ 일 아님.
WORK_STATE_WAITING = "waiting"
WORK_STATE_BLOCKED = "blocked"
WORK_STATE_COVERED = "covered"
WORK_STATE_PARTIALLY_COVERED = "partially_covered"
WORK_STATE_DISPOSED = "disposed"
WORK_STATE_NOT_WORK = "not_work"
WORK_STATE_TOKENS: Tuple[str, ...] = (
    WORK_STATE_WAITING,
    WORK_STATE_BLOCKED,
    WORK_STATE_COVERED,
    WORK_STATE_PARTIALLY_COVERED,
    WORK_STATE_DISPOSED,
    WORK_STATE_NOT_WORK,
)

# ------------------------------------------------------------- TODO 지도의 재료
# 기점 인자가 있으면 그 아래(given_origin), 없으면 최근 쓰기에서 선다 — 세션의
# ``written_nos`` 가 비어 있지 않으면 session_writes, 비었으면 판 기록의 store_writes.
# 경계의 ``map_basis`` 칸이 이 어휘를 읽는다.
MAP_BASIS_GIVEN_ORIGIN = "given_origin"
MAP_BASIS_SESSION_WRITES = "session_writes"
MAP_BASIS_STORE_WRITES = "store_writes"
MAP_BASIS_TOKENS: Tuple[str, ...] = (
    MAP_BASIS_GIVEN_ORIGIN,
    MAP_BASIS_SESSION_WRITES,
    MAP_BASIS_STORE_WRITES,
)

# ------------------------------------------------------------- 인용의 역할
# 이미 누운 인용에 나중에 더할 수 있는 유일한 사건의 역할 값
# 그 인용이 대상 reflection의 결론을 전량 이어받는다는 표시. 새 간선이 아니다.
CITATION_ROLE_REFLECTION_FOLLOWUP = "reflection_followup"
# 대면의 probe·reason 답이 그 인용에 다는 역할 — 같은 근거 인용 행이 어느 답으로 누웠는지를 남긴다.
# probe는 이 node가 기대는 probe 결과(측정하거나 실험한 결과), reason은 이 node를 쓰게 한 이유나 원인이다.
CITATION_ROLE_PROBE = "probe"
CITATION_ROLE_REASON = "reason"
# what a structured concept's or noun's citation is — the concept's subject and object nouns, a plural
# noun's singular, and a premise the concept rests on.
CITATION_ROLE_SUBJECT_NOUN = "subject_noun"
CITATION_ROLE_OBJECT_NOUN = "object_noun"
CITATION_ROLE_SINGULAR_NOUN = "singular_noun"
CITATION_ROLE_ASSUMPTION = "assumption"
CITATION_ROLE_TOKENS: Tuple[str, ...] = (
    CITATION_ROLE_REFLECTION_FOLLOWUP, CITATION_ROLE_PROBE, CITATION_ROLE_REASON, CITATION_ROLE_SUBJECT_NOUN,
    CITATION_ROLE_OBJECT_NOUN, CITATION_ROLE_SINGULAR_NOUN, CITATION_ROLE_ASSUMPTION,
)
# 옛 역할 이름 → 지금 이름 — 역할 표를 다시 세울 때와 보관물을 부을 때 옛 행을 옮긴다.
CITATION_ROLE_RENAMED_FROM: Mapping[str, str] = {"premise": CITATION_ROLE_PROBE}

# ------------------------------------------------------------- 번호 조회 삼분
# 번호 하나의 답은 셋 중 하나다 — 현행 ⊥ 삭제됨 ⊥ 존재하지 않음.
LOOKUP_CURRENT = "current"
LOOKUP_DELETED = "deleted"
LOOKUP_ABSENT = "absent"
LOOKUP_TOKENS: Tuple[str, ...] = (
    LOOKUP_CURRENT,
    LOOKUP_DELETED,
    LOOKUP_ABSENT,
)

# ---------------------------------------------------------------- 히트 출처
# 한 히트가 «어디서 왔는가» — 문턱 위 벡터 ⊥ 문턱 아래 벡터(최소 보증이 데려온
# 약한 것) ⊥ 낱말(BM25 — 낱말 후보에서만 왔거나 임베더 없이 답한 것) ⊥ 형제(결론 stage의 트리 대면) ⊥
# 조상(계층 대면의 위 칸).
ORIGIN_VECTOR = "vector"
ORIGIN_VECTOR_BELOW_THRESHOLD = "vector_below_threshold"
ORIGIN_LEXICAL = "lexical"
ORIGIN_SIBLING = "sibling"
ORIGIN_ANCESTOR = "ancestor"
# 리뷰어 초안의 상류 칸에서 축이 근거로 직접 인용한 설계.
ORIGIN_CITED = "cited"
ORIGIN_TOKENS: Tuple[str, ...] = (
    ORIGIN_VECTOR,
    ORIGIN_VECTOR_BELOW_THRESHOLD,
    ORIGIN_LEXICAL,
    ORIGIN_SIBLING,
    ORIGIN_ANCESTOR,
    ORIGIN_CITED,
)

# --------------------------------------------------------- 리뷰의 concept 적합 답
# 리뷰어 초안이 확정 때 상류 concept마다 하는 답 — 이 리뷰가 그 concept에 맞는다 ⊥ 벗어난다.
DECISION_FIT_FITS = "fits"
DECISION_FIT_DEPARTS = "departs"
DECISION_FIT_TOKENS: Tuple[str, ...] = (DECISION_FIT_FITS, DECISION_FIT_DEPARTS)
# 리뷰어가 열린 reflection 마다 답하는 결정 관련도 — 차례에만 들고 닫힘에는 들지 않는다.
DECISION_RELEVANCE_UNMET = "decision_unmet"
DECISION_RELEVANCE_WITHIN = "within_decision"
DECISION_RELEVANCE_OUTSIDE = "outside_decision"
DECISION_RELEVANCE_TOKENS: Tuple[str, ...] = (
    DECISION_RELEVANCE_UNMET, DECISION_RELEVANCE_WITHIN, DECISION_RELEVANCE_OUTSIDE,
)
# 결정 관련도마다의 뜻 — 확정 문의 인자 설명이 이 한 자리를 읽는다.
DECISION_RELEVANCE_MEANINGS: Mapping[str, str] = {
    DECISION_RELEVANCE_UNMET: "a decision shown upstream is missing or departed from",
    DECISION_RELEVANCE_WITHIN: "a fault or risk within a decision's scope",
    DECISION_RELEVANCE_OUTSIDE: "beyond the decisions",
}
# verdict 하나가 말하는 것 — 역할 안내(roles.md)의 리뷰어 조항이 같은 문장을 싣고, 기본 그래프의 기준이 이것을 읽는다.
VERDICT_MEANING = "a decision carried out within the concept"


def decision_relevance_meanings_line() -> str:
    """The three relevance tags with their meanings, as the commit tools' argument line says them."""
    tags = [f"{tag} ({DECISION_RELEVANCE_MEANINGS[tag]})" for tag in DECISION_RELEVANCE_TOKENS]
    return ", ".join(tags[:-1]) + " or " + tags[-1]

# ---------------------------------------------------------------- 히트 관계
# 대면 히트에 대한 답 — 답 하나에 결과 하나: 관련(related 연결) ⊥ 보완(병립 간선) ⊥
# 무관(간선 0) ⊥ probe 결과(역할 probe를 단 인용) ⊥ 이유(역할 reason을 단 인용) ⊥ 갈음(같은 확정의 supersede).
RELATION_RELATED = "related"
RELATION_COMPLEMENTS = "complements"
RELATION_UNRELATED = "unrelated"
RELATION_PROBE = "probe"
RELATION_REASON = "reason"
RELATION_REPLACES = "replaces"
RELATION_TOKENS: Tuple[str, ...] = (
    RELATION_RELATED,
    RELATION_UNRELATED,
    RELATION_COMPLEMENTS,
    RELATION_PROBE,
    RELATION_REASON,
    RELATION_REPLACES,
)
# The relations a function's run answers every shown node with when it writes under its input; a
# duplicate writes nothing and answers that node.
RELATION_DUPLICATE = "duplicate"
UNDER_INPUT_RELATION_TOKENS: Tuple[str, ...] = (
    RELATION_RELATED,
    RELATION_COMPLEMENTS,
    RELATION_UNRELATED,
    RELATION_DUPLICATE,
)

# ------------------------------------------------------------------ verdict
# 처분 토큰 — 새 판이 받는 값은 done 하나다. changed 는 옛 저장의 판이
# 싣고 있는 값이라 저장 어휘에만 남는다(읽기·복원·병합이 받는다).
VERDICT_DONE = "done"
VERDICT_CHANGED = "changed"
VERDICT_TOKENS: Tuple[str, ...] = (VERDICT_DONE, VERDICT_CHANGED)

# --------------------------------------------------------------- edge 종류
EDGE_DERIVATION = "derivation"
EDGE_CITATION = "citation"
EDGE_PARALLEL = "parallel"
# 대면의 related 답으로 누운 연결 — 근거 인용과 갈린 제 표의 간선이고 방향이 없다.
EDGE_RELATED = "related"
EDGE_TOKENS: Tuple[str, ...] = (
    EDGE_DERIVATION,
    EDGE_CITATION,
    EDGE_PARALLEL,
    EDGE_RELATED,
)

# -------------------------------------------------------------- 병립의 속성
# 대체(근거 매듭 필수) ⊥ 보완(같은 층·같은 현재 부모).
PARALLEL_SUPERSEDES = "supersedes"
PARALLEL_COMPLEMENTS = "complements"
PARALLEL_ATTR_TOKENS: Tuple[str, ...] = (
    PARALLEL_SUPERSEDES,
    PARALLEL_COMPLEMENTS,
)

# ------------------------------------------------------------ 이행 사건 사유
# 대체이행(시스템이 말없이 데려감) ⊥ 재배치(행위자가 명시로 옮김).
MIGRATION_SUPERSESSION = "supersession"
MIGRATION_RELOCATION = "relocation"
MIGRATION_CAUSE_TOKENS: Tuple[str, ...] = (
    MIGRATION_SUPERSESSION,
    MIGRATION_RELOCATION,
)

# ---------------------------------------------------------------- 인용 상태
# «이 자리에 글이 왜 없는가»의 답 여섯. 앞 다섯은 실을 수 «없었던» 사유이고
# ``already_shown`` 만 실을 «필요가 없었던» 사유다.
CITATION_CITED = "cited"
CITATION_ALREADY_SHOWN = "already_shown"
CITATION_BEYOND_BUDGET = "beyond_budget"
CITATION_PLACELESS = "placeless"
CITATION_NOT_FOUND = "not_found"
CITATION_DELETED = "deleted"
CITATION_REVISION_MISSING = "revision_missing"
CITATION_TOKENS: Tuple[str, ...] = (
    CITATION_CITED,
    CITATION_PLACELESS,
    CITATION_DELETED,
    CITATION_NOT_FOUND,
    CITATION_REVISION_MISSING,
    CITATION_BEYOND_BUDGET,
    CITATION_ALREADY_SHOWN,
)

# ---------------------------------------------------------------- 신뢰 수준
# 도메인이 stage마다 선언하는 내용의 신뢰 수준 — 순서가 있다
# (unconfirmed < observed). 칸이 없으면 수준이 정해지지 않은 것이지 가장 낮은
# 것이 아니다. 차례가 곧 순서라 튜플의 자리가 그 순서를 나른다.
RELIABILITY_UNCONFIRMED = "unconfirmed"
RELIABILITY_OBSERVED = "observed"
RELIABILITY_LEVEL_TOKENS: Tuple[str, ...] = (
    RELIABILITY_UNCONFIRMED,
    RELIABILITY_OBSERVED,
)

# ---------------------------------------------------------------- 부모 상태
# 부모 한 줄이 요지 대신 값으로 말하는 둘 — 최상위이거나, 삭제된 부모이거나.
# 나머지 경우엔 부모의 요지가 실리므로 이 칸이 서지 않는다.
PARENT_ROOT = "root"

# ------------------------------------------------------------ 본문 탑재 상태
# «이 자리의 본문은 어떤 꼴로 실렸나» — 실린 둘(전문 ⊥ 앞부분)과 안 실린 넷(이번
# 수명에 이미 건넨 것 · 이 응답의 다른 자리에 이미 있는 것 · 예산 밖)의 어휘.
# 계수(``body_chars_shown``·``body_chars_total``)와 좌표(``revision_ordinal``·
# ``body_carrier_no``)가 같은 자리에 함께 실리므로 상태는 낱말 하나로 족하다.
BODY_WHOLE = "whole"
BODY_PREFIX = "prefix"
BODY_SHOWN_THIS_LIFETIME = "shown_this_lifetime"
BODY_SHOWN_IN_THIS_RESPONSE = "shown_in_this_response"
BODY_BEYOND_BUDGET = "beyond_budget"
# 봉인된 저장소에서 문맥의 principal이 그 판의 등급을 읽을 수 없어 요지와 본문 없이 온 판.
# 결정이 있는 chain 의 닫음 node 인데 그 축(선 결정과 설계)이 아직 안 나가 본문을 미룬 자리.
BODY_AXIS_FIRST = "axis_first"
BODY_STATE_TOKENS: Tuple[str, ...] = (
    BODY_WHOLE,
    BODY_PREFIX,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_SHOWN_IN_THIS_RESPONSE,
    BODY_BEYOND_BUDGET,
    BODY_AXIS_FIRST,
)

# ------------------------------------------------------- 번호 조회 부재 사유
# 번호를 물었는데 노드가 없을 때 그 번호가 실제로 놓인 자리 — 예약 원장이 답한다.
# ``committed_without_revisions`` 는 구조 위배의 관측이라 어휘에 남는다(감추면
# 그 저장소의 병이 «그냥 없음»으로 읽힌다).
ABSENCE_NEVER_ISSUED = "never_issued"
ABSENCE_DRAFTED = "drafted"
ABSENCE_DRAFT_CANCELLED = "draft_cancelled"
ABSENCE_DRAFT_EXPIRED = "draft_expired"
ABSENCE_COMMITTED_WITHOUT_REVISIONS = "committed_without_revisions"
ABSENCE_STATE_TOKENS: Tuple[str, ...] = (
    ABSENCE_NEVER_ISSUED,
    ABSENCE_DRAFTED,
    ABSENCE_DRAFT_CANCELLED,
    ABSENCE_DRAFT_EXPIRED,
    ABSENCE_COMMITTED_WITHOUT_REVISIONS,
)

# --------------------------------------------------------------- 만료 검사
# 표면 진입마다 도는 만료 판정이 «이번엔 못 돌았다»를 말하는 두 사유.
EXPIRY_SWEEP_OUT_OF_SERVICE = "storage_out_of_service"
EXPIRY_SWEEP_DROPPED = "dropped"
EXPIRY_SWEEP_TOKENS: Tuple[str, ...] = (
    EXPIRY_SWEEP_OUT_OF_SERVICE,
    EXPIRY_SWEEP_DROPPED,
)

# -------------------------------------------------------- 색인 보강 정지 사유
FILL_STOP_REQUESTED = "stop_requested"
FILL_STOP_ERROR = "error"
FILL_STOP_REASON_TOKENS: Tuple[str, ...] = (
    FILL_STOP_REQUESTED,
    FILL_STOP_ERROR,
)

# ----------------------------------------------- 색인 따라잡기의 실패 단계
CATCHUP_STAGE_READ = "read"
CATCHUP_STAGE_ABSORB = "absorb"
CATCHUP_STAGE_TOKENS: Tuple[str, ...] = (
    CATCHUP_STAGE_READ,
    CATCHUP_STAGE_ABSORB,
)

# ------------------------------------------------------- 구조 위배의 관측
# 읽기가 만난 저장 형태의 병 — 조용히 덮지 않고 값으로 싣는다.
FLAW_NO_REVISION_COLUMN = "no_revision_column"

# ------------------------------------------- «전부가 아니다»의 사유(이번에만 참)
INCOMPLETE_SCOPE = "scope"
INCOMPLETE_INDEX_BEHIND_NEWEST = "index_behind_newest"
INCOMPLETE_PART_TOKENS: Tuple[str, ...] = (
    INCOMPLETE_SCOPE,
    INCOMPLETE_INDEX_BEHIND_NEWEST,
)

# ---------------------------------------------------------------- 취소 사유
# 정본이 못박은 유일한 사유 코드 — 대상 번호를 반드시 동반한다.
CANCEL_ALREADY_COVERED = "already_covered"

# ------------------------------------------------------------------ 뿌리
# 프로젝트 루트 노드의 번호. 표면에 «뿌리 선언»이 없으므로 부르는
# 쪽이 최상위에 세울 때 그대로 적는 값이고, 저장 형태의 상수가 이것을 읽는다.
ROOT_NODE_NO = 0


__all__ = [
    "ABSENCE_COMMITTED_WITHOUT_REVISIONS",
    "ABSENCE_DRAFTED",
    "ABSENCE_DRAFT_CANCELLED",
    "ABSENCE_DRAFT_EXPIRED",
    "ABSENCE_NEVER_ISSUED",
    "ABSENCE_STATE_TOKENS",
    "BODY_AXIS_FIRST",
    "BODY_BEYOND_BUDGET",
    "BODY_PREFIX",
    "BODY_SHOWN_IN_THIS_RESPONSE",
    "BODY_SHOWN_THIS_LIFETIME",
    "BODY_STATE_TOKENS",
    "BODY_WHOLE",
    "CANCEL_ALREADY_COVERED",
    "CATCHUP_STAGE_ABSORB",
    "CATCHUP_STAGE_READ",
    "CATCHUP_STAGE_TOKENS",
    "CITATION_ALREADY_SHOWN",
    "CITATION_BEYOND_BUDGET",
    "CITATION_CITED",
    "CITATION_DELETED",
    "CITATION_NOT_FOUND",
    "CITATION_PLACELESS",
    "CITATION_REVISION_MISSING",
    "CITATION_ROLE_ASSUMPTION",
    "CITATION_ROLE_OBJECT_NOUN",
    "CITATION_ROLE_PROBE",
    "CITATION_ROLE_REASON",
    "CITATION_ROLE_REFLECTION_FOLLOWUP",
    "CITATION_ROLE_RENAMED_FROM",
    "CITATION_ROLE_SINGULAR_NOUN",
    "CITATION_ROLE_SUBJECT_NOUN",
    "CITATION_ROLE_TOKENS",
    "CITATION_TOKENS",
    "CLOSE_BASIS_CHILDREN",
    "CLOSE_BASIS_FOLLOWUP",
    "CLOSE_BASIS_LEGACY",
    "CLOSE_BASIS_TAKEOVER",
    "CLOSE_BASIS_TOKENS",
    "CLOSE_BASIS_VERDICT",
    "COVERAGE_SCOPE_FULL",
    "COVERAGE_SCOPE_PARTIAL",
    "COVERAGE_SCOPE_TOKENS",
    "DECISION_FIT_DEPARTS",
    "DECISION_FIT_FITS",
    "DECISION_FIT_TOKENS",
    "DECISION_RELEVANCE_MEANINGS",
    "DECISION_RELEVANCE_OUTSIDE",
    "DECISION_RELEVANCE_TOKENS",
    "DECISION_RELEVANCE_UNMET",
    "DECISION_RELEVANCE_WITHIN",
    "DEFERRAL_ACTION_TOKENS",
    "DEFERRAL_ADD",
    "DEFERRAL_REMOVE",
    "EDGE_CITATION",
    "EDGE_DERIVATION",
    "EDGE_PARALLEL",
    "EDGE_RELATED",
    "EDGE_TOKENS",
    "EXPIRY_SWEEP_DROPPED",
    "EXPIRY_SWEEP_OUT_OF_SERVICE",
    "EXPIRY_SWEEP_TOKENS",
    "FILL_STOP_ERROR",
    "FILL_STOP_REASON_TOKENS",
    "FILL_STOP_REQUESTED",
    "FLAW_NO_REVISION_COLUMN",
    "INCOMPLETE_INDEX_BEHIND_NEWEST",
    "INCOMPLETE_PART_TOKENS",
    "INCOMPLETE_SCOPE",
    "LOOKUP_ABSENT",
    "LOOKUP_CURRENT",
    "LOOKUP_DELETED",
    "LOOKUP_TOKENS",
    "MAP_BASIS_GIVEN_ORIGIN",
    "MAP_BASIS_SESSION_WRITES",
    "MAP_BASIS_STORE_WRITES",
    "MAP_BASIS_TOKENS",
    "MIGRATION_CAUSE_TOKENS",
    "MIGRATION_RELOCATION",
    "MIGRATION_SUPERSESSION",
    "ORIGIN_ANCESTOR",
    "ORIGIN_CITED",
    "ORIGIN_LEXICAL",
    "ORIGIN_SIBLING",
    "ORIGIN_TOKENS",
    "ORIGIN_VECTOR",
    "ORIGIN_VECTOR_BELOW_THRESHOLD",
    "PARALLEL_ATTR_TOKENS",
    "PARALLEL_COMPLEMENTS",
    "PARALLEL_SUPERSEDES",
    "PARENT_ROOT",
    "PRIORITY_LATER",
    "PRIORITY_NORMAL",
    "PRIORITY_NOW",
    "PRIORITY_TOKENS",
    "RELATION_COMPLEMENTS",
    "RELATION_DUPLICATE",
    "RELATION_PROBE",
    "RELATION_REASON",
    "RELATION_RELATED",
    "RELATION_REPLACES",
    "RELATION_TOKENS",
    "RELATION_UNRELATED",
    "RELIABILITY_LEVEL_TOKENS",
    "RELIABILITY_OBSERVED",
    "RELIABILITY_UNCONFIRMED",
    "ROOT_NODE_NO",
    "STATE_OPEN",
    "STATE_RESOLVED",
    "STATE_SUPERSEDED",
    "STATE_TOKENS",
    "STATE_UNKNOWN",
    "STORED_STATE_TOKENS",
    "UNDER_INPUT_RELATION_TOKENS",
    "VERDICT_CHANGED",
    "VERDICT_DONE",
    "VERDICT_MEANING",
    "VERDICT_TOKENS",
    "WORK_DISPOSITION_LEGACY",
    "WORK_DISPOSITION_TAKEOVER",
    "WORK_DISPOSITION_TOKENS",
    "WORK_STATE_BLOCKED",
    "WORK_STATE_COVERED",
    "WORK_STATE_DISPOSED",
    "WORK_STATE_NOT_WORK",
    "WORK_STATE_PARTIALLY_COVERED",
    "WORK_STATE_TOKENS",
    "WORK_STATE_WAITING",
    "decision_relevance_meanings_line",
]
