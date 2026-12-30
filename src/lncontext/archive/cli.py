"""보관의 콘솔 엔트리 — ``lncontext-archive``.

트리거는 수동이다 — 자동 훅은 코드만 고친 커밋에도 데이터 변경을 딸려 보내 diff를
흐린다.

★**내보내기는 표면에도 문이 있다**(:class:`~lncontextservice.surface.archive_surface.
ArchiveSurface` — 세션 안에서 부르는 자리). 이 엔트리가 여전히 있는 이유는 **되돌
리기가 여기에만 있기** 때문이다: 복원은 저장소를 통째로 채우는 일이라 세션 안의
한 번의 오호출과 같은 거리에 두지 않는다. 내보내기 쪽은 두 부름 길이 같은
:class:`~lncontext.archive.store_archive.StoreArchive` 한 벌을 지나므로 산출물의
형태가 갈리지 않는다.

    lncontext-archive export <저장소.sqlite3> <보관 디렉터리>
    lncontext-archive import <저장소.sqlite3> <보관 디렉터리>

되돌리기는 **빈 저장소**에만 붓는다(:class:`~lncontext.archive.store_archive.
StoreArchive`). 실수로 살아 있는 저장소를 지목하면 거절이 나가고 아무것도 바뀌지
않는다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional, Sequence, TextIO

from lncontext.archive.old_stage_names import OldBackupRefused
from lncontext.archive.store_archive import StoreArchive
from lncontext.body.domain_definition import load_domain_definition
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.schema import install_schema
from lncontext.body.stage_names_answer import StageNamesAnswerUnreadable, answer_beside
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store
from lncontext.store.store_qualification import DOMAIN_FILE_NAME

logger = logging.getLogger("lncontext.archive")

EXPORT = "export"
IMPORT = "import"


def usage_text() -> str:
    return (
        "lncontext-archive — moves the store to and from text that git "
        "can handle.\n"
        "\n"
        "  lncontext-archive export <store.sqlite3> <backup dir>\n"
        "      One JSONL per table plus a shape manifest. The store is\n"
        "      read only.\n"
        "\n"
        "  lncontext-archive import <store.sqlite3> <backup dir>\n"
        "      Pours the backup into an EMPTY store (shape check, row\n"
        "      count check). If the target is not empty it refuses and\n"
        "      changes nothing.\n"
        "\n"
        "The embedding cache is out of scope: it is a recomputable "
        "derivative and it grows.\n"
    )


def _old_table(database: Path) -> Optional[ProcessDefinition]:
    """저장소 옆의 옛 ``domain.json`` — 정의가 서기 전의 보관물을 부을 때만 읽힌다."""
    domain = database.parent / DOMAIN_FILE_NAME
    return load_domain_definition(str(domain)) if domain.is_file() else None


def main(
    argv: Optional[Sequence[str]] = None,
    sink: Optional[TextIO] = None,
) -> int:
    """엔트리 — 성공 0, 사용법 오류 2, 거절·실패는 예외 문면과 함께 1."""
    arguments = sys.argv[1:] if argv is None else list(argv)
    out = sink or sys.stdout
    if not arguments or arguments[0] in ("-h", "--help"):
        out.write(usage_text())
        return 0 if arguments else 2
    verb, rest = arguments[0], arguments[1:]
    if verb not in (EXPORT, IMPORT) or len(rest) != 2:
        out.write(
            f"unknown usage: {' '.join(arguments)}\n\n" + usage_text()
        )
        return 2
    logging.basicConfig(
        stream=sys.stderr,
        level="INFO",
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )
    database, directory = Path(rest[0]), Path(rest[1])
    # 이 명령은 저장소를 쓰므로 소유를 먼저 쥔다 — 다른 프로세스가 열어 둔 저장소면 바로 거절한다.
    try:
        hold = acquire_store(str(database))
    except StoreAlreadyOwnedError as owned:
        out.write(f"{verb} refused — {owned}\n")
        return 1
    try:
        return _run(verb, database, directory, out)
    finally:
        hold.release()


def _run(verb: str, database: Path, directory: Path, out: TextIO) -> int:
    """The verb on the store this process now owns."""
    connection = open_database(str(database))
    try:
        # 형태 정합 검사가 여기서도 돈다 — 낡은 저장소를 그대로 내보내면
        # 보관물이 «어떤 형태인지 모르는 텍스트»가 된다.
        install_schema(connection)
        archive = StoreArchive(connection)
        manifest = (
            archive.export_to(directory)
            if verb == EXPORT
            else archive.import_from(
                directory, lambda: _old_table(database), lambda: answer_beside(database.parent),
            )
        )
    except (OldBackupRefused, StageNamesAnswerUnreadable) as refused:
        out.write(f"{verb} refused — {refused}\n")
        return 1
    finally:
        connection.close()
    rows = manifest.total_rows()
    out.write(
        f"{verb} done — {len(manifest.tables)} tables · {rows} rows · "
        f"{database} <-> {directory}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
