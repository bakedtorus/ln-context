"""SourceRegistry — 복구 원본의 **등록부**.

원본은 경로가 아니라 **출처 식별자**로 산다. 최초 등록에서 ``source_id`` 를 발급해
그 원본의 보관물을 이 저장소 옆(``.ln_context/recovery/sources/<이름>/``)에 복사해
두고, 같은 이름으로 다시 등록되는 스냅샷은 앞 스냅샷과의 **연속성**을 검증한 뒤에만
같은 출처로 받는다 — 앞 스냅샷의 모든 (항목, 판)이 같은 digest 로 남아 있어야
한다. 연속성이 깨진 복사본은 다른 출처다(같은 숫자를 다른 내용에 매기는 두 저장소를
한 출처로 접으면 대응표가 거짓이 된다).

★**소유자의 도구가 놓는 자리다**: 원격 요청자는 이 등록부에 쓰지 못한다. 등록은
콘솔 명령(:mod:`~lncontext.recovery.cli`)이고, MCP 표면은 등록된 이름만 부른다
(설계 «원격 요청자가 임의 로컬 DB 경로를 열게 하지 않는다»).

등록 기록(``source.json``)은 source_id · 이름 · 스냅샷 digest 와 그 앞의 digest 들 ·
등록한 자리 · 표 형태 · 어휘 · 사건열 끝을 싣는다(설계 «recovery
manifest»).
"""

from __future__ import annotations

import json
import logging
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from lncontext.recovery.source_snapshot import SourceSnapshot
from lnportableio.text_file import read_text, write_text

logger = logging.getLogger(__name__)

RECOVERY_DIRECTORY_NAME = "recovery"
SOURCES_DIRECTORY_NAME = "sources"
ARCHIVE_DIRECTORY_NAME = "archive"
RECORD_NAME = "source.json"
RECORD_VERSION = 1


class SourceContinuityBroken(Exception):
    """같은 이름으로 온 스냅샷이 앞 스냅샷의 이력을 담고 있지 않다."""


class SourceUnknown(Exception):
    """그 이름의 출처가 등록돼 있지 않다."""


@dataclass(frozen=True)
class SourceRecord:
    """등록된 출처 하나의 자기 기술."""

    source_id: str
    name: str
    snapshot_digest: str
    registered_from: str
    table_columns: Dict[str, Tuple[str, ...]]
    vocabulary: Dict[str, Tuple[str, ...]]
    event_end: Dict[str, int]
    previous_digests: Tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "record_version": RECORD_VERSION,
            "source_id": self.source_id,
            "name": self.name,
            "snapshot_digest": self.snapshot_digest,
            "previous_digests": list(self.previous_digests),
            "registered_from": self.registered_from,
            "table_columns": {k: list(v) for k, v in self.table_columns.items()},
            "vocabulary": {k: list(v) for k, v in self.vocabulary.items()},
            "event_end": dict(self.event_end),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "SourceRecord":
        return cls(
            source_id=str(raw["source_id"]),
            name=str(raw["name"]),
            snapshot_digest=str(raw["snapshot_digest"]),
            registered_from=str(raw["registered_from"]),
            table_columns={k: tuple(v) for k, v in raw["table_columns"].items()},
            vocabulary={k: tuple(v) for k, v in raw["vocabulary"].items()},
            event_end={k: int(v) for k, v in raw["event_end"].items()},
            previous_digests=tuple(raw.get("previous_digests", ())),
        )


def recovery_root(store_directory: Path) -> Path:
    """저장소 디렉터리(``.ln_context``) → 복구 자료의 뿌리."""
    return Path(store_directory) / RECOVERY_DIRECTORY_NAME


