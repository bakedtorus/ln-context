"""복구 병합의 콘솔 엔트리 — ``python3 -m lncontext.recovery.cli``.

원본을 **이 저장소 옆에 등록하는 일**은 저장소 소유자의 것이다. MCP 표면은 등록된
이름만 부르고(:mod:`~lncontextservice.surface.recovery_surface`), 원격 요청자가 임의 로컬
경로를 열 길은 없다. 그래서 등록은 여기, 콘솔에만 있다.

    python3 -m lncontext.recovery.cli add-source <target store> <name> <source>
    python3 -m lncontext.recovery.cli list-sources <target store>

``<target store>`` 는 기록을 **받을** 저장소의 디렉터리(``.ln_context``)이거나 그
안의 sqlite 파일이다. ``<source>`` 는 원본 저장소의 내보내기 디렉터리(``export_to_
backup`` 이나 ``lncontext-archive export`` 의 산출물)이거나 원본 sqlite 파일이다 —
파일이면 여기서 읽기 전용으로 내보내 그 산출물을 등록한다. 같은 이름으로 다시
등록하면 앞 스냅샷과의 연속성이 검증되고, 깨지면 거절한다.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence, TextIO, Tuple

from lncontext.archive.store_archive import StoreArchive
from lncontext.body.schema import StageDefinitionAbsent, expected_shape, install_schema
from lncontext.recovery.source_registry import (
    SourceContinuityBroken,
    SourceRegistry,
)
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, STORE_FILE_NAME
from lncontext.store.store_qualification import QUALIFICATION_LOCAL, qualify_store_directory
from lnportableio.sqlite_read_only import read_read_only

logger = logging.getLogger("lncontext.recovery")

ADD_SOURCE = "add-source"
LIST_SOURCES = "list-sources"


def usage_text() -> str:
    return (
        "lncontext recovery — names the stores whose records this store may "
        "bring in.\n"
        "\n"
        f"  python3 -m lncontext.recovery.cli {ADD_SOURCE} <target store> <name> "
        "<source>\n"
        "      <target store>: the receiving store's directory (.ln_context) or "
        "its\n"
        "      sqlite file. <source>: an export directory of the source store "
        "or its\n"
        "      sqlite file (read only; exported here). The same name again "
        "must\n"
        "      continue the earlier snapshot, otherwise it is refused.\n"
        "\n"
        f"  python3 -m lncontext.recovery.cli {LIST_SOURCES} <target store>\n"
        "      The names added so far, with their stable source ids.\n"
        "\n"
        "Planning, reviewing and applying a recovery are ln-context tools of "
        "the\n"
        "receiving store (plan_recovery_merge and the others), not console "
        "commands.\n"
    )


def main(
    argv: Optional[Sequence[str]] = None,
    sink: Optional[TextIO] = None,
) -> int:
    """엔트리 — 성공 0, 사용법 오류 2, 거절·실패는 문면과 함께 1."""
    arguments = sys.argv[1:] if argv is None else list(argv)
    out = sink or sys.stdout
    if not arguments or arguments[0] in ("-h", "--help"):
        out.write(usage_text())
        return 0 if arguments else 2
    verb, rest = arguments[0], arguments[1:]
    logging.basicConfig(
        stream=sys.stderr,
        level="INFO",
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )
    if verb == LIST_SOURCES and len(rest) == 1:
        registry = SourceRegistry(_store_directory(Path(rest[0])))
        names = registry.names()
        if not names:
            out.write("no recovery sources added yet\n")
            return 0
        for name in names:
            record = registry.record(name)
            out.write(f"{name}\t{record.source_id}\t{record.snapshot_digest[:12]}\n")
        return 0
    if verb == ADD_SOURCE and len(rest) == 3:
        target, name, source = Path(rest[0]), rest[1], Path(rest[2])
        registry = SourceRegistry(_store_directory(target))
        try:
            with tempfile.TemporaryDirectory() as scratch:
                export = _export_directory(source, Path(scratch))
                record = registry.register(name, export)
        except SourceContinuityBroken as broken:
            out.write(f"refused — {broken}\n")
            return 1
        except StageDefinitionAbsent:
            out.write(
                f"failed — {source} was written before stages had a definition. Open it once in its own project with "
                "the current version (python3 -m lninstaller project), or add a backup export of it: the export's "
                "stage names are then answered when the merge is planned\n"
            )
            return 1
        except (FileNotFoundError, ValueError, sqlite3.Error) as failure:
            out.write(f"failed — {failure}\n")
            return 1
        out.write(
            f"added — {name} as {record.source_id} · digest "
            f"{record.snapshot_digest[:12]} · nodes up to {record.event_end}\n"
        )
        return 0
    out.write(f"unknown usage: {' '.join(arguments)}\n\n" + usage_text())
    return 2


def _store_directory(given: Path) -> Path:
    """``.ln_context`` 디렉터리 · 그 안의 sqlite 파일 · 프로젝트 뿌리 — 셋 다 받는다.

    ``.ln_context`` 가 redirect file 이면 sqlite 파일로 보지 않고 자격 판정이 따라간 대상을 연다.
    """
    resolved = given.resolve()
    for site in (resolved, resolved / STORE_DIRECTORY_NAME):
        if site.name == STORE_DIRECTORY_NAME and site.is_file():
            return _redirect_target(site)
    if resolved.is_file():
        return resolved.parent
    if resolved.name == STORE_DIRECTORY_NAME and resolved.is_dir():
        return resolved
    inside = resolved / STORE_DIRECTORY_NAME
    if inside.is_dir():
        return inside
    raise FileNotFoundError(f"no {STORE_DIRECTORY_NAME} store at {given}")


def _redirect_target(site: Path) -> Path:
    """redirect file *site* 가 가리키는 로컬 저장소 디렉터리 — 따라가지 못하면 그 사유로 올린다."""
    reached = qualify_store_directory(site)
    if reached.kind != QUALIFICATION_LOCAL:
        raise FileNotFoundError(f"no local {STORE_DIRECTORY_NAME} store through {site}: {reached.statement()}")
    return reached.directory.resolve()


def _export_directory(source: Path, scratch: Path) -> Path:
    """원본이 디렉터리면 그대로, sqlite 파일이면 읽기 전용으로 내보낸 산출물의 자리.

    옛 코드가 쓴 저장소에는 복구 표 둘이 없다 — 그때는 원본을 건드리지 않고 사본을
    떠 형태를 올린 뒤 내보낸다. «어느 표가 없는가»는 sqlite_master 로 먼저 본다:
    없는 표의 PRAGMA 는 빈 답이라 내보내기가 «PK 없음»으로 죽고, 그 죽음은 형태의
    병이 아니라 옛 형태의 정상이다.
    """
    if source.is_dir():
        return source
    if not source.is_file():
        raise FileNotFoundError(f"no source export or store at {source}")
    # The one read-only rule: a closed source gets no -wal or -shm beside it, and a source its owner
    # writes while it is read is read again into a fresh place.
    attempts = iter(range(1, 1_000))

    def read(connection: sqlite3.Connection) -> Tuple[Path, Optional[Path], Sequence[str]]:
        attempt = next(attempts)
        present = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        missing = sorted(set(expected_shape()) - present)
        exported = scratch / f"export-{attempt}"
        if not missing:
            StoreArchive(connection).export_to(exported)
            return exported, None, missing
        copy = scratch / f"{attempt}-{STORE_FILE_NAME}"
        duplicate = sqlite3.connect(str(copy))
        try:
            connection.backup(duplicate)
        finally:
            duplicate.close()
        return exported, copy, missing

    exported, copy, missing = read_read_only(source.resolve(), read)
    if copy is None:
        return exported
    logger.info(
        "source store predates the current shape (no %s); exporting an upgraded copy",
        " · ".join(missing),
    )
    duplicate = sqlite3.connect(str(copy))
    try:
        install_schema(duplicate)
        StoreArchive(duplicate).export_to(exported)
    finally:
        duplicate.close()
    return exported


if __name__ == "__main__":
    raise SystemExit(main())
