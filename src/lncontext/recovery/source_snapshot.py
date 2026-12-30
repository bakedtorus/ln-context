"""SourceSnapshot — 원본 저장소의 **불변 스냅샷**.

복구의 입력은 살아 있는 저장소가 아니라 소유자의 읽기 도구가 내놓은 보관물
(:class:`~lncontext.archive.store_archive.StoreArchive` 의 JSONL 한 벌)이다. 그
텍스트를 사건 열 다섯으로 읽어 들고, 그 위에서 «어느 항목이 어느 판을 가졌고
누구를 가리키나»를 답한다. 저장소 파일을 직접 열지 않는 이유는 둘이다 — 원격
요청자가 임의 로컬 DB 를 열게 하지 않는다 · 분석 도중 원본이
바뀌면 계획의 근거가 흔들리므로 근거는 한 번 찍힌 텍스트라야 한다.

★**스냅샷 digest 는 사건 열의 것**이다: 파생 상태 표 둘과 복구 표 둘은 빼고 다섯
열의 정렬된 행을 sha256 으로 접는다. 같은 원본을 두 번 내보내면 같은 digest 가
나오고, 적용 직전의 재검증이 이 값으로 «계획이 본 원본이 지금
등록된 원본인가»를 묻는다.

★**인용의 역할 사건 열은 선택이다**: 그 표가 없는 옛 보관물은
«역할 사건이 없던 저장소»로 읽는다. 사건이 하나라도 있으면 digest 에 접혀 들어가고,
하나도 없으면 접히지 않는다 — 그래서 역할 사건이 없는 원본의 digest 는 그 표가
생기기 전과 같다(이미 세운 계획이 낡은 것으로 오인되지 않는다).

★**related 연결은 제 열이고, 옛 보관물에서는 인용에서 가른다**: ``related_link``
표가 있으면 읽고, 없으면 빈 것으로 읽는다. 그 뒤 설치의 상향과 **같은 규칙**
(:func:`~lncontext.body.related_link_split.plan_split`)을 스냅샷의 인용·예약 원장·역할 사건에 돌려,
옛 확정의 related 답 인용을 인용에서 빼 related 연결로 옮긴다. 그래서 옛 보관물의 원본도 상향된
대상과 같은 꼴로 견주고 편입한다. digest 는 보관물의 행 그대로에서 접으므로 이 가르기에 흔들리지
않고, related 표의 행은 **있을 때만** 접는다(역할 사건과 같은 이유).

★**지원하지 않는 이력은 위치와 이유로 답한다**(:meth:`SourceSnapshot.faults`):
판 서수의 빈틈, 어휘 밖 동사, 파생 없는 항목, 인용이 가리키는 판 서수의 초과,
순환 부모. 하나라도 있으면 계획기는 적용 계획을 만들지 않는다 — 반쯤 옮긴 이력은
옮기지 않은 이력보다 나쁘다.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from lncontext.archive.archive_manifest import MANIFEST_NAME, ArchiveManifest
from lncontext.archive.store_archive import LINES_SUFFIX
from lncontext.body.related_link_split import (
    RELATED_LINK_TABLE,
    CitationRow,
    plan_split,
    reservation_facts,
)
from lncontext.body.stage_definition import StageDefinition, definition_from_text, is_stage_id
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.body.stage_id import StageId
from lncontext.body.schema import (
    PARALLEL_ATTRIBUTES,
    REVISION_VERBS,
    ROOT_ITEM_NO,
    WORK_LEDGER_TABLES,
)
from lnportableio.text_file import open_text, read_text

logger = logging.getLogger(__name__)

# 선택 사건 열 — 있으면 읽고 없으면 비어 있는 것으로 읽는다(모듈 도크).
ROLE_EVENT_TABLE = "citation_role_event"

# 스냅샷이 읽는 사건 열 다섯 — 파생 표와 복구 표는 원본의 «무엇이 일어났나»가 아니다.
EVENT_TABLES: Tuple[str, ...] = (
    "item_revision",
    "derivation",
    "derivation_migration",
    "citation",
    "parallel",
    "reservation_event",
)

# 이력 결함의 종류 — 위치(항목·판)와 함께 응답에 실린다.
FAULT_ORDINAL_GAP = "ordinal_gap"
FAULT_VERB_UNKNOWN = "verb_unknown"
FAULT_DERIVATION_ABSENT = "derivation_absent"
FAULT_CITED_ORDINAL_BEYOND = "cited_ordinal_beyond_history"
FAULT_PARENT_CYCLE = "parent_cycle"
FAULT_PARALLEL_ATTR_UNKNOWN = "parallel_attr_unknown"
FAULT_ENDPOINT_ABSENT = "endpoint_absent"


@dataclass(frozen=True)
class SourceRevision:
    """원본 판 한 줄 — 보관물의 칸 그대로(digest 는 16진 문자열)."""

    birth: int
    item_no: int
    ordinal: int
    verb: str
    stage_tag: Optional[str]
    gist: str
    body: str
    body_digest: str
    knot_ref: Optional[int]
    disposition: Optional[str]
    note: Optional[str]
    captured_at: float
    actor: Optional[str]
    # 그 판을 쓴 호출의 호출자 key — 칸이 생기기 전의 보관물에는 없다.
    caller_key: Optional[str] = None

    def history_key(self) -> Tuple[Any, ...]:
        """동일 이력 대조의 재료 — 번호·birth·시각을 뺀 «내용과 자리»."""
        return (
            self.ordinal,
            self.verb,
            self.stage_tag,
            self.gist,
            self.body_digest,
            self.disposition,
            self.note,
        )


@dataclass(frozen=True)
class SourceDerivation:
    item_no: int
    born_parent: int
    current_parent: int


@dataclass(frozen=True)
class SourceMigration:
    seq: int
    child_no: int
    old_parent: int
    new_parent: int
    cause: str
    ground_from: Optional[int]
    ground_to: Optional[int]
    reason: Optional[str]
    at: float


@dataclass(frozen=True)
class SourceCitation:
    seq: int
    from_no: int
    to_no: int
    target_ordinal: int
    at: float


@dataclass(frozen=True)
class SourceRelated:
    """원본 related 연결 한 줄 — 옛 보관물에서 가른 줄은 인용의 순번을 그대로 든다."""

    seq: int
    from_no: int
    to_no: int
    target_ordinal: int
    at: float


@dataclass(frozen=True)
class SourceParallel:
    seq: int
    from_no: int
    to_no: int
    attr: str
    ground_knot: Optional[int]
    at: float


@dataclass(frozen=True)
class SourceCitationRole:
    """원본 인용의 역할 사건 한 줄 — 인용은 원본 순번으로 가리킨다."""

    seq: int
    citation_seq: int
    role: str
    at: float


@dataclass(frozen=True)
class HistoryFault:
    """지원하지 않는 이력 하나 — 어디서(항목·판·사건) 무엇이."""

    kind: str
    item_no: Optional[int]
    detail: str

    def as_dict(self) -> Dict[str, Any]:
        return {"kind_tag": self.kind, "node_no": self.item_no, "detail": self.detail}


def _stage_of(row: Mapping[str, Any]) -> Optional[str]:
    """판 한 줄의 stage — 식별자면 값 객체이고, 식별자가 서기 전의 보관물이면 그 글자 그대로다."""
    found = row.get("stage_id", row.get("stage_tag"))
    if found is None:
        return None
    return StageId(str(found)) if is_stage_id(str(found)) else str(found)


def _optional_int(value: Any) -> Optional[int]:
    return None if value is None else int(value)


class SourceSnapshot:
    """보관물 한 벌을 읽은 원본 — 질의는 전부 메모리 위의 계산이다."""

    def __init__(
        self,
        revisions: Iterable[SourceRevision],
        derivations: Iterable[SourceDerivation],
        migrations: Iterable[SourceMigration],
        citations: Iterable[SourceCitation],
        parallels: Iterable[SourceParallel],
        reservation_rows: Iterable[Mapping[str, Any]],
        digest: str,
        table_columns: Mapping[str, Tuple[str, ...]],
        citation_roles: Iterable[SourceCitationRole] = (),
        work_ledger_rows: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
        related_links: Iterable[SourceRelated] = (),
        definition: Optional[StageDefinition] = None,
    ) -> None:
        # 원본의 마지막 정의 — 정의의 판 표가 없는 옛 보관물이면 없다.
        self._definition = definition
        self._revisions: Dict[int, List[SourceRevision]] = {}
        for revision in sorted(revisions, key=lambda one: (one.item_no, one.ordinal)):
            self._revisions.setdefault(revision.item_no, []).append(revision)
        self._derivations: Dict[int, SourceDerivation] = {
            one.item_no: one for one in derivations
        }
        self._migrations = tuple(sorted(migrations, key=lambda one: one.seq))
        self._parallels = tuple(sorted(parallels, key=lambda one: one.seq))
        self._citation_roles = tuple(
            sorted(citation_roles, key=lambda one: one.seq)
        )
        self._reservation_rows = tuple(reservation_rows)
        self._citations, self._related = self._split_related(
            tuple(sorted(citations, key=lambda one: one.seq)),
            tuple(sorted(related_links, key=lambda one: one.seq)),
        )
        # 일의 판단 원장 넷 — 원본 번호 그대로의 행. 편입이 번호를 옮긴다.
        self._work_ledger_rows: Dict[str, Tuple[Mapping[str, Any], ...]] = {
            table: tuple(sorted(rows, key=lambda one: int(one["seq"])))
            for table, rows in (work_ledger_rows or {}).items()
        }
        self._digest = digest
        self._table_columns = dict(table_columns)
        self._children: Dict[int, List[int]] = {}
        for pair in self._derivations.values():
            self._children.setdefault(pair.current_parent, []).append(pair.item_no)
            if pair.born_parent != pair.current_parent:
                self._children.setdefault(pair.born_parent, []).append(pair.item_no)
        for members in self._children.values():
            members.sort()

    def _split_related(
        self,
        citations: Tuple[SourceCitation, ...],
        related: Tuple[SourceRelated, ...],
    ) -> Tuple[Tuple[SourceCitation, ...], Tuple[SourceRelated, ...]]:
        """옛 확정의 related 답 인용을 가른다 — 설치의 상향과 같은 규칙(모듈 도크)."""
        facts = reservation_facts(
            (
                int(row["res_no"]),
                str(row["kind"]),
                json.loads(row["payload"]) if isinstance(row.get("payload"), str) else dict(row.get("payload") or {}),
            )
            for row in self._reservation_rows
            if row.get("kind") in ("committed", "answered")
        )
        split = plan_split(
            (CitationRow(one.seq, one.from_no, one.to_no) for one in citations),
            facts,
            {role.citation_seq for role in self._citation_roles},
        )
        if split.is_empty():
            return citations, related
        moved = {row.seq for row in split.moved}
        copied = {row.seq for row in split.copied}
        standing = {(one.from_no, one.to_no) for one in related}
        gained: List[SourceRelated] = []
        for citation in citations:
            if citation.seq in moved or citation.seq in copied:
                if (citation.from_no, citation.to_no) in standing:
                    continue
                standing.add((citation.from_no, citation.to_no))
                gained.append(SourceRelated(citation.seq, citation.from_no, citation.to_no,
                                            citation.target_ordinal, citation.at))
        logger.info(
            "recovery source — %d citation(s) of old commits that answered related read as related links; "
            "%d with a citation role stay citations too",
            len(split.moved), len(split.copied),
        )
        return (
            tuple(one for one in citations if one.seq not in moved),
            related + tuple(gained),
        )

    # ------------------------------------------------------------ 적재

    @classmethod
    def load(cls, directory: Path) -> "SourceSnapshot":
        """보관 디렉터리 하나 → 스냅샷. 표식(manifest)이 없으면 loud raise."""
        manifest_path = directory / MANIFEST_NAME
        if not manifest_path.is_file():
            raise FileNotFoundError(
                f"{directory} carries no {MANIFEST_NAME}; a recovery source has "
                "to be a complete export of the source store (export_to_backup "
                "or lncontext-archive export)"
            )
        manifest = ArchiveManifest.from_json(read_text(manifest_path))
        rows: Dict[str, List[Dict[str, Any]]] = {}
        for table in EVENT_TABLES:
            if table not in manifest.tables:
                raise ValueError(
                    f"the source export at {directory} has no table {table!r}; "
                    "an event table is missing, so this is not a whole store"
                )
            rows[table] = cls._rows(directory / f"{table}{LINES_SUFFIX}")
            if len(rows[table]) != manifest.tables[table].rows:
                raise ValueError(
                    f"table {table!r} of the source export has "
                    f"{len(rows[table])} rows but its manifest says "
                    f"{manifest.tables[table].rows}"
                )
        related_rows: List[Dict[str, Any]] = []
        if RELATED_LINK_TABLE in manifest.tables:
            related_rows = cls._rows(directory / f"{RELATED_LINK_TABLE}{LINES_SUFFIX}")
            if len(related_rows) != manifest.tables[RELATED_LINK_TABLE].rows:
                raise ValueError(
                    f"table {RELATED_LINK_TABLE!r} of the source export has "
                    f"{len(related_rows)} rows but its manifest says "
                    f"{manifest.tables[RELATED_LINK_TABLE].rows}"
                )
        role_rows: List[Dict[str, Any]] = []
        if ROLE_EVENT_TABLE in manifest.tables:
            role_rows = cls._rows(directory / f"{ROLE_EVENT_TABLE}{LINES_SUFFIX}")
            if len(role_rows) != manifest.tables[ROLE_EVENT_TABLE].rows:
                raise ValueError(
                    f"table {ROLE_EVENT_TABLE!r} of the source export has "
                    f"{len(role_rows)} rows but its manifest says "
                    f"{manifest.tables[ROLE_EVENT_TABLE].rows}"
                )
        ledger_rows: Dict[str, List[Dict[str, Any]]] = {}
        for table in WORK_LEDGER_TABLES:
            if table not in manifest.tables:
                continue  # 옛 보관물 — 그 사건이 하나도 없던 원본이다.
            ledger_rows[table] = cls._rows(directory / f"{table}{LINES_SUFFIX}")
            if len(ledger_rows[table]) != manifest.tables[table].rows:
                raise ValueError(
                    f"table {table!r} of the source export has "
                    f"{len(ledger_rows[table])} rows but its manifest says "
                    f"{manifest.tables[table].rows}"
                )
        definition_rows: List[Dict[str, Any]] = []
        if STAGE_DEFINITION_TABLE in manifest.tables:
            definition_rows = cls._rows(directory / f"{STAGE_DEFINITION_TABLE}{LINES_SUFFIX}")
            if len(definition_rows) != manifest.tables[STAGE_DEFINITION_TABLE].rows:
                raise ValueError(
                    f"table {STAGE_DEFINITION_TABLE!r} of the source export has "
                    f"{len(definition_rows)} rows but its manifest says "
                    f"{manifest.tables[STAGE_DEFINITION_TABLE].rows}"
                )
        digest = cls._digest_of(rows, role_rows, ledger_rows, related_rows, definition_rows)
        snapshot = cls(
            revisions=(
                SourceRevision(
                    birth=int(one["birth"]),
                    item_no=int(one["item_no"]),
                    ordinal=int(one["ordinal"]),
                    verb=str(one["verb"]),
                    stage_tag=_stage_of(one),
                    gist=str(one["gist"]),
                    body=str(one["body"]),
                    body_digest=str(one["body_digest"]),
                    knot_ref=_optional_int(one.get("knot_ref")),
                    disposition=one.get("disposition"),
                    note=one.get("note"),
                    captured_at=float(one["captured_at"]),
                    actor=one.get("actor"),
                    caller_key=one.get("caller_key"),
                )
                for one in rows["item_revision"]
            ),
            derivations=(
                SourceDerivation(int(one["item_no"]), int(one["born_parent"]), int(one["current_parent"]))
                for one in rows["derivation"]
            ),
            migrations=(
                SourceMigration(
                    seq=int(one["seq"]),
                    child_no=int(one["child_no"]),
                    old_parent=int(one["old_parent"]),
                    new_parent=int(one["new_parent"]),
                    cause=str(one["cause"]),
                    ground_from=_optional_int(one.get("ground_from")),
                    ground_to=_optional_int(one.get("ground_to")),
                    reason=one.get("reason"),
                    at=float(one["at"]),
                )
                for one in rows["derivation_migration"]
            ),
            citations=(
                SourceCitation(int(one["seq"]), int(one["from_no"]), int(one["to_no"]), int(one["target_ordinal"]), float(one["at"]))
                for one in rows["citation"]
            ),
            parallels=(
                SourceParallel(int(one["seq"]), int(one["from_no"]), int(one["to_no"]), str(one["attr"]), _optional_int(one.get("ground_knot")), float(one["at"]))
                for one in rows["parallel"]
            ),
            reservation_rows=rows["reservation_event"],
            digest=digest,
            table_columns={name: shape.columns for name, shape in manifest.tables.items()},
            citation_roles=(
                SourceCitationRole(
                    seq=int(one["seq"]),
                    citation_seq=int(one["citation_seq"]),
                    role=str(one["role"]),
                    at=float(one["at"]),
                )
                for one in role_rows
            ),
            work_ledger_rows=ledger_rows,
            related_links=(
                SourceRelated(int(one["seq"]), int(one["from_no"]), int(one["to_no"]),
                              int(one["target_ordinal"]), float(one["at"]))
                for one in related_rows
            ),
            definition=None if not definition_rows else definition_from_text(
                str(max(definition_rows, key=lambda one: int(one["revision_no"]))["definition_json"])
            ),
        )
        logger.info(
            "recovery source loaded — %s · %d nodes · %d revisions · digest %s",
            directory,
            len(snapshot._revisions),
            sum(len(v) for v in snapshot._revisions.values()),
            digest[:12],
        )
        return snapshot

    @staticmethod
    def _rows(path: Path) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        with open_text(path) as source:
            for line in source:
                if line.strip():
                    out.append(json.loads(line))
        return out

    @staticmethod
    def _digest_of(
        rows: Mapping[str, List[Dict[str, Any]]],
        role_rows: Sequence[Dict[str, Any]] = (),
        ledger_rows: Optional[Mapping[str, Sequence[Dict[str, Any]]]] = None,
        related_rows: Sequence[Dict[str, Any]] = (),
        definition_rows: Sequence[Dict[str, Any]] = (),
    ) -> str:
        """사건 열 다섯의 정렬된 정규 JSON → sha256. 표 이름 순·행은 파일 순(PK 순).

        역할 사건은 **있을 때만** 뒤에 접는다(모듈 도크).
        """
        hasher = hashlib.sha256()
        tables: List[Tuple[str, Sequence[Dict[str, Any]]]] = [
            (table, rows[table]) for table in EVENT_TABLES
        ]
        if role_rows:
            tables.append((ROLE_EVENT_TABLE, role_rows))
        # 원장 넷도 **행이 있을 때만** 접는다 — 원장이 빈 원본의 지문은 원장을 모르던
        # 코드의 지문과 같아서, 그 사이에 세운 계획이 낡지 않는다.
        for table in WORK_LEDGER_TABLES:
            if (ledger_rows or {}).get(table):
                tables.append((table, (ledger_rows or {})[table]))
        # related 연결도 **행이 있을 때만** 접는다 — 옛 보관물의 지문이 그대로다.
        if related_rows:
            tables.append((RELATED_LINK_TABLE, related_rows))
        # 정의의 판도 **행이 있을 때만** 접는다 — 옛 보관물의 지문이 그대로다.
        if definition_rows:
            tables.append((STAGE_DEFINITION_TABLE, definition_rows))
        for table, records in tables:
            hasher.update(table.encode("utf-8"))
            for record in records:
                hasher.update(
                    json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
                )
                hasher.update(b"\n")
        return hasher.hexdigest()

    # ------------------------------------------------------------ 조회

    def digest(self) -> str:
        return self._digest

    def definition(self) -> Optional[StageDefinition]:
        """원본의 마지막 정의 — 옛 보관물이면 ``None``."""
        return self._definition

    def stages_of(self, nodes: Iterable[int]) -> FrozenSet[str]:
        """그 항목들의 판이 쓴 stage 전부 — 식별자이거나, 옛 보관물이면 글자다."""
        return frozenset(
            one.stage_tag for no in nodes for one in self._revisions.get(no, ()) if one.stage_tag is not None
        )

    def nestings(self) -> FrozenSet[Tuple[str, str]]:
        """지금 파생에서 본 (부모의 stage, 자식의 stage) 쌍 — 뿌리의 stage 는 빈 글자다."""
        found: Set[Tuple[str, str]] = set()
        for pair in self._derivations.values():
            child = self.stage_of(pair.item_no)
            parent = "" if pair.current_parent == ROOT_ITEM_NO else self.stage_of(pair.current_parent)
            if child is not None and parent is not None and pair.item_no != ROOT_ITEM_NO:
                found.add((parent, child))
        return frozenset(found)

    def stage_of(self, item_no: int) -> Optional[str]:
        """그 항목이 지금 선 stage — 마지막으로 stage 를 실은 판의 것이다."""
        for revision in reversed(self._revisions.get(item_no, ())):
            if revision.stage_tag is not None:
                return revision.stage_tag
        return None

    def with_stages(self, ids_by_word: Mapping[str, str]) -> "SourceSnapshot":
        """옛 글자를 이은 식별자로 바꾼 스냅샷 — 지문은 원본의 것 그대로다."""
        if not ids_by_word:
            return self
        matched = copy.copy(self)
        matched._revisions = {
            no: [
                one if one.stage_tag not in ids_by_word or one.stage_tag is None
                else replace(one, stage_tag=StageId(ids_by_word[one.stage_tag]))
                for one in revisions
            ]
            for no, revisions in self._revisions.items()
        }
        return matched

    def table_columns(self) -> Dict[str, Tuple[str, ...]]:
        return dict(self._table_columns)

    def nodes(self) -> Tuple[int, ...]:
        """루트를 뺀 항목 번호 전량 — 오름차순."""
        return tuple(sorted(no for no in self._revisions if no != ROOT_ITEM_NO))

    def has_node(self, item_no: int) -> bool:
        return item_no in self._revisions

    def revisions_of(self, item_no: int) -> Tuple[SourceRevision, ...]:
        return tuple(self._revisions.get(item_no, ()))

    def current_of(self, item_no: int) -> Optional[SourceRevision]:
        """현행 판 — 마지막 판(삭제 판이면 삭제된 항목이지만 판은 그대로 답한다)."""
        revisions = self._revisions.get(item_no)
        return None if not revisions else revisions[-1]

    def all_revisions_by_birth(self, nodes: Iterable[int]) -> Tuple[SourceRevision, ...]:
        """선택 항목들의 판 전량을 원본 birth 순으로 — 편입이 이 순서로 눕힌다."""
        wanted = set(nodes)
        return tuple(
            sorted(
                (one for no in wanted for one in self._revisions.get(no, ())),
                key=lambda one: (one.birth, one.item_no, one.ordinal),
            )
        )

    def derivation_of(self, item_no: int) -> Optional[SourceDerivation]:
        return self._derivations.get(item_no)

    def children_of(self, item_no: int) -> Tuple[int, ...]:
        """생성 부모 또는 현재 부모가 *item_no* 인 항목들."""
        return tuple(self._children.get(item_no, ()))

    def migrations(self) -> Tuple[SourceMigration, ...]:
        return self._migrations

    def citations(self) -> Tuple[SourceCitation, ...]:
        return self._citations

    def parallels(self) -> Tuple[SourceParallel, ...]:
        return self._parallels

    def related_links(self) -> Tuple[SourceRelated, ...]:
        """related 연결 — 옛 보관물이면 인용에서 가른 줄이 함께 선다(모듈 도크)."""
        return self._related

    def work_ledger_rows(self, table: str) -> Tuple[Mapping[str, Any], ...]:
        """원장 하나의 원본 행(순번 순) — 그 표가 없던 원본이면 빈 답."""
        return self._work_ledger_rows.get(table, ())

    def citation_roles(self) -> Tuple[SourceCitationRole, ...]:
        """원본 인용의 역할 사건 전량(순번 순) — 편입이 옮겨 심는다."""
        return self._citation_roles

    def reservation_rows(self) -> Tuple[Mapping[str, Any], ...]:
        return self._reservation_rows

    def vocabulary(self) -> Dict[str, Tuple[str, ...]]:
        """이 원본이 실제로 쓴 어휘 — 층 태그·처분·동사·병립 속성·이행 사유."""
        tags = sorted({one.stage_tag for v in self._revisions.values() for one in v if one.stage_tag})
        dispositions = sorted({one.disposition for v in self._revisions.values() for one in v if one.disposition})
        verbs = sorted({one.verb for v in self._revisions.values() for one in v})
        attrs = sorted({one.attr for one in self._parallels})
        causes = sorted({one.cause for one in self._migrations})
        return {
            "stage_tags": tuple(tags),
            "dispositions": tuple(dispositions),
            "verbs": tuple(verbs),
            "parallel_attrs": tuple(attrs),
            "migration_causes": tuple(causes),
        }

    def event_end(self) -> Dict[str, int]:
        births = [one.birth for v in self._revisions.values() for one in v]
        return {
            "birth": max(births, default=0),
            "migration_seq": max((one.seq for one in self._migrations), default=0),
            "citation_seq": max((one.seq for one in self._citations), default=0),
            "parallel_seq": max((one.seq for one in self._parallels), default=0),
            "reservation_seq": max((int(one["seq"]) for one in self._reservation_rows), default=0),
        }

    # ------------------------------------------------------------ 검사

    def faults(self, nodes: Optional[Iterable[int]] = None) -> Tuple[HistoryFault, ...]:
        """*nodes*(없으면 전량)의 이력이 지원되는 꼴인가 — 결함 전량을 위치와 함께."""
        wanted: FrozenSet[int] = frozenset(nodes) if nodes is not None else frozenset(self.nodes())
        found: List[HistoryFault] = []
        for no in sorted(wanted):
            revisions = self._revisions.get(no, ())
            if not revisions:
                found.append(HistoryFault(FAULT_ENDPOINT_ABSENT, no, "no revision"))
                continue
            for expected, one in enumerate(revisions, start=1):
                if one.ordinal != expected:
                    found.append(HistoryFault(FAULT_ORDINAL_GAP, no, f"revision {one.ordinal} follows {expected - 1}"))
                    break
                if one.verb not in REVISION_VERBS:
                    found.append(HistoryFault(FAULT_VERB_UNKNOWN, no, f"revision {one.ordinal} verb {one.verb!r}"))
            if no != ROOT_ITEM_NO and no not in self._derivations:
                found.append(HistoryFault(FAULT_DERIVATION_ABSENT, no, "no derivation row"))
        for citation in self._citations:
            if citation.from_no not in wanted:
                continue
            target = self._revisions.get(citation.to_no)
            if target is not None and citation.target_ordinal > len(target):
                found.append(
                    HistoryFault(
                        FAULT_CITED_ORDINAL_BEYOND,
                        citation.from_no,
                        f"cites {citation.to_no} at revision {citation.target_ordinal} of {len(target)}",
                    )
                )
        for parallel in self._parallels:
            if parallel.from_no in wanted and parallel.attr not in PARALLEL_ATTRIBUTES:
                found.append(HistoryFault(FAULT_PARALLEL_ATTR_UNKNOWN, parallel.from_no, f"attr {parallel.attr!r}"))
        for no in sorted(wanted):
            if self._cycles_to_itself(no):
                found.append(HistoryFault(FAULT_PARENT_CYCLE, no, "current-parent chain returns to the node"))
        return tuple(found)

    def _cycles_to_itself(self, item_no: int) -> bool:
        seen = set()
        cursor: Optional[int] = item_no
        while cursor is not None and cursor != ROOT_ITEM_NO:
            if cursor in seen:
                return True
            seen.add(cursor)
            pair = self._derivations.get(cursor)
            cursor = None if pair is None else pair.current_parent
        return False
