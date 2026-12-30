"""space_policy — 운용 자료 공간의 **정책 표** 한 장.

공간마다 누가 쓰고(생산자) 누가 읽고(소비자) 누가 잠그며(잠금 소유자) 왜 남기는지
(보존 목적), 무엇이 입증되면 회수해도 되는지(회수 근거), 회수한 뒤 무엇으로 되살리는지
(회수 뒤 복구)를 여기 한 자리에 적는다. 표는 **데이터뿐**이다 — 작성자는 여기서 제
회전 상한을 읽고, 진단(:mod:`~lncontextservice.operational_space.space_diagnosis`)은 여기서
보류 사유를 읽는다. 그래서 이 모듈은 아무 생산자도 import 하지 않는다.

★**종류가 회수 규칙을 가른다**: 진단 로그만 회전한다. 정본 증거(재시도·중복 방지의
근거)는 회전 규칙이 닿지 않고, 보존 계약이 서기 전에는 지우지 않는다. 운용 기록과
재계산 가능한 파생물은 각자의 회수 근거가 입증된 뒤에만 회수한다 — 이 표는 그 근거를
선언할 뿐 입증하지 않는다.

★**진단 로그의 회전은 슬롯 블록 회전이다**: 로그 하나는
이름이 고정된 슬롯 ``<이름>.0`` … ``<이름>.{N-1}`` 이고, 날짜가 바뀌거나 블록이 크기
상한에 닿으면 다음 슬롯을 비워 새 블록을 연다
(:mod:`~lncontextservice.operational_space.slot_block_log`).

★**한도의 기본값은 잠정값이다**: :data:`HOOK_JOURNAL_ROTATION` 과 :data:`FAULT_LOG_ROTATION` 은 슬롯 수와
블록 크기 상한의 **기본값**이다 — 실제 값은 저장소 옆 ``log_retention.json`` 이 덮을 수 있다
(:mod:`~lncontextservice.operational_space.log_retention`). 슬롯 14개(하루 한 블록이면 두 주)에 블록당 4 MiB 다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Tuple

from lninstallbase.installer_log import INSTALLER_RUN_LOG_KEPT_COUNT

# 종류 — 회수 규칙이 여기서 갈린다.
KIND_DIAGNOSTIC_LOG = "diagnostic_log"                  # 회전으로 유계화한다
KIND_CANONICAL_EVIDENCE = "canonical_evidence"          # 회전하지 않는다 · 보존 계약 전 삭제 금지
KIND_OPERATIONAL_RECORD = "operational_record"          # 제 회수 근거(소비 완료·퇴역 경계)로만
KIND_RECOMPUTABLE_DERIVATIVE = "recomputable_derivative"  # 재계산 가능 ∧ 활성 참조 부재로만

KINDS: Tuple[str, ...] = (
    KIND_DIAGNOSTIC_LOG,
    KIND_CANONICAL_EVIDENCE,
    KIND_OPERATIONAL_RECORD,
    KIND_RECOMPUTABLE_DERIVATIVE,
)

MIB = 1024 * 1024


@dataclass(frozen=True)
class BlockLimits:
    """슬롯 블록 한 벌 — 슬롯 수와 블록 하나의 바이트 상한.

    최악 점유는 ``slot_count × block_byte_cap`` 에 동시 작성자마다 한 줄씩의 넘침을
    더한 값이다(상한 검사는 쓰기 **전**에 하므로 상한 바로 아래의 블록에 동시 작성자가
    한 줄씩 더 얹을 수 있다). 슬롯 하나(``slot_count=1``)도 받는다 — 그때 새 블록은
    같은 슬롯을 비우고 연다(«오늘만 남긴다»). 정수가 아니거나 양수가 아니면 올린다.
    """

    slot_count: int
    block_byte_cap: int

    def __post_init__(self) -> None:
        for name in ("slot_count", "block_byte_cap"):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(
                    f"a slot block log needs a positive integer {name}, not {value!r}"
                )

    def worst_case_bytes(self) -> int:
        return self.block_byte_cap * self.slot_count


# 기본값 — 잠정값이다(모듈 도크). log_retention.json 이 덮는다.

HOOK_JOURNAL_ROTATION = BlockLimits(slot_count=14, block_byte_cap=4 * MIB)
FAULT_LOG_ROTATION = BlockLimits(slot_count=14, block_byte_cap=4 * MIB)


@dataclass(frozen=True)
class OperationalSpacePolicy:
    """공간 하나의 정책 한 줄.

    코드 참조는 ``모듈:이름`` 꼴이다 — 줄 번호는 편집마다 낡는다. *rotation* 은 슬롯
    블록 회전이 선 진단 로그에만 있는 **기본** 한도이고(실제 값은 ``log_retention.json``
    이 덮을 수 있다), *hold_reason* 은 **지금 이 코드가 회수하지 않는 이유**다(회전이
    선 로그는 비어 있다 — 회전이 곧 회수다).
    """

    key: str
    kind: str
    location: str
    producer: str
    consumer: str
    lock_owner: str
    retention_purpose: str
    reclaim_condition: str
    recovery_after_reclaim: str
    rotation: Optional[BlockLimits] = None
    hold_reason: str = ""
    # 슬롯 블록이 아니라 «실행마다 파일 하나»인 진단 로그의 개수 상한 — 쓰는 쪽이 가장 오래된 것부터 지운다
    # (설치기 실행 로그). 이 상한도 회전이다.
    kept_file_count: Optional[int] = None

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown operational space kind {self.kind!r}")
        rotated = self.rotation is not None or self.kept_file_count is not None
        if rotated and self.kind != KIND_DIAGNOSTIC_LOG:
            raise ValueError(
                f"{self.key}: only a diagnostic log rotates — {self.kind} is not rotated"
            )
        if self.kept_file_count is not None and (type(self.kept_file_count) is not int or self.kept_file_count <= 0):
            raise ValueError(f"{self.key}: a kept file count is a positive integer, not {self.kept_file_count!r}")
        if not rotated and not self.hold_reason:
            raise ValueError(
                f"{self.key}: a space that is not rotated says why it is not reclaimed"
            )


HOOK_JOURNAL = "hook_journal"
FAULT_LOG = "fault_log"
MANAGED_EMBEDDING_SERVER_LOG = "managed_embedding_server_log"
INSTALLER_RUN_LOGS = "installer_run_logs"
OBSERVED_PATHS = "observed_paths"
MAP_DEMAND = "map_demand"
RETIRED_INDEX_PAIRS = "retired_index_pairs"
EMBEDDING_CACHE = "embedding_cache"

_CHILD_OUTPUT_HOLD = (
    "the writer is a child process that holds this file as its inherited "
    "stdout/stderr for its whole life — a rename from outside does not bound "
    "what it keeps writing, and removing a file a live or orphaned child still "
    "holds would contend with its active descriptor. How the child's output "
    "reaches a bounded writer is not decided yet"
)

POLICIES: Tuple[OperationalSpacePolicy, ...] = (
    OperationalSpacePolicy(
        key=HOOK_JOURNAL,
        kind=KIND_DIAGNOSTIC_LOG,
        location="<store directory>/hooks.log.<slot>",
        producer="lncontextservice.hooks.hook_journal:HookJournal (every short hook "
        "process appends JSON lines)",
        consumer="people reading failures; no program reads it back",
        lock_owner="lncontextservice.operational_space.slot_block_log:SlotBlockLog "
        "(sidecar hooks.log.lock, taken only to open a new block)",
        retention_purpose="the full traceback of what a hook swallowed (rule 13)",
        reclaim_condition="the oldest block is reused when the date changes or "
        "the current block reached its byte cap",
        recovery_after_reclaim="none needed — diagnostic lines older than the "
        "kept blocks are dropped by design; the canonical record is unaffected",
        rotation=HOOK_JOURNAL_ROTATION,
    ),
    OperationalSpacePolicy(
        key=FAULT_LOG,
        kind=KIND_DIAGNOSTIC_LOG,
        location="<store directory>/fault.log.<slot>",
        producer="lncontextservice.surface.fault_log:FaultLog.record (the stdio MCP "
        "server and owner processes — several processes per store)",
        consumer="people, following traceback_file of a NOT_RECOVERABLE refusal",
        lock_owner="lncontextservice.operational_space.slot_block_log:SlotBlockLog "
        "(sidecar fault.log.lock, taken only to open a new block)",
        retention_purpose="faults that outlive the session, including faults "
        "whose cause is the store itself",
        reclaim_condition="the oldest block is reused when the date changes or "
        "the current block reached its byte cap",
        recovery_after_reclaim="none needed — the fault also stood in its "
        "response and in stderr when it happened",
        rotation=FAULT_LOG_ROTATION,
    ),
    OperationalSpacePolicy(
        key=MANAGED_EMBEDDING_SERVER_LOG,
        kind=KIND_DIAGNOSTIC_LOG,
        location="<managed ollama directory>/server.log",
        producer="lncontext.search.managed_embedding_runtime (the detached "
        "ollama child appends as its stdout/stderr)",
        consumer="people, pointed there by EmbeddingRuntimeError",
        lock_owner="server.lock of the managed runtime serialises launches; "
        "nothing locks the file",
        retention_purpose="why the optional managed embedding runtime failed to start",
        reclaim_condition="a slot count and block byte cap once the writer can be bounded",
        recovery_after_reclaim="none needed — diagnostic only",
        hold_reason=_CHILD_OUTPUT_HOLD,
    ),
    OperationalSpacePolicy(
        key=INSTALLER_RUN_LOGS,
        kind=KIND_DIAGNOSTIC_LOG,
        location="<runtime area>/logs/installer/<UTC time>-<layer>.log (one file per installer run)",
        producer="lninstallbase.installer_log:open_run_log (both installer layers write their whole output "
        "into one file per run)",
        consumer="the agent that ran the installer, and the agent asked about a run a person made; people",
        lock_owner="nobody — each run creates its own file with an exclusive create",
        retention_purpose="what an installer run printed, after the terminal that showed it is closed",
        reclaim_condition="the writer removes the oldest files beyond the kept count right after it creates "
        "its own",
        recovery_after_reclaim="none needed — run the installer again to see what it says now",
        kept_file_count=INSTALLER_RUN_LOG_KEPT_COUNT,
    ),
    OperationalSpacePolicy(
        key=OBSERVED_PATHS,
        kind=KIND_OPERATIONAL_RECORD,
        location="<store directory>/observed_paths.jsonl (+ .fold checkpoint)",
        producer="lncontextservice.hooks.observed_paths_file:ObservedPathsFile.append "
        "(PostToolUse hooks)",
        consumer="lncontextservice.hooks.warm_supply / recent_selection (recent "
        "accesses per session)",
        lock_owner="ObservedPathsFile (sidecar observed_paths.lock)",
        retention_purpose="which files each session touched, for the next supply",
        reclaim_condition="the existing per-scope fold (compact_if_large) stays; "
        "whole-session removal only after a proven session retirement boundary",
        recovery_after_reclaim="none — a removed session's accesses are gone; "
        "that is why it waits for a proven retirement",
        hold_reason="the per-scope fold already bounds it; no proven session "
        "retirement boundary exists yet",
    ),
    OperationalSpacePolicy(
        key=MAP_DEMAND,
        kind=KIND_OPERATIONAL_RECORD,
        location="<store directory>/map_demand.jsonl",
        producer="lncontext.body.map_prose_layer (MapDemandFile.append on a "
        "read that found no prose)",
        consumer="a producer of map prose (MapDemandFile.load then consume)",
        lock_owner="MapDemandFile (sidecar map_demand.lock for append and consume)",
        retention_purpose="what map prose still has to be produced",
        reclaim_condition="the entry was consumed (its prose was produced)",
        recovery_after_reclaim="the next read that finds no prose asks again",
        hold_reason="consumption already rewrites the file; whether an entry is "
        "consumed can only be told from its content, which the diagnosis does not read",
    ),
    OperationalSpacePolicy(
        key=RETIRED_INDEX_PAIRS,
        kind=KIND_RECOMPUTABLE_DERIVATIVE,
        location="<store directory>/index/<generation>-<format>/{matrix,ledger}-<pair>.*",
        producer="lnsealedrecord.index_compaction / disk_region_index "
        "(a rebuild or a recovery writes a fresh pair and moves the pointer)",
        consumer="lnsealedrecord.disk_region_index readers of the current pair",
        lock_owner="lnsealedrecord.index_access:IndexAccess (access.lock)",
        retention_purpose="old pairs are kept as recovery material (node 724) "
        "and because a live reader may still map them",
        reclaim_condition="every reader released the pair and the current "
        "pointer does not name it (and does not change during the reclaim)",
        recovery_after_reclaim="replay from the canonical store rebuilds a pair",
        hold_reason="no reader-release proof exists yet; old pairs are recovery material",
    ),
    OperationalSpacePolicy(
        key=EMBEDDING_CACHE,
        kind=KIND_RECOMPUTABLE_DERIVATIVE,
        location="<store directory>/embed_cache.sqlite3",
        producer="lncontext.search.embedding_memo:EmbeddingMemo.learn",
        consumer="EmbeddingMemo.known (every embedding request)",
        lock_owner="SQLite of the owning process (EmbeddingMemo)",
        retention_purpose="avoid recomputing embeddings of unchanged text",
        reclaim_condition="the vectors are recomputable and no active reference "
        "(a process with the cache open) remains",
        recovery_after_reclaim="recompute the embeddings from the canonical bodies",
        hold_reason="an active-reference check does not exist yet",
    ),
)

POLICY_BY_KEY: Mapping[str, OperationalSpacePolicy] = {
    policy.key: policy for policy in POLICIES
}


def policy_of(key: str) -> OperationalSpacePolicy:
    """이름 하나의 정책 — 모르는 이름은 올린다(조용히 기본값으로 접지 않는다)."""
    try:
        return POLICY_BY_KEY[key]
    except KeyError:
        raise KeyError(f"no operational space policy is named {key!r}") from None


__all__ = [
    "BlockLimits",
    "EMBEDDING_CACHE",
    "FAULT_LOG",
    "FAULT_LOG_ROTATION",
    "HOOK_JOURNAL",
    "HOOK_JOURNAL_ROTATION",
    "KINDS",
    "KIND_CANONICAL_EVIDENCE",
    "KIND_DIAGNOSTIC_LOG",
    "KIND_OPERATIONAL_RECORD",
    "KIND_RECOMPUTABLE_DERIVATIVE",
    "MANAGED_EMBEDDING_SERVER_LOG",
    "MAP_DEMAND",
    "OBSERVED_PATHS",
    "OperationalSpacePolicy",
    "POLICIES",
    "POLICY_BY_KEY",
    "RETIRED_INDEX_PAIRS",
    "policy_of",
]
