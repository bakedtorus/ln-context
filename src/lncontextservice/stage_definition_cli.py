"""정의의 명령 — ``python3 -m lncontextservice.stage_definition_cli export|preview|apply``.

정본은 저장소의 정의이고 파일은 작업 사본이다. ``export`` 는 지금 판을 파일로 내고, ``preview`` 는 파일이 무엇을 바꾸는지와
확인값을 내며(새 stage 와 역할의 식별자를 파일에 채운다), ``apply`` 는 그 확인값으로 새 판을 쓴다. 저장소를 연 프로세스를 다시
띄우지 않는다.

사람에게 바뀌는 것을 보이고 동의를 받은 뒤에 적용한다. 명령은 그것을 검사하지 않는다.
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Protocol, Sequence, TextIO

from lncontext.body.body_assembly import attach_body_context
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, discover_store
from lncontextservice.stage_definition_names import MODULE, VERB_APPLY, VERB_EXPORT, VERB_PREVIEW
from lncontextservice.surface.stage_definition_doors import StageDefinitionDoors
from lncontextservice.surface.stage_definition_file import (
    DefinitionFileError,
    document_of_text,
    file_text,
    is_edited,
)
from lnportableio.replacing_file import DURABILITY_NONE, replace_text
from lnportableio.text_file import read_text

FILE_NAME = "stage_definition.json"


class Doors(Protocol):
    """이 명령이 부르는 세 문."""

    def export(self) -> Dict[str, Any]: ...

    def preview(self, document: Mapping[str, Any]) -> Dict[str, Any]: ...

    def apply(self, document: Mapping[str, Any], confirmation: str, applied_by: str) -> Dict[str, Any]: ...


DoorsOpener = Callable[[Path], Doors]


def opened_doors(store_directory: Path) -> Doors:
    """그 저장소의 문 — 저장소 파일을 직접 연다."""
    database = store_directory / "store.sqlite3"
    return StageDefinitionDoors(lambda: attach_body_context(str(database)), time.time)


def main(
    argv: Optional[Sequence[str]] = None, sink: Optional[TextIO] = None, doors_of: DoorsOpener = opened_doors,
) -> int:
    """엔트리 — 성공 0, 거절 1, 사용법 오류 2. 출력은 JSON 하나다."""
    logging.basicConfig(stream=sys.stderr, level="WARNING", format="%(asctime)s %(levelname)s %(name)s | %(message)s")
    given = _parser().parse_args(argv)
    out = sink or sys.stdout
    resolution = discover_store(Path(given.project))
    if resolution.directory is None:
        return _told(out, {"ok": False, "faults": [_fault("store_absent", resolution.statement())]})
    directory = Path(resolution.directory)
    path = Path(given.file) if given.file else directory / FILE_NAME
    try:
        doors = doors_of(directory)
        if given.verb == VERB_EXPORT:
            return _told(out, _exported(doors, path))
        document = document_of_text(read_text(path))
        if given.verb == VERB_PREVIEW:
            return _told(out, _previewed(doors, path, document))
        return _told(out, _applied(doors, path, document, given.confirm, given.by))
    except DefinitionFileError as wrong:
        return _told(out, {"ok": False, "file": str(path), "faults": wrong.faults})
    except OSError as unreadable:
        return _told(out, {"ok": False, "file": str(path), "faults": [_fault("file_unreadable", str(unreadable))]})
    except Exception as failed:  # noqa: BLE001 — 문에 닿지 못한 까닭을 값으로 내고 크게 끝낸다.
        logging.getLogger(MODULE).exception("the stage definition command did not reach the store")
        return _told(out, {"ok": False, "file": str(path), "faults": [_fault("store_not_reached", str(failed))]})


def _exported(doors: Doors, path: Path) -> Dict[str, Any]:
    if path.exists() and _edited(path):
        return {"ok": False, "file": str(path), "faults": [_fault(
            "file_edited", "the file here was edited since it was exported, so it is not overwritten; apply it, or move "
            "it away and export again",
        )]}
    answer = doors.export()
    if answer.get("ok"):
        _write(path, answer["document"])
    return {"ok": bool(answer.get("ok")), "file": str(path), **_without_document(answer)}


def _previewed(doors: Doors, path: Path, document: Mapping[str, Any]) -> Dict[str, Any]:
    answer = doors.preview(document)
    filled = answer.get("document")
    if isinstance(filled, dict) and filled != dict(document):
        _write(path, filled)  # 새 식별자가 채워졌다 — 확인값은 채운 파일의 것이다.
    return {"file": str(path), **_without_document(answer)}


def _applied(
    doors: Doors, path: Path, document: Mapping[str, Any], confirmation: str, applied_by: str,
) -> Dict[str, Any]:
    answer = doors.apply(document, confirmation, applied_by)
    if answer.get("ok"):
        _write(path, answer["document"])
    return {"file": str(path), **_without_document(answer)}


def _edited(path: Path) -> bool:
    """내보낸 뒤 고쳐진 파일인가 — 읽을 수 없는 파일도 덮지 않는다."""
    try:
        return is_edited(document_of_text(read_text(path)))
    except (DefinitionFileError, OSError):
        return True


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_text(path, file_text(document), durability=DURABILITY_NONE, mode=0o644)


def _without_document(answer: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in answer.items() if key != "document"}


def _told(out: TextIO, answer: Mapping[str, Any]) -> int:
    out.write(json.dumps(answer, ensure_ascii=False, indent=2) + "\n")
    return 0 if answer.get("ok") else 1


def _fault(kind: str, detail: str) -> Dict[str, Any]:
    return {"kind": kind, "names": [], "detail": detail}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=f"python3 -m {MODULE}",
        description="Export, preview and apply the stage definition of a project's ln-context store.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb, told in (
        (VERB_EXPORT, "write the definition that stands now to the file"),
        (VERB_PREVIEW, "say what the file changes and give the confirmation value"),
        (VERB_APPLY, "write the file as a new revision, when the confirmation value still holds"),
    ):
        one = verbs.add_parser(verb, help=told)
        one.add_argument("--project", default=".", help="the project directory (default: here)")
        one.add_argument("--file", default="", help=f"the working copy (default: {STORE_DIRECTORY_NAME}/{FILE_NAME})")
        if verb == VERB_APPLY:
            one.add_argument("--confirm", required=True, help="the confirmation value preview gave")
            one.add_argument("--by", default=getpass.getuser(), help="who applies it; kept in the revision")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["Doors", "FILE_NAME", "MODULE", "main", "opened_doors"]
