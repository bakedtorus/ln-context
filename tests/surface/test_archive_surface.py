"""백업 문의 공개 계약 — 표면 열여섯 번째 (표면 = :mod:`lncontextservice.surface.
archive_surface` · 산출물의 형태는 :mod:`lncontext.archive` 가 진다).

과녁 여섯: 1) 부르면 **산출물이 실제로 서고** 응답의 행 수가 그 파일들과 맞는다
2) 두 번 불러도 **바이트가 같다**(결정론 — diff가 실제로 늘어난 것만 말한다)
3) 자리는 **고정 관례**이고 경로 인자는 아예 없다(선언 밖 키는 문장으로 거절)
4) 산출 자리에 못 쓰면 **loud** — 예외가 올라가고 wire에서는 ``fault`` 로 서며
   서버는 산다 5) 저장소에 **사건 0**(두 번 불러도 행 수가 그대로다) 6) **수명
   장부와 무관**하다(이 문을 지난 뒤에도 recall이 본문을 그대로 편다).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import CONCEPT, SurfaceStage

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.interface_text import (
    NOTICE_LEGACY_BACKUP_DIR_PRESENT,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
)
from lncontextservice.surface.archive_surface import (
    EXPORT_DIRECTORY_NAME,
    LEGACY_EXPORT_DIRECTORY_NAME,
    export_directory,
    legacy_export_directory,
)
from lncontextservice.surface.mcp_server import build_server


@pytest.fixture()
def repo(tmp_path: Path) -> Iterator[SurfaceStage]:
    """실 배선과 같은 자리 배치 — 저장소는 ``.ln_context/`` 안, 산출물은 그 위.

    무대의 기본 픽스처를 안 쓰는 이유가 이것이다: 산출 자리가 **저장소 디렉토리의
    부모**라, 저장소가 임시 폴더 바로 아래 있으면 산출물이 시험들의 공용 자리에
    떨어진다. 여기서는 프로젝트 하나를 통째로 흉내낸다.
    """
    built = SurfaceStage(
        str(tmp_path / "repo" / ".ln_context" / "store.sqlite3")
    )
    try:
        yield built
    finally:
        built.close()


def _exported_bytes(directory: Path) -> Dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}


def test_the_place_is_a_convention_not_an_argument(tmp_path: Path) -> None:
    """저장소 디렉토리의 **부모** 아래 — 저장소는 git 밖, 산출물은 git 안."""
    assert export_directory(
        str(tmp_path / "repo" / ".ln_context" / "store.sqlite3")
    ) == (tmp_path / "repo" / EXPORT_DIRECTORY_NAME)


def test_the_backup_directory_is_named_for_the_store(tmp_path: Path) -> None:
    """이름이 계약이다 — 문면·설치 안내·repo의 추적 대상이 이 한 값을 읽는다."""
    assert EXPORT_DIRECTORY_NAME == "ln_context_backup"
    assert export_directory(
        str(tmp_path / "repo" / ".ln_context" / "store.sqlite3")
    ).name == "ln_context_backup"
    # 옛 이름도 같은 자리에 산다 — 이관 걸음과 고지가 이 한 값을 읽는다.
    assert LEGACY_EXPORT_DIRECTORY_NAME == "db_export"
    assert legacy_export_directory(
        str(tmp_path / "repo" / ".ln_context" / "store.sqlite3")
    ) == (tmp_path / "repo" / "db_export")


def test_an_export_stands_up_files_that_match_the_answer(
    repo: SurfaceStage,
) -> None:
    """★부르면 산출물이 서고, 응답의 행 수가 그 파일들과 맞는다."""
    repo.number_of("백업 대상 컨셉", CONCEPT)

    answer = repo.assembly.archive().export({})

    assert answer["ok"], answer
    result = answer["result"]
    directory = Path(result["directory"])
    assert directory == repo.assembly.archive().directory()
    assert (directory / MANIFEST_NAME).is_file()
    # 표마다 파일 하나 — 응답이 말한 행 수가 그 파일의 줄 수다.
    for table, rows in result["rows"].items():
        lines = (directory / f"{table}.jsonl").read_text(
            encoding="utf-8"
        ).splitlines()
        assert len(lines) == rows, table
    assert result["total_rows"] == sum(result["rows"].values())
    # 세대 + 컨셉 + 설치가 심은 루트 한 줄.
    assert result["rows"]["item_revision"] == 3


def test_exporting_twice_gives_identical_bytes_and_lays_nothing(
    repo: SurfaceStage,
) -> None:
    """★결정론 — 그리고 이 문은 저장소에 아무것도 눕히지 않는다(사건 0)."""
    repo.number_of("결정론 컨셉", CONCEPT)
    first = repo.assembly.archive().export({})
    directory = Path(first["result"]["directory"])
    before = _exported_bytes(directory)

    second = repo.assembly.archive().export({})

    assert _exported_bytes(directory) == before
    # 두 번째가 첫 번째와 같은 행 수를 낸다 = 첫 부름이 저장소를 안 건드렸다.
    assert second["result"]["rows"] == first["result"]["rows"]
    # 명세에 시각이 없다 — 있으면 위의 «같은 바이트»가 성립할 수 없다.
    assert "at_time" not in json.loads(
        (directory / MANIFEST_NAME).read_text(encoding="utf-8")
    )


def test_there_is_no_path_argument(repo: SurfaceStage) -> None:
    """★경로를 실으면 조용히 무시되지 않고 거절된다 — 임의 쓰기 문이 아니다."""
    answer = repo.assembly.archive().export({"directory": str(Path(tempfile.gettempdir()) / "어디든")})

    assert answer["ok"] is False
    fault = answer["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "directory"
    assert fault["expected"] == [], "이 문은 인자를 하나도 안 받는다"
    assert not (Path(tempfile.gettempdir()) / "어디든").exists()


def test_the_ledger_is_not_touched(repo: SurfaceStage) -> None:
    """★수명 장부 무관 — 백업을 지난 뒤에도 recall은 본문을 그대로 편다."""
    item_no = repo.number_of("장부 밖 컨셉", CONCEPT)
    repo.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    assert repo.assembly.archive().export({})["ok"]
    answer = repo.read.retrieve_nodes({"query_text": "장부 밖 컨셉"})

    result = answer["result"]
    hit = next(one for one in result["similar_nodes"] if one["node_no"] == item_no)
    assert hit["body_text"], "본문이 그대로 펴진다"
    # 접힌 것이 없다 — concept 초안의 대면은 세대를 싣지 않고, 백업은 장부에
    # 아무것도 더하지 않았다(더했다면 방금 내보낸 항목이 여기 접혀 본문이 빠졌을 것이다).
    assert "already_shown_nos" not in result


def test_a_directory_under_the_previous_name_is_noticed(
    repo: SurfaceStage,
) -> None:
    """★옛 이름의 자리가 남아 있으면 침묵하지 않는다 — 갱신 안 되는 사본이다."""
    archive = repo.assembly.archive()
    legacy = archive.legacy_directory()
    assert legacy.name == LEGACY_EXPORT_DIRECTORY_NAME
    legacy.mkdir(parents=True)
    (legacy / "item_revision.jsonl").write_text("{}\n", encoding="utf-8")

    answer = archive.export({})

    assert answer["ok"], answer
    notice = next(
        one
        for one in answer["notices"]
        if one["kind_tag"] == NOTICE_LEGACY_BACKUP_DIR_PRESENT
    )
    assert notice["path"] == str(legacy)
    # 고지일 뿐이다 — 이 문은 옛 자리를 옮기지도 지우지도 않는다.
    assert (legacy / "item_revision.jsonl").is_file()


def test_without_the_previous_name_no_such_notice_is_carried(
    repo: SurfaceStage,
) -> None:
    """옛 자리가 없으면 그 고지도 없다 — 모든 응답에 붙는 상수가 아니다."""
    answer = repo.assembly.archive().export({})

    assert answer["ok"], answer
    kinds = [one["kind_tag"] for one in answer.get("notices", ())]
    assert NOTICE_LEGACY_BACKUP_DIR_PRESENT not in kinds


def test_a_place_that_cannot_be_written_is_loud(repo: SurfaceStage) -> None:
    """★산출 자리에 못 쓰면 조용한 성공이 없다 — 예외가 그대로 올라간다."""
    blocked = repo.assembly.archive().directory()
    blocked.parent.mkdir(parents=True, exist_ok=True)
    blocked.write_text("여기는 디렉토리가 아니다", encoding="utf-8")

    with pytest.raises(OSError):
        repo.assembly.archive().export({})


def test_a_blocked_place_becomes_a_fault_and_the_server_lives(
    repo: SurfaceStage,
) -> None:
    """wire에서는 그 실패가 ``fault`` 칸으로 서고 서버는 계속 답한다."""
    blocked = repo.assembly.archive().directory()
    blocked.parent.mkdir(parents=True, exist_ok=True)
    blocked.write_text("여기는 디렉토리가 아니다", encoding="utf-8")
    server = build_server(repo.assembly)

    answered = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "export_to_backup", "arguments": {}},
        }
    )

    assert answered is not None
    result: Any = answered["result"]
    assert result["isError"] is True
    payload = json.loads(result["content"][0]["text"])
    assert payload["fault"]["faults"][0]["code"] == REFUSAL_NOT_RECOVERABLE
    # 어느 문에서 난 사고인가는 봉투가 아니라 **사고 칸 안**이 답한다
    # 두 자리에 두면 그중 하나가 낡는다.
    assert payload["fault"]["tool"] == "export_to_backup"
    # 다른 문은 그대로 살아 있다.
    alive = server.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert alive is not None and alive["result"] == {}


def test_the_tool_declares_no_arguments(repo: SurfaceStage) -> None:
    """인자 0이 **선언으로** 광고된다 — 스키마에서도 선언 밖 키가 닫힌다."""
    answered = build_server(repo.assembly).handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
    )

    assert answered is not None
    tool = next(
        one
        for one in answered["result"]["tools"]
        if one["name"] == "export_to_backup"
    )
    assert tool["inputSchema"]["properties"] == {}
    assert tool["inputSchema"]["required"] == []
    assert tool["inputSchema"]["additionalProperties"] is False
    # 상수 안내는 응답이 아니라 여기 산다.
    assert f"git add {EXPORT_DIRECTORY_NAME}" in tool["description"]
    assert "lncontext.archive.cli import" in tool["description"]