class SourceRegistry:
    """출처 이름 → (기록, 보관물 사본). 디스크가 상태다."""

    def __init__(self, store_directory: Path) -> None:
        self._root = recovery_root(store_directory) / SOURCES_DIRECTORY_NAME

    def directory_of(self, name: str) -> Path:
        _require_plain_name(name)
        return self._root / name

    def names(self) -> Tuple[str, ...]:
        if not self._root.is_dir():
            return ()
        return tuple(sorted(p.name for p in self._root.iterdir() if (p / RECORD_NAME).is_file()))

    def record(self, name: str) -> SourceRecord:
        path = self.directory_of(name) / RECORD_NAME
        if not path.is_file():
            raise SourceUnknown(
                f"no recovery source named {name!r} is registered under {self._root}; "
                "register it with the recovery console command first"
            )
        return SourceRecord.from_dict(json.loads(read_text(path)))

    def snapshot(self, name: str) -> Tuple[SourceRecord, SourceSnapshot]:
        """등록된 출처의 기록과 그 보관물 스냅샷 — digest 가 기록과 다르면 loud."""
        record = self.record(name)
        snapshot = SourceSnapshot.load(self.directory_of(name) / ARCHIVE_DIRECTORY_NAME)
        if snapshot.digest() != record.snapshot_digest:
            raise RuntimeError(
                f"the archived copy of recovery source {name!r} no longer matches its "
                f"record (digest {snapshot.digest()[:12]} vs {record.snapshot_digest[:12]}); "
                "the copy was edited in place — register the source again from its export"
            )
        return record, snapshot

    def register(self, name: str, export_directory: Path) -> SourceRecord:
        """보관물 한 벌을 *name* 으로 등록한다 — 처음이면 발급, 아니면 연속성 검증."""
        _require_plain_name(name)
        incoming = SourceSnapshot.load(export_directory)
        target = self.directory_of(name)
        previous: Optional[SourceRecord] = None
        if (target / RECORD_NAME).is_file():
            previous = self.record(name)
            if previous.snapshot_digest == incoming.digest():
                logger.info("recovery source %s re-registered with the same snapshot", name)
                return previous
            older = SourceSnapshot.load(target / ARCHIVE_DIRECTORY_NAME)
            broken = _continuity_breaks(older, incoming)
            if broken:
                raise SourceContinuityBroken(
                    f"the snapshot offered for recovery source {name!r} does not carry the "
                    f"history already registered under that name — {len(broken)} revision(s) "
                    f"differ or vanished, first: {broken[0]}. A copy whose origin is not this "
                    "one is another source; register it under another name"
                )
        source_id = previous.source_id if previous else f"src-{uuid.uuid4().hex[:16]}"
        previous_digests = (
            (*previous.previous_digests, previous.snapshot_digest) if previous else ()
        )
        staged = self._root / f".{name}.incoming"
        if staged.exists():
            shutil.rmtree(staged)
        shutil.copytree(export_directory, staged / ARCHIVE_DIRECTORY_NAME)
        record = SourceRecord(
            source_id=source_id,
            name=name,
            snapshot_digest=incoming.digest(),
            registered_from=str(Path(export_directory).resolve()),
            table_columns=incoming.table_columns(),
            vocabulary=incoming.vocabulary(),
            event_end=incoming.event_end(),
            previous_digests=previous_digests,
        )
        write_text(staged / RECORD_NAME, json.dumps(record.as_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        if target.exists():
            shutil.rmtree(target)
        staged.rename(target)
        logger.info(
            "recovery source registered — %s as %s · %d nodes · digest %s%s",
            name,
            source_id,
            len(incoming.nodes()),
            incoming.digest()[:12],
            " (continues an earlier snapshot)" if previous else "",
        )
        return record


def _continuity_breaks(older: SourceSnapshot, newer: SourceSnapshot) -> List[str]:
    """앞 스냅샷의 모든 (항목, 판)이 새 스냅샷에 같은 digest 로 있는가 — 어긋난 것들."""
    broken: List[str] = []
    for no in older.nodes():
        newer_revisions = newer.revisions_of(no)
        for revision in older.revisions_of(no):
            if revision.ordinal > len(newer_revisions):
                broken.append(f"node {no} revision {revision.ordinal} vanished")
                continue
            counterpart = newer_revisions[revision.ordinal - 1]
            if counterpart.body_digest != revision.body_digest or counterpart.verb != revision.verb:
                broken.append(f"node {no} revision {revision.ordinal} differs")
    return broken


def _require_plain_name(name: str) -> None:
    if not name or name.startswith(".") or any(ch in name for ch in "/\\"):
        raise ValueError(
            f"recovery source name {name!r} is not a plain directory name"
        )
