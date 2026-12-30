"""observation_reads — 관찰 어댑터가 저장소에서 읽는 세 가지를 **한 자리**에서 답한다.

조회를 두 벌 두면 «같은 저장소에 두 답»이 생기므로 좌표 조회(:mod:`~lncontextservice.surface.item_coordinates`)와 같은 결로 여기 한 자리에 산다.

세 읽기는 모두 읽기 전용이다:

* 위치 읽기 — 저장소 정체성(store_id·incarnation)과 가장 큰 revision birth 를 한 읽기 트랜잭션에서 답한다.
* 조상 읽기 — (조상 후보, node)가 현재 부모 축으로 이어지는지. 같은 node 는 참이다. 둘 중 하나라도 판 열에
  없거나 마지막 판이 삭제면 거짓이 아니라 ``node_absent`` 로 따로 답한다.
* 변경 묶음 읽기 — 한 읽기 트랜잭션에서 셋을 싣는다. 판 커서(birth) 뒤의 add·retag 판 참조(판마다
  그 판의 ``caller_key``와 요지 한 줄, 본문은 없음), 이동 커서(``derivation_migration``
  seq) 뒤의 이동 사건(node·옛 부모·새 부모), 그리고 그 판과 이동에 나온 node 마다의 현재 부모 축 조상 사슬
  (node 자신에서 뿌리까지). 그 사슬이 묶음의 routing snapshot 이다 — 부르는 쪽은 한 묶음 안에서 그것만 쓴다.
  *overlap_ns* 를 주면 판 성분은 커서보다 그만큼 앞의 add·retag 판도 다시 싣는다(direct 의 birth 역전);
  다시 실린 판은 부르는 쪽이 걸러 낸다. 커서는 소비자가 든다 — 이 읽기는 상태를 갖지 않는다.

★**스키마 지원 계약**: 세 읽기는 먼저 필요한 표와 칸이 있는지 본다(:func:`require_supported_schema`). 판 열에
``caller_key`` 칸이 없는 판이나 정체성 표가 없는 저장소는 :class:`ObservationSchemaUnsupported`
로 올린다 — 부르는 쪽이 ``unsupported_schema`` 로 무변경 거절한다.

★**열기는 만들지 않는다**(:func:`read_store`): 없는 저장소는 없다고 답하고, 있는 저장소는
:func:`lnportableio.sqlite_read_only.read_read_only` 의 한 규칙으로 한 번 읽고 닫는다 — 소유자가 닫힌
저장소 옆에 -wal·-shm 을 만들지 않고, 읽는 사이 소유자가 쓰면 다시 읽는다. 열기 전에 중앙 개방 경계(:func:`~lncontext.
store.external_store_marker.refuse_external_store`)를 지난다 — 다른 서버가 소유한 저장소는 열지 않는다.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, TypeVar

from lncontext.body.schema import ROOT_ITEM_NO, VERB_ADD, VERB_DELETE, VERB_RETAG
from lncontext.body.store_label import StoreLabel, read_label
from lncontext.store.external_store_marker import refuse_external_store
from lnportableio.sqlite_read_only import read_read_only

logger = logging.getLogger(__name__)

# 조상 읽기의 세 답.
ANCESTRY_ANCESTOR = "ancestor"
ANCESTRY_NOT_ANCESTOR = "not_ancestor"
ANCESTRY_NODE_ABSENT = "node_absent"
ANCESTRY_ANSWERS: Tuple[str, ...] = (
    ANCESTRY_ANCESTOR, ANCESTRY_NOT_ANCESTOR, ANCESTRY_NODE_ABSENT,
)

# 판 묶음 하나의 상한 — 부르는 쪽이 더 작게 고를 수 있다.
MAX_BATCH_EVENTS = 1000

# 세 읽기가 기대는 표와 칸 — 이 밖의 칸은 읽지 않으므로 묻지 않는다.
_REQUIRED_COLUMNS: Mapping[str, Tuple[str, ...]] = {
    "item_revision": (
        "birth", "item_no", "ordinal", "verb", "stage_id", "gist", "caller_key",
    ),
    "derivation": ("item_no", "current_parent"),
    "derivation_migration": ("seq", "child_no", "old_parent", "new_parent"),
    "store_identity": ("store_id", "incarnation"),
}


class ObservationSchemaUnsupported(ValueError):
    """저장소 형식이 관찰 읽기의 지원 계약 밖이다 — 아무 커서도 진행하지 않는다."""


class ObservationStoreInconsistent(RuntimeError):
    """현재 부모 축이 뿌리에 닿지 않는다(고리·끊긴 사슬) — 범위를 추정하지 않고 올린다."""


@dataclass(frozen=True)
class StorePosition:
    """위치 읽기의 답 — 저장소 정체성과 가장 큰 revision birth."""

    store_id: str
    incarnation: str
    revision_birth: int


@dataclass(frozen=True)
class AncestryAnswer:
    """조상 읽기의 답 — *answer* 는 :data:`ANCESTRY_ANSWERS` 하나, *absent_nos* 는 없는 쪽 번호."""

    ancestor_no: int
    node_no: int
    answer: str
    absent_nos: Tuple[int, ...]
    store_id: str
    incarnation: str

    def __post_init__(self) -> None:
        if self.answer not in ANCESTRY_ANSWERS:
            raise ValueError(f"ancestry answer {self.answer!r} is not one of {ANCESTRY_ANSWERS}")
        if (self.answer == ANCESTRY_NODE_ABSENT) != bool(self.absent_nos):
            raise ValueError("node_absent and absent_nos go together")


@dataclass(frozen=True)
class RevisionRef:
    """판 참조 하나 — 본문 없이 정체와 호출자 key 만 싣는다."""

    birth: int
    node_no: int
    revision_ordinal: int
    verb: str
    stage_tag: Optional[str]
    gist: str
    caller_key: Optional[str]


@dataclass(frozen=True)
class MigrationRef:
    """이동 사건 하나 — ``derivation_migration`` 의 한 줄(seq·node·옛 부모·새 부모)."""

    seq: int
    node_no: int
    old_parent: int
    new_parent: int


@dataclass(frozen=True)
class ChangeBatch:
    """변경 묶음 하나 — 판 성분과 이동 성분, 그리고 그 node 들의 조상 사슬.

    *to_birth* 는 판 열에서 실제로 훑은 마지막 birth(add·retag 가 아닌 판도 커서를 지난다), *to_migration_seq* 는
    실제로 실은 마지막 이동 seq 다. *chains* 는 node 번호에서 그 node 를 첫째로 뿌리까지 오르는 현재 부모 축이다.
    """

    store_id: str
    incarnation: str
    after_birth: int
    to_birth: int
    after_migration_seq: int
    to_migration_seq: int
    refs: Tuple[RevisionRef, ...]
    migrations: Tuple[MigrationRef, ...]
    chains: Mapping[int, Tuple[int, ...]]


# ---------------------------------------------------------------- 열기


_T = TypeVar("_T")


def read_store(database_path: str, read: Callable[[sqlite3.Connection], _T]) -> _T:
    """*read* 를 저장소 파일의 읽기 전용 연결 위에서 한 번 — 없으면 만들지 않고 올린다(모듈 도크)."""
    refuse_external_store(database_path)
    path = Path(database_path).absolute()
    if not path.is_file():
        raise FileNotFoundError(f"the store file does not exist — {path}")
    return read_read_only(path, read)


def read_label_of(database: Path) -> Optional[StoreLabel]:
    """The name the store file *database* holds now, read as every reader of a store another process may hold reads it;
    ``None`` without one, and for a store from before the table."""
    def read(connection: sqlite3.Connection) -> Optional[StoreLabel]:
        has_label = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'store_label'").fetchone()
        return read_label(connection) if has_label else None

    return read_read_only(database, read)


# ---------------------------------------------------------------- 세 읽기


def require_supported_schema(connection: sqlite3.Connection) -> None:
    """필요한 표와 칸이 다 있는가 — 아니면 무엇이 없는지 싣고 올린다."""
    missing: List[str] = []
    for table, columns in _REQUIRED_COLUMNS.items():
        present = {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}
        if not present:
            missing.append(f"table {table}")
            continue
        missing.extend(f"{table}.{column}" for column in columns if column not in present)
    if missing:
        detail = "the store lacks " + ", ".join(missing)
        logger.error("observation read refused — unsupported schema: %s", detail)
        raise ObservationSchemaUnsupported(detail)


def read_store_position(connection: sqlite3.Connection) -> StorePosition:
    """정체성과 가장 큰 revision birth — 한 읽기 트랜잭션."""
    with read_transaction(connection):
        require_supported_schema(connection)
        store_id, incarnation = store_identity_of(connection)
        row = connection.execute("SELECT MAX(birth) FROM item_revision").fetchone()
        birth = 0 if row is None or row[0] is None else int(row[0])
    logger.debug("observation position read — store=%s birth=%s", store_id, birth)
    return StorePosition(store_id, incarnation, birth)


def read_ancestry(
    connection: sqlite3.Connection, ancestor_no: int, node_no: int
) -> AncestryAnswer:
    """*ancestor_no* 가 *node_no* 의 현재 부모 축 조상(또는 같은 node)인가 — 한 읽기 트랜잭션."""
    for name, value in (("ancestor_no", ancestor_no), ("node_no", node_no)):
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} has to be a non-negative integer, got {value!r}")
    with read_transaction(connection):
        require_supported_schema(connection)
        store_id, incarnation = store_identity_of(connection)
        absent = tuple(
            number for number in sorted({ancestor_no, node_no})
            if not _living(connection, number)
        )
        if absent:
            answer = AncestryAnswer(
                ancestor_no, node_no, ANCESTRY_NODE_ABSENT, absent, store_id, incarnation,
            )
        else:
            found = _walks_to(connection, ancestor_no, node_no)
            answer = AncestryAnswer(
                ancestor_no, node_no,
                ANCESTRY_ANCESTOR if found else ANCESTRY_NOT_ANCESTOR, (),
                store_id, incarnation,
            )
    logger.debug("observation ancestry read — %s over %s: %s", ancestor_no, node_no, answer.answer)
    return answer


def read_change_batch(
    connection: sqlite3.Connection, after_birth: int, after_migration_seq: int, max_events: int, *,
    overlap_ns: int = 0,
) -> ChangeBatch:
    """판 커서 *after_birth*·이동 커서 *after_migration_seq* 뒤의 변경 묶음 — 한 읽기 트랜잭션.

    판은 birth 순서로 최대 *max_events* 개를 훑고 그 가운데 add·retag 판만 싣는다. *overlap_ns* 가 0보다 크면
    (after_birth − overlap_ns, after_birth] 의 add·retag 판도 다시 싣는다 — 그 수는 상한에 세지 않는다(겹침이 상한을
    채워 커서가 서는 일이 없게). 이동은 seq 순서로 최대 *max_events* 개다.
    """
    for name, value in (("after_birth", after_birth), ("after_migration_seq", after_migration_seq),
                        ("overlap_ns", overlap_ns)):
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} has to be a non-negative integer, got {value!r}")
    if type(max_events) is not int or not 1 <= max_events <= MAX_BATCH_EVENTS:
        raise ValueError(f"max_events has to be 1..{MAX_BATCH_EVENTS}, got {max_events!r}")
    columns = "birth, item_no, ordinal, verb, stage_id, gist, caller_key"
    noted = (VERB_ADD, VERB_RETAG)
    with read_transaction(connection):
        require_supported_schema(connection)
        store_id, incarnation = store_identity_of(connection)
        overlap = connection.execute(
            f"SELECT {columns} FROM item_revision WHERE birth > ? AND birth <= ? AND verb IN (?, ?)"
            " ORDER BY birth", (max(0, after_birth - overlap_ns), after_birth, *noted),
        ).fetchall() if overlap_ns else []
        scanned = connection.execute(
            f"SELECT {columns} FROM item_revision WHERE birth > ? ORDER BY birth LIMIT ?",
            (after_birth, max_events),
        ).fetchall()
        moved = connection.execute(
            "SELECT seq, child_no, old_parent, new_parent FROM derivation_migration WHERE seq > ?"
            " ORDER BY seq LIMIT ?", (after_migration_seq, max_events),
        ).fetchall()
        refs = tuple(_revision_ref(row) for row in (*overlap, *scanned) if row[3] in noted)
        migrations = tuple(MigrationRef(int(row[0]), int(row[1]), int(row[2]), int(row[3])) for row in moved)
        nodes = sorted({ref.node_no for ref in refs} | {one.node_no for one in migrations})
        chains = {node: _chain(connection, node) for node in nodes}
    to_birth = int(scanned[-1][0]) if scanned else after_birth
    to_seq = migrations[-1].seq if migrations else after_migration_seq
    logger.debug("observation change batch read — store=%s birth %s->%s refs=%s (overlap %s) migration %s->%s",
                 store_id, after_birth, to_birth, len(refs), len(overlap), after_migration_seq, to_seq)
    return ChangeBatch(store_id, incarnation, after_birth, to_birth, after_migration_seq, to_seq, refs,
                       migrations, MappingProxyType(chains))


# ---------------------------------------------------------------- wire 꼴


def position_as_dict(position: StorePosition) -> Dict[str, Any]:
    return {"store_id": position.store_id, "incarnation": position.incarnation,
            "revision_birth": position.revision_birth}


def position_from_dict(document: Mapping[str, Any]) -> StorePosition:
    """wire 에서 돌아온 꼴 → 값. 꼴이 틀리면 올린다."""
    return StorePosition(_text(document, "store_id"), _text(document, "incarnation"),
                         _integer(document, "revision_birth"))


def ancestry_as_dict(answer: AncestryAnswer) -> Dict[str, Any]:
    return {"ancestor_no": answer.ancestor_no, "node_no": answer.node_no, "answer": answer.answer,
            "absent_nos": list(answer.absent_nos), "store_id": answer.store_id,
            "incarnation": answer.incarnation}


def ancestry_from_dict(document: Mapping[str, Any]) -> AncestryAnswer:
    absent = document["absent_nos"]
    if not isinstance(absent, list):
        raise ValueError("absent_nos has to be a list")
    return AncestryAnswer(
        _integer(document, "ancestor_no"), _integer(document, "node_no"),
        _text(document, "answer"), tuple(_number(one) for one in absent),
        _text(document, "store_id"), _text(document, "incarnation"),
    )


def batch_as_dict(batch: ChangeBatch) -> Dict[str, Any]:
    return {
        "store_id": batch.store_id, "incarnation": batch.incarnation,
        "after_birth": batch.after_birth, "to_birth": batch.to_birth,
        "after_migration_seq": batch.after_migration_seq, "to_migration_seq": batch.to_migration_seq,
        "refs": [
            {"birth": ref.birth, "node_no": ref.node_no, "revision_ordinal": ref.revision_ordinal,
             "verb": ref.verb, "stage_tag": ref.stage_tag, "gist": ref.gist, "caller_key": ref.caller_key}
            for ref in batch.refs
        ],
        "migrations": [
            {"seq": one.seq, "node_no": one.node_no, "old_parent": one.old_parent, "new_parent": one.new_parent}
            for one in batch.migrations
        ],
        "chains": [{"node_no": node, "chain": list(chain)} for node, chain in sorted(batch.chains.items())],
    }


def batch_from_dict(document: Mapping[str, Any]) -> ChangeBatch:
    refs, migrations, chains = document["refs"], document["migrations"], document["chains"]
    if not isinstance(refs, list) or not isinstance(migrations, list) or not isinstance(chains, list):
        raise ValueError("refs, migrations and chains have to be lists")
    decoded: Dict[int, Tuple[int, ...]] = {}
    for one in chains:
        chain = one["chain"]
        if not isinstance(chain, list) or not chain or _number(chain[0]) != _integer(one, "node_no"):
            raise ValueError("a chain starts with its own node")
        decoded[_integer(one, "node_no")] = tuple(_number(link) for link in chain)
    return ChangeBatch(
        _text(document, "store_id"), _text(document, "incarnation"),
        _integer(document, "after_birth"), _integer(document, "to_birth"),
        _integer(document, "after_migration_seq"), _integer(document, "to_migration_seq"),
        tuple(
            RevisionRef(_integer(ref, "birth"), _integer(ref, "node_no"),
                        _integer(ref, "revision_ordinal"), _text(ref, "verb"),
                        _optional_text(ref, "stage_tag"), _text(ref, "gist"),
                        _optional_text(ref, "caller_key"))
            for ref in refs
        ),
        tuple(MigrationRef(_integer(one, "seq"), _integer(one, "node_no"), _integer(one, "old_parent"),
                           _integer(one, "new_parent")) for one in migrations),
        MappingProxyType(decoded),
    )


# ---------------------------------------------------------------- 잔손


@contextmanager
def read_transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """읽기 트랜잭션 하나 — 세 읽기가 한 스냅숏에서 서게 하고, 끝나면 되돌린다."""
    if connection.in_transaction:
        raise RuntimeError("an observation read needs a connection without an open transaction")
    connection.execute("BEGIN")
    try:
        yield
    finally:
        connection.rollback()


def store_identity_of(connection: sqlite3.Connection) -> Tuple[str, str]:
    row = connection.execute(
        "SELECT store_id, incarnation FROM store_identity WHERE singleton=1"
    ).fetchone()
    if row is None:
        logger.error("observation read refused — the store has no identity row")
        raise ObservationSchemaUnsupported("the store has no identity row")
    return str(row[0]), str(row[1])


def _living(connection: sqlite3.Connection, number: int) -> bool:
    """판 열에 있고 마지막 판이 삭제가 아닌가."""
    row = connection.execute(
        "SELECT verb FROM item_revision WHERE item_no = ? ORDER BY ordinal DESC LIMIT 1",
        (number,),
    ).fetchone()
    return row is not None and row[0] != VERB_DELETE


def _revision_ref(row: Sequence[Any]) -> RevisionRef:
    return RevisionRef(int(row[0]), int(row[1]), int(row[2]), str(row[3]),
                       None if row[4] is None else str(row[4]), str(row[5]),
                       None if row[6] is None else str(row[6]))


def _chain(connection: sqlite3.Connection, node_no: int) -> Tuple[int, ...]:
    """*node_no* 에서 현재 부모 축을 따라 뿌리까지 — 고리나 끊긴 사슬은 추정하지 않고 올린다."""
    chain = [node_no]
    current = node_no
    while current != ROOT_ITEM_NO:
        row = connection.execute(
            "SELECT current_parent FROM derivation WHERE item_no = ?", (current,)
        ).fetchone()
        if row is None:
            logger.error("observation chain — node %s has no derivation row (from %s)", current, node_no)
            raise ObservationStoreInconsistent(f"node {current} has no derivation row")
        current = int(row[0])
        if current in chain:
            logger.error("observation chain — the current parent axis loops at %s (from %s)", current, node_no)
            raise ObservationStoreInconsistent(f"the current parent axis loops at node {current}")
        chain.append(current)
    return tuple(chain)


def _walks_to(connection: sqlite3.Connection, ancestor_no: int, node_no: int) -> bool:
    """*node_no* 에서 현재 부모 축을 따라 뿌리까지 오르며 *ancestor_no* 를 만나는가."""
    current = node_no
    seen: set[int] = set()
    while True:
        if current == ancestor_no:
            return True
        if current == ROOT_ITEM_NO:
            return False
        if current in seen:
            logger.error("observation ancestry — the current parent axis loops at %s (from %s)",
                         current, node_no)
            raise ObservationStoreInconsistent(f"the current parent axis loops at node {current}")
        seen.add(current)
        row = connection.execute(
            "SELECT current_parent FROM derivation WHERE item_no = ?", (current,)
        ).fetchone()
        if row is None:
            logger.error("observation ancestry — node %s has no derivation row (from %s)", current, node_no)
            raise ObservationStoreInconsistent(f"node {current} has no derivation row")
        current = int(row[0])


def _text(document: Mapping[str, Any], key: str) -> str:
    value = document[key]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{key} has to be a non-empty string, got {value!r}")
    return value


def _optional_text(document: Mapping[str, Any], key: str) -> Optional[str]:
    value = document[key]
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} has to be a string or null, got {value!r}")
    return value


def _integer(document: Mapping[str, Any], key: str) -> int:
    return _number(document[key])


def _number(value: Any) -> int:
    if type(value) is not int:
        raise ValueError(f"expected an integer, got {value!r}")
    return value


__all__: Sequence[str] = (
    "ANCESTRY_ANCESTOR",
    "ANCESTRY_ANSWERS",
    "ANCESTRY_NODE_ABSENT",
    "ANCESTRY_NOT_ANCESTOR",
    "MAX_BATCH_EVENTS",
    "AncestryAnswer",
    "ChangeBatch",
    "MigrationRef",
    "ObservationSchemaUnsupported",
    "ObservationStoreInconsistent",
    "RevisionRef",
    "StorePosition",
    "ancestry_as_dict",
    "ancestry_from_dict",
    "batch_as_dict",
    "batch_from_dict",
    "read_label_of",
    "read_store",
    "position_as_dict",
    "position_from_dict",
    "read_ancestry",
    "read_change_batch",
    "read_store_position",
    "read_transaction",
    "require_supported_schema",
    "store_identity_of",
)
