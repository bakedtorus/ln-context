"""StoreArchive — 저장소 ↔ 텍스트 (설계의 동작).

내보내기와 되돌리기가 한 쌍이다. 내보내기만 있으면 그것은 백업이 아니라 «백업한
셈»이고, 그 셈은 정작 필요한 날에만 드러난다.

산출물의 꼴: 표마다 JSON Lines 파일 하나, 한 줄이 한 행. 키는 칸 이름 그대로이고
이진 값(본문 해시)은 16진 문자열이다. 한 파일에 뭉치지 않는 이유는 diff가 «어느
표에서 무엇이 늘었나»를 스스로 말하게 하기 위해서다.

★**순서는 결정론적이다** — 표마다 기본 키로 정렬해 쓴다. 같은 저장소를 두 번
내보내면 바이트가 같아야 하고, 그래야 diff에 뜨는 것이 실제로 늘어난 것뿐이 된다.
정렬이 흔들리면 매 커밋이 통째로 바뀐 것처럼 보여 텍스트를 고른 이유가 사라진다.
판 열을 ``birth``(나노초 발급) 순으로 쓰는 것도 같은 이유다 — append 순서라 새
줄이 언제나 **끝에만** 붙는다.

★**파생 상태 표도 다른 표와 같이 실린다**(결정): 파생 표를
«재구성 가능»으로 미루면 재구성 코드가 두 번째 형태 지식이 되고 그것이 낡는 날
복원이 조용히 틀어진다. 되붓기는 실린 그대로 부은 뒤 워터마크를 사건 열과 대조해
어긋날 때만 오류 로그와 함께 다시 세운다. 설치가 미리 심은 파생 행(루트·워터마크)은
붓기 전에 비운다 — 안 비우면 보관물의 행과 겹친다.

★**되돌리기는 빈 저장소에만** 붓는다. 행이 있는 저장소에 부으면 무엇을 남기고
무엇을 덮을지가 조용한 선택이 되기 때문이다. 부은 뒤 표마다 행 수를 명세와
대조하고 어긋나면 loud raise 한다 — 상향과 같은 규율(조용한 부분 복원은 유실).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from lncontext.archive.publication import (
    LINES_SUFFIX, SEALED_BUNDLE_NAME, backup_file_names, publication_lock, recover_previous,
    require_backup_directory, swap_directories,
)

from lncontext.archive.archive_manifest import (
    MANIFEST_NAME,
    ArchiveManifest,
    TableShape,
)
from lncontext.archive.sealed_record_tables import (
    find_sealed_tables,
    pour_sealed_records,
    write_sealed_records,
)
from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.reservation_ledger import ReservationLedger
from lncontext.body.input_confrontation_store import INPUT_CONFRONTATION_TABLE
from lncontext.body.request_outcome import REQUEST_FIRST_SENT_COLUMN, REQUEST_TABLES
from lncontext.archive.old_stage_names import REVISIONS, adapted, moved_row, plan_of, writes_names
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_definition_migration import NameMigration
from lncontext.body.store_identity import IDENTITY_TABLE, StoreIdentity, renew_incarnation
from lncontext.body.project_message import PROJECT_MESSAGE_READ_TABLE, PROJECT_MESSAGE_TABLE
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE, StageDefinitionStore
from lncontext.body.store_label import LABEL_TABLE
from lncontext.body.related_link_split import RELATED_LINK_TABLE, split_related_citations
from lncontext.body.schema import (
    CITATION_ROLE_EVENT_TABLE,
    DERIVED_TABLES,
    STRUCTURED_SPEC_TABLE,
    RECOVERY_TABLES,
    TREE_STATE_TABLE,
    TREE_STATE_WATERMARK_TABLE,
    WORK_LEDGER_TABLES,
    expected_shape,
    fill_request_first_sent,
)
from lncontext.body.tree_state_table import TreeStateTable
from lncontext.body.work_ledger_store import WorkLedgerStore
from lncontext.interface_text import CITATION_ROLE_RENAMED_FROM
from lnportableio.text_file import open_text, read_text, write_text

logger = logging.getLogger(__name__)

# 옛 보관물에서 선 첫 판을 누가 눕혔나.
POURED_BY = "backup import"

# 나중에 선 사건 표 — 보관물에 없으면 «그 사건이 하나도 없던 저장소»다(복구 표 둘과
# 인용 역할 사건 열 · 설계, 요청 영수증).
ABSENT_MEANS_EMPTY = (
    *RECOVERY_TABLES,
    CITATION_ROLE_EVENT_TABLE,
    *REQUEST_TABLES,
    # 일의 판단 원장 넷 — 옛 보관물은 그 사건이 하나도 없던 저장소다.
    *WORK_LEDGER_TABLES,
    # 프로젝트 이름 — 옛 보관물은 이름이 없던 저장소다.
    LABEL_TABLE,
    # 프로젝트 사이 메시지의 보낸 함 — 옛 보관물은 메시지를 쓴 적이 없던 저장소다.
    PROJECT_MESSAGE_TABLE,
    # 읽음 표시 — 옛 보관물은 메시지를 읽은 적이 없던 저장소다.
    PROJECT_MESSAGE_READ_TABLE,
    # related 연결 — 옛 보관물의 related 답은 인용 표에 섞여 있다. 빈 표로
    # 받은 뒤 붓기 끝에서 설치의 상향과 같은 규칙으로 가른다.
    RELATED_LINK_TABLE,
    # 함수 실행이 연 입력 대면 — 옛 보관물은 대면을 연 적이 없던 저장소다.
    INPUT_CONFRONTATION_TABLE,
    # 명사·컨셉의 구조화 명세 — 옛 보관물은 명세를 쓴 적이 없던 저장소다.
    STRUCTURED_SPEC_TABLE,
)
# 파생 표에 나중에 덧붙은 칸 — 옛 보관물에는 없고, 부으면 기본값(NULL·0)
# 으로 채워진다. 워터마크의 규칙 판이 0으로 남으므로 되붓기의 대조가 표를 다시 세운다.
ABSENT_COLUMNS_TOLERATED = {
    TREE_STATE_TABLE: frozenset({"close_basis"}),
    TREE_STATE_WATERMARK_TABLE: frozenset(
        {"citation_role_seq", "fold_rule_version", "work_disposition_seq"}
    ),
    # 영수증의 최초 전송 시각 — 옛 보관물의 영수증은 부은 뒤 되붓는 시각을
    # 받아 재전송 시한 한 벌을 더 산다(설치의 상향과 같은 규칙).
    "request_outcome": frozenset({REQUEST_FIRST_SENT_COLUMN}),
    # 판의 호출자 key — 옛 보관물의 판은 호출자를 남기지 않았으므로 NULL로
    # 붓는다(귀속 미상 · 설치의 상향과 같은 규칙).
    "item_revision": frozenset({"caller_key"}),
    # 보낸 함의 저장소 차례 — 옛 보관물의 줄은 붓는 차례로 order_no를 받는다.
    PROJECT_MESSAGE_TABLE: frozenset({"order_no"}),
}


class StoreArchive:
    """한 저장소의 보관 — 형태는 언제나 :func:`expected_shape` 에서 온다."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        """정의는 저장소의 것이다 — 보관물은 정의의 모든 판을 함께 싣고, 되붓기의 표 대조는
        부은 정의의 마지막 판으로 상태를 다시 세운다."""
        self._connection = connection

    # ------------------------------------------------------------ 내보내기

    def export_to(
        self, directory: Path, *, on_staged: Optional[Callable[[Path], None]] = None,
    ) -> ArchiveManifest:
        """One read snapshot, private staging, then destination-locked publication.

        A savepoint pins all SELECTs without committing a caller's existing transaction.
        The optional consumer receives only completed private files, never the mutable target.
        """
        # Resolve once: retain the user's link and use one identity for staging,
        # locking and publication, including when the link's target is absent.
        directory = Path(directory).resolve()
        for _, _, filename in self._connection.execute("PRAGMA database_list"):
            if filename and Path(filename).resolve().is_relative_to(directory):
                raise OSError(f"backup destination contains an open database: {directory}")
        allowed_names = backup_file_names()
        require_backup_directory(directory, allowed_names)
        directory.parent.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=f".{directory.name}.export-", dir=directory.parent))
        savepoint = "archive_" + uuid.uuid4().hex
        try:
            self._connection.execute(f"SAVEPOINT {savepoint}")
            try:
                manifest = self._export_files(staged)
            finally:
                self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            if on_staged is not None:
                on_staged(staged)
            with publication_lock(directory):
                require_backup_directory(directory, allowed_names)
                recover_previous(directory, allowed_names)
                require_backup_directory(directory, allowed_names)
                swap_directories(directory, staged, directory.with_name(
                    f"{directory.name}.previous-{uuid.uuid4().hex}"
                ))
            return manifest
        except BaseException:
            logger.exception("backup snapshot/publication failed for %s", directory)
            raise
        finally:
            shutil.rmtree(staged, ignore_errors=True)

    def _export_files(self, directory: Path) -> ArchiveManifest:
        """표 전부를 *directory* 에 텍스트로 — 저장소는 읽기만 한다.

        파일 복사가 아니라 질의로 읽는 이유는 운용 중(라이브 저장소가 열린 채)
        에도 내보낼 수 있어야 하기 때문이다.

        ★**형태 표식(manifest)은 맨 마지막에 쓴다** — 중간에 멎으면 산출 자리에
        표식이 없고, 표식 없는 자리는 되돌리기가 읽지 못해 거절한다. 즉 반쯤 쓰인
        산출물이 «백업»으로 위장하는 창이 구조로 닫힌다(그 실패 자체는 예외로
        올라가 위 층의 사고 경계가 loud하게 답한다).
        """
        directory.mkdir(parents=True, exist_ok=True)
        shape_tables = expected_shape()
        # the sealed-record tables beside the schema go with the backup, rows unopened; an unknown table
        # refuses the export before anything is written, rather than being dropped quietly.
        sealed_found = find_sealed_tables(self._connection, shape_tables)
        shapes: Dict[str, TableShape] = {}
        for table in sorted(shape_tables):
            columns, rows = self._read(table)
            path = directory / f"{table}{LINES_SUFFIX}"
            write_text(path, "".join(
                    json.dumps(record, ensure_ascii=False, sort_keys=True)
                    + "\n"
                    for record in rows
                ))
            shapes[table] = TableShape(columns=tuple(columns), rows=len(rows))
        sealed_shapes = (
            write_sealed_records(self._connection, sealed_found, directory, write_text) if sealed_found else {}
        )
        manifest = ArchiveManifest(tables=shapes, sealed_tables=sealed_shapes)
        write_text(directory / MANIFEST_NAME, manifest.as_json())
        logger.info(
            "backup export — %d tables · %d rows -> %s",
            len(shapes),
            manifest.total_rows(),
            directory,
        )
        return manifest

    def _read(self, table: str) -> Tuple[List[str], List[Dict[str, Any]]]:
        """한 표를 기본 키 순으로 — 이진 값은 16진 문자열로 적는다."""
        info = list(self._connection.execute(f"PRAGMA table_info({table})"))
        columns = [str(column[1]) for column in info]
        keys = [str(column[1]) for column in info if int(column[5]) > 0]
        if not keys:  # 형태에 PK가 없으면 결정론이 깨진다 — 조용히 넘기지 않는다.
            raise RuntimeError(
                f"table {table!r} has no primary key, so no deterministic "
                "order can be built and the backup emits different bytes "
                "every run. Fix the schema."
            )
        order = ", ".join(keys)
        cursor = self._connection.execute(
            f"SELECT {', '.join(columns)} FROM {table} ORDER BY {order}"
        )
        rows = [
            {
                name: value.hex() if isinstance(value, bytes) else value
                for name, value in zip(columns, row)
            }
            for row in cursor
        ]
        return columns, rows

    # ------------------------------------------------------------ 되돌리기

    def import_from(
        self, directory: Path, old_table: Callable[[], Optional[ProcessDefinition]] = lambda: None,
        chain_answer: Callable[[], Optional[bool]] = lambda: None,
    ) -> ArchiveManifest:
        """*directory* 의 보관물을 **빈 저장소**에 붓는다 — 아니면 거절.

        암호화된 묶음(:data:`SEALED_BUNDLE_NAME`)은 여는 열쇠가 이 판에 없으므로 무엇이 왜 안 되는지 말하며 거절한다.
        """
        if (Path(directory) / SEALED_BUNDLE_NAME).exists():
            logger.error("import refused — %s holds an encrypted bundle why=sealed_bundle", directory)
            raise RuntimeError(
                f"{directory} holds an encrypted backup bundle ({SEALED_BUNDLE_NAME}), and this edition of ln-context "
                "restores plain-text backups only; nothing was changed. Export a plain-text backup with the edition "
                "that wrote it, then restore that directory."
            )
        manifest = ArchiveManifest.from_json(
            read_text(directory / MANIFEST_NAME)
        )
        # 정의가 서기 전의 보관물이면 붓는 동안 이름을 식별자로 옮긴다. *old_table* 은 제 이름을 쓰던
        # 저장소의 옛 표를, *chain_answer* 는 모양이 같은 chain 에 대한 사람의 답을 읽는 길이다 — 이 갈래에서만 부른다.
        plan = None
        if writes_names(manifest):
            plan = plan_of(
                directory, old_table(), chain_answer(),
                target_store_id=StoreIdentity.read(self._connection).store_id,
            )
            manifest = adapted(manifest)
        receipt_tables = set(REQUEST_TABLES).intersection(manifest.tables)
        if receipt_tables and receipt_tables != set(REQUEST_TABLES):
            raise RuntimeError(
                "the backup has incomplete request evidence tables; "
                "a receipt and its effect references must be restored together"
            )
        differences = manifest.differences_from(
            {name: frozenset(cols) for name, cols in expected_shape().items()},
            absent_means_empty=(
                *ABSENT_MEANS_EMPTY, IDENTITY_TABLE, *((STAGE_DEFINITION_TABLE,) if plan is not None else ()),
            ),
            absent_columns_tolerated=ABSENT_COLUMNS_TOLERATED,
        )
        absent = [
            name for name in ABSENT_MEANS_EMPTY if name not in manifest.tables
        ]
        if absent:
            logger.info(
                "import — the backup predates the tables %s; they are poured "
                "as empty (none of those events had happened)",
                " · ".join(absent),
            )
        if differences:
            raise RuntimeError(
                "the backup shape differs from what the current code "
                "expects — "
                + " · ".join(differences)
                + ". Pouring a mismatched shape surfaces the mismatch much "
                "later, at an unrelated tool."
            )
        if self._connection.in_transaction:
            raise RuntimeError("backup import requires an idle connection")
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            occupied = self._occupied_tables()
            if occupied:
                raise RuntimeError(
                    "the target store is not empty: "
                    + " · ".join(
                        f"{name}({count} rows)" for name, count in occupied
                    )
                    + ". What to keep and what to overwrite cannot be chosen "
                    "silently. Pour into an empty store."
                )
            for table in DERIVED_TABLES:
                # 설치가 심은 파생 행(루트 상태·워터마크)을 비운다 — 보관물의 같은 키와
                # 겹치면 INSERT OR REPLACE가 조용히 덮어 «부은 것»과 «있던 것»이 섞인다.
                self._connection.execute(f"DELETE FROM {table}")
            # 설치가 심은 첫 판도 비운다 — 판 열은 보관물의 것 전부가 그대로 선다.
            self._connection.execute(f"DELETE FROM {STAGE_DEFINITION_TABLE}")
            for table, shape in sorted(manifest.tables.items()):
                if plan is not None and table in DERIVED_TABLES:
                    continue  # 닫음이 더해진 정의로 다시 접는다.
                self._write(table, shape.columns, directory / f"{table}{LINES_SUFFIX}", plan)
            if plan is not None:
                StageDefinitionStore(self._connection).append(plan.definition, time.time(), POURED_BY)
            # the sealed-record tables are created from their CREATE statements and poured, so the
            # restored store is a sealed store again and opening it without its seal port stops.
            pour_sealed_records(self._connection, manifest.sealed_tables, directory, open_text)
            fill_request_first_sent(self._connection, time.time())
            rebuilt = self._reconcile_tree_state()
            self._verify_rows(manifest, skip=DERIVED_TABLES if rebuilt else ())
            # 부은 행 수를 대조한 **뒤에** 가른다 — 옛 보관물의 related 답 인용이
            # related_link로 옮겨 가면 인용 표의 행 수가 보관물과 달라지기 때문이다. 표식이
            # 확정마다라 새 보관물에서는 옮길 것이 없다.
            split_related_citations(self._connection)
            if IDENTITY_TABLE in manifest.tables:
                if manifest.tables[IDENTITY_TABLE].rows != 1:
                    raise RuntimeError("a store identity backup must contain exactly one row")
            renew_incarnation(self._connection)
            self._connection.commit()
        except BaseException:
            self._connection.rollback()
            raise
        logger.info(
            "backup import — %d tables · %d rows <- %s",
            len(manifest.tables),
            manifest.total_rows(),
            directory,
        )
        return manifest

    def _reconcile_tree_state(self) -> bool:
        """부은 파생 상태 표를 사건 열과 대조한다 — 어긋나면 loud 재구축.

        보관물이 실어 온 표를 그대로 믿는 조건은 하나, 워터마크가 부은 사건 열의
        끝과 같은 것이다. 다르면(손으로 고친 보관물·반쪽 보관물) 오류 로그를 띄우고
        부은 사건에서 다시 세운다 — 파생물이라 잃는 것이 없고, 조용히 낡은 표를
        두면 첫 지도가 거짓을 말한다. 부은 행과 같은 트랜잭션이라 반쯤 선
        표가 밖에서 보이지 않는다. 다시 세웠으면 참 — 그때 파생 표의 행 수는
        보관물과 다를 수 있으므로 행 수 대조가 그 표를 건너뛴다(사건 열은 그대로
        대조한다).
        """
        latest = StageDefinitionStore(self._connection).latest()
        if latest is None:
            raise RuntimeError("the backup carries no stage definition revision, so no stage in it can be judged")
        items = ItemStore(self._connection)
        edges = EdgeStore(self._connection)
        table = TreeStateTable(
            self._connection,
            Projection(
                items,
                edges,
                ReflectionClosure(
                    items,
                    edges,
                    CitationRoleStore(self._connection),
                    latest.definition.process_definition(),
                    WorkLedgerStore(self._connection),
                    ReservationLedger(self._connection),
                ),
            ),
        )
        if table.is_fresh():
            logger.debug(
                "import — the derived state table watermark matches the "
                "event log, so it is trusted as poured"
            )
            return False
        logger.error(
            "import — the derived state table disagrees with the poured "
            "event log (table %r != event %s): rebuilding it",
            table.watermark(),
            table.event_end().coordinates(),
        )
        table.rebuild()
        return True

    def _occupied_tables(self) -> List[Tuple[str, int]]:
        """비어 있지 않은 표 — 루트 노드 한 줄은 설치의 산출이라 세지 않는다."""
        occupied: List[Tuple[str, int]] = []
        for table in sorted(expected_shape()):
            if table in (*DERIVED_TABLES, IDENTITY_TABLE):
                continue  # 설치가 심은 파생 행(루트·워터마크)은 채움이 아니다.
            if table == STAGE_DEFINITION_TABLE and StageDefinitionStore(self._connection).latest_no() <= 1:
                continue  # 설치가 심은 첫 판도 채움이 아니다.
            count = int(
                self._connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            )
            if table == "item_revision":
                count -= int(
                    self._connection.execute(
                        "SELECT COUNT(*) FROM item_revision WHERE item_no = 0"
                    ).fetchone()[0]
                )
            if count > 0:
                occupied.append((table, count))
        return occupied

    def _write(
        self, table: str, columns: Sequence[str], path: Path, plan: Optional[NameMigration] = None
    ) -> None:
        """한 표를 붓는다 — 이진 칸은 16진 문자열에서 되살린다."""
        blobs = {
            str(column[1])
            for column in self._connection.execute(
                f"PRAGMA table_info({table})"
            )
            if str(column[2]).upper() == "BLOB"
        }
        placeholders = ", ".join("?" for _ in columns)
        statement = (
            f"INSERT OR REPLACE INTO {table} ({', '.join(columns)})"
            f" VALUES ({placeholders})"
        )
        with open_text(path) as source:
            for line in source:
                if not line.strip():
                    continue
                record = json.loads(line)
                if plan is not None and table == REVISIONS:
                    record = moved_row(record, plan)
                if table == CITATION_ROLE_EVENT_TABLE:
                    # 옛 이름의 역할은 지금 이름으로 붓는다 — 행 수는 그대로다.
                    role = record.get("role")
                    record = {**record, "role": CITATION_ROLE_RENAMED_FROM.get(str(role), role)}
                self._connection.execute(
                    statement,
                    [
                        bytes.fromhex(record[name])
                        if name in blobs and record[name] is not None
                        else record[name]
                        for name in columns
                    ],
                )

    def _verify_rows(
        self, manifest: ArchiveManifest, skip: Sequence[str] = ()
    ) -> None:
        """부은 뒤 행 수 대조 — 어긋나면 loud raise(조용한 부분 복원은 유실).

        *skip* 은 되붓기가 다시 세운 파생 표들이다 — 그 표의 행 수는 보관물이
        아니라 부은 사건이 정하므로 대조의 대상이 아니고, 다시 세운 사실은 이미
        오류 로그가 말했다.
        """
        for table, shape in sorted(manifest.tables.items()):
            if table in skip:
                continue
            here = int(
                self._connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            )
            if here != shape.rows:
                raise RuntimeError(
                    f"row count mismatch on import — table {table!r}: "
                    f"backup {shape.rows} rows -> store {here} rows"
                )
