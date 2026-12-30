"""항목 좌표 포트의 실물 — **실 저장소가** 창의 물음 넷에 답하는가.

과녁: **현행은 사슬을 가까운 순으로**(자기 제외·루트에서 끝) · **판 수는
핀포인트가 싣는 그 수** · **물러남은 살아 있는 후계까지 따라가 그 사슬을 답한다**
· **삭제됨과 미상은 사슬도 판 수도 없다** · **저장소가 없거나 못 읽으면 부분
좌표가 아니라 «불가와 사유»** · **읽기가 저장소를 낳지 않는다** · **부류는
카탈로그가 정본이고 옛 이름만 기본 표가 받는다**.

★**가짜 저장소를 쓰지 않는다**: 이 층의 계약 절반이 «어느 조회가 무엇을
답하나»(현행 ⊥ 물러남 ⊥ 삭제됨의 갈림)이고, 그 갈림은 판 열과 간선의 실제
형태에 살아 있다. 무대는 쓰기 층 시험의 그것을 그대로 쓴다(``tests/body`` —
2스텝을 실제로 지나 세운 트리).
"""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import List, Tuple

import pytest
from write_stage import BEHAVIOUR, CONCEPT, STRUCTURE, WriteStage

from lncontext.body.companion import Companion
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.item_store import ItemStore
from lncontext.body.relocate_op import RelocateOp
from lncontext.body.pinpoint_view import PinpointView
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
)
from lncontext.store.store_qualification import (
    LOCAL_STORE_MARKER_NAME,
    marker_document_text,
)
from lncontext.verbatim.quotation_budget import QuotationBudget
from lncontext.window.item_coordinate_port import (
    ITEM_DELETED,
    ITEM_LIVING,
    ITEM_SUPERSEDED,
    ITEM_UNKNOWN,
    TOOL_ACCESS,
    TOOL_GENERAL,
    TOOL_SEARCH,
)
from lnhermes.item_coordinate_store_port import StoreItemCoordinatePort
from lnhermes.session_store import SessionStore, resolve_session_store


# ------------------------------------------------------------------ 무대 잔손


def _store(tmp_path: Path, marker_only: bool = False) -> SessionStore:
    """발견이 실제로 고르는 자리 하나 — 도구의 문과 **같은 해소**를 지난다.

    디렉터리만으로는 껍데기라 발견이 지나친다 — DB 파일을 두거나, *marker_only*
    면 «여기에 둔다»는 로컬 표식만 두어 DB 가 아직 없는 저장소를 세운다.
    """
    (tmp_path / STORE_DIRECTORY_NAME).mkdir(parents=True)
    if marker_only:
        (tmp_path / STORE_DIRECTORY_NAME / LOCAL_STORE_MARKER_NAME).write_text(
            marker_document_text(), encoding="utf-8"
        )
    else:
        (tmp_path / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    found = resolve_session_store(str(tmp_path))
    assert found.found(), found.statement()
    return found


def _stage(store: SessionStore) -> WriteStage:
    """그 자리에 실 스키마를 세우고 2스텝을 지날 수 있는 무대."""
    database_path, _cache = store.paths()
    return WriteStage(database_path)


def _port(tmp_path: Path) -> Tuple[WriteStage, StoreItemCoordinatePort]:
    store = _store(tmp_path)
    return _stage(store), StoreItemCoordinatePort(store)


def _knot(stage: WriteStage, prefix: str = "근거길") -> int:
    """근거 매듭 하나 — 대상과 **다른 가지**에(대상의 잎을 안 깨게)."""
    elsewhere = stage.plant(f"{prefix} 컨셉", CONCEPT)
    return stage.knot_under(elsewhere, prefix=prefix)


def _pinpoint_revision(stage: WriteStage, item_no: int) -> int:
    """핀포인트가 그 번호에 싣는 판 수 — 비교의 상대편은 **실 창구**다."""
    view = PinpointView(
        stage.ctx,
        Companion(
            stage.ctx, citation_cap=3, levels=ReliabilityLevels(stage.ctx)
        ),
        bundle_cap=9,
    )
    report = view.build([item_no], QuotationBudget(per_quote=4_000,
                                                   total=40_000))
    entry = report.entries[0]
    assert entry.companion is not None and entry.companion.state is not None
    return entry.companion.state.revision_count


# ------------------------------------------------------------------ 현행


def test_현행_번호는_사슬을_가까운_순으로_답한다(tmp_path: Path) -> None:
    """자기 자신은 사슬에 없고, 사슬은 프로젝트 루트에서 끝난다."""
    stage, port = _port(tmp_path)
    generation = stage.generation()
    concept = stage.plant("concept", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)

    answer = port.coordinates([design])

    assert answer.available is True
    coordinate = answer.coordinate(design)
    assert coordinate is not None
    assert coordinate.status == ITEM_LIVING
    assert coordinate.chain == (concept, generation, ROOT_ITEM_NO)
    assert coordinate.walk() == (design, concept, generation, ROOT_ITEM_NO)


def test_판_수는_핀포인트가_싣는_그_수다(tmp_path: Path) -> None:
    """두 수가 다른 조회에서 나오면 «옛 판»의 비교가 조용히 거짓말한다.

    판을 하나 더 눕히는 길은 **재분류**다 — 정정의 문이 내려온 뒤
    내용을 안 바꾸고 판을 세우는 문은 이것 하나다.
    """
    stage, port = _port(tmp_path)
    concept = stage.plant("concept", CONCEPT)
    host = stage.plant("설계 둘", STRUCTURE, concept)
    design = stage.plant("설계", STRUCTURE, concept, body="처음 본문")
    RelocateOp(
        item_no=design,
        current_body="처음 본문",
        new_parent_ref=host,
        now=stage.tick(),
        actor="시험",
        new_stage_tag=BEHAVIOUR,
        reason="설계가 아니라 그 아래 동작이었다",
    ).apply(stage.ctx)

    coordinate = port.coordinates([design]).coordinate(design)

    assert coordinate is not None
    assert coordinate.revision_count == 2
    assert coordinate.revision_count == _pinpoint_revision(stage, design)


# ------------------------------------------------------------------ 물러남


def test_물러난_번호는_살아_있는_후계까지_따라간다(tmp_path: Path) -> None:
    """가에서 나로, 나에서 다로 물러난 창에서 가의 자리에 선 것은 **다**다."""
    stage, port = _port(tmp_path)
    generation = stage.generation()
    # 근거는 후계보다 먼저 선다.
    first_reason = _knot(stage, "첫 근거")
    second_reason = _knot(stage, "둘째 근거")
    concept = stage.plant("concept", CONCEPT)
    first = stage.plant("설계 가", STRUCTURE, concept, body="가의 본문")
    second = stage.plant("설계 나", STRUCTURE, concept, body="나의 본문")
    third = stage.plant("설계 다", STRUCTURE, concept, body="다의 본문")
    SupersedeWithExistingOp(
        target_no=first,
        successor_no=second,
        target_current_body="가의 본문",
        successor_current_body="나의 본문",
        knot_no=first_reason,
        corpus=stage.corpus,
        now=stage.tick(),
        actor="시험",
    ).apply(stage.ctx)
    SupersedeWithExistingOp(
        target_no=second,
        successor_no=third,
        target_current_body="나의 본문",
        successor_current_body="다의 본문",
        knot_no=second_reason,
        corpus=stage.corpus,
        now=stage.tick(),
        actor="시험",
    ).apply(stage.ctx)

    answer = port.coordinates([first, third])

    withdrawn = answer.coordinate(first)
    assert withdrawn is not None
    assert withdrawn.status == ITEM_SUPERSEDED
    assert withdrawn.successor == third
    assert withdrawn.chain == (concept, generation, ROOT_ITEM_NO)
    # 물러난 번호의 걸음은 **후계에서** 시작한다 — 제 자리는 계층에 없다.
    assert withdrawn.walk() == (third, concept, generation, ROOT_ITEM_NO)
    living = answer.coordinate(third)
    assert living is not None and living.status == ITEM_LIVING


# --------------------------------------------------------- 삭제됨·미상


def test_삭제된_번호는_삭제됨이고_사슬도_판_수도_없다(tmp_path: Path) -> None:
    """삭제 판을 손으로 눕히는 이유: 지금 삭제의 문이 없다.

    삭제의 문은 내려왔고 삭제 판을 눕히는 문은 지금 없다. 그래도
    저장 형태에는 삭제 판이 서 있을 수 있으므로(앞 세대의 저장소·앞으로 설 문),
    좌표가 그 자리를 어떻게 답하는지는 여전히 계약이다.
    """
    stage, port = _port(tmp_path)
    concept = stage.plant("concept", CONCEPT, body="본문")
    stage.ctx.items().append_revision(
        birth=stage.ctx.birth_issuer().issue(),
        item_no=concept,
        verb="delete",
        gist="",
        body="",
        body_digest=ItemStore.digest_of("본문"),
        captured_at=stage.tick(),
        knot_ref=None,
    )
    stage.ctx.commit()

    coordinate = port.coordinates([concept]).coordinate(concept)

    assert coordinate is not None
    assert coordinate.status == ITEM_DELETED
    assert coordinate.chain == ()
    assert coordinate.revision_count is None
    assert coordinate.resolvable() is False


def test_발급된_적_없는_번호는_미상이다(tmp_path: Path) -> None:
    stage, port = _port(tmp_path)
    stage.plant("concept", CONCEPT)

    coordinate = port.coordinates([9_999]).coordinate(9_999)

    assert coordinate is not None
    assert coordinate.status == ITEM_UNKNOWN
    assert coordinate.chain == ()
    assert coordinate.revision_count is None


# ------------------------------------------------------------------ 불가


def test_저장소_파일이_없으면_불가로_답하고_파일을_안_낳는다(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """읽기가 빈 저장소를 낳으면 그 빈 저장소가 다음 세션의 «있음»이 된다."""
    store = _store(tmp_path, marker_only=True)
    port = StoreItemCoordinatePort(store)
    database_path, _cache = store.paths()

    with caplog.at_level(logging.WARNING):
        answer = port.coordinates([1, 2])

    assert answer.available is False
    assert database_path in answer.reason
    assert answer.found == {}
    assert answer.coordinate(1) is None
    assert not Path(database_path).exists()
    assert any(
        "node coordinate port — unavailable" in one
        for one in caplog.messages
    )


def test_못_읽으면_한_번호도_안_준다(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """부분 좌표 금지 — 간선 표가 사라져도 «현행 하나만» 답하지 않는다."""
    stage, port = _port(tmp_path)
    concept = stage.plant("concept", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    assert port.coordinates([design]).available is True
    connection = open_database(str(tmp_path / STORE_DIRECTORY_NAME
                                   / STORE_FILE_NAME))
    connection.execute("DROP TABLE derivation")
    connection.commit()
    connection.close()

    with caplog.at_level(logging.ERROR):
        answer = port.coordinates([design, concept])

    assert answer.available is False
    assert answer.found == {}
    assert "derivation" in answer.reason
    assert any(
        "node coordinate port — unavailable" in one
        for one in caplog.messages
    )


def test_빈_묶음은_묻지_않고_빈_답이다(tmp_path: Path) -> None:
    """물어볼 번호가 없는 압축은 저장소를 열 이유가 없다(파일이 없어도 가능)."""
    port = StoreItemCoordinatePort(_store(tmp_path))

    answer = port.coordinates([])

    assert answer.available is True
    assert answer.found == {}


# ------------------------------------------------------------------ 부류


def test_부류의_정본은_카탈로그이고_옛_이름은_기본_표가_받는다(
    tmp_path: Path,
) -> None:
    """저장소가 아직 없어도 답한다 — 부류는 창 안의 사실만으로 성립한다."""
    port = StoreItemCoordinatePort(_store(tmp_path))

    # 지금 열려 있는 문 — 카탈로그의 부류 열이 답한다.
    assert port.classify_tool("get_nodes") == TOOL_ACCESS
    assert port.classify_tool("modify_and_commit_draft") == TOOL_ACCESS
    assert port.classify_tool("commit_draft_as_verdict") == TOOL_ACCESS
    assert port.classify_tool("move_subtree_if_none_resolved") == TOOL_ACCESS
    assert port.classify_tool("move_leaf_to_other_stage") == TOOL_ACCESS
    assert port.classify_tool("delete_leaf") == TOOL_ACCESS
    assert port.classify_tool("retrieve_nodes") == TOOL_SEARCH
    assert port.classify_tool("create_draft") == TOOL_SEARCH
    assert port.classify_tool("get_unresolved_leaves") == TOOL_SEARCH
    assert port.classify_tool("export_to_backup") == TOOL_GENERAL
    assert port.classify_tool("discard_draft") == TOOL_GENERAL
    # 카탈로그에 없는 **옛 이름** — 창에 아직 남아 있는 결과들이 이 이름을
    # 나르므로 창 패키지의 기본 표가 그 부류를 계속 안다.
    assert port.classify_tool("pinpoint") == TOOL_ACCESS
    assert port.classify_tool("register_edited_item") == TOOL_ACCESS
    assert port.classify_tool("register_item") == TOOL_ACCESS
    assert port.classify_tool("relocate_item") == TOOL_ACCESS
    assert port.classify_tool("delete_item") == TOOL_ACCESS
    assert port.classify_tool("recall") == TOOL_SEARCH
    assert port.classify_tool("reserve_item") == TOOL_SEARCH
    assert port.classify_tool("cancel_reservation") == TOOL_GENERAL
    assert port.classify_tool("export_backup") == TOOL_GENERAL
    # 표 밖은 일반이다(호스트의 다른 도구들이 전부 여기 든다).
    assert port.classify_tool("bash") == TOOL_GENERAL


# ------------------------------------------------------------------ 사본


def test_사본은_같은_저장소를_본다(tmp_path: Path) -> None:
    """엔진이 에이전트마다 deepcopy 되므로 포트가 그 복제를 통과해야 한다."""
    stage, port = _port(tmp_path)
    concept = stage.plant("concept", CONCEPT)

    twin = copy.deepcopy(port)

    assert twin.database_path() == port.database_path()
    coordinate = twin.coordinates([concept]).coordinate(concept)
    assert coordinate is not None and coordinate.status == ITEM_LIVING


def test_같은_포트를_거듭_물어도_답이_같다(tmp_path: Path) -> None:
    """연결을 호출마다 열고 닫는다 — 두 번째 물음이 첫 물음에 안 걸린다."""
    stage, port = _port(tmp_path)
    concept = stage.plant("concept", CONCEPT)
    seen: List[str] = []

    for _round in range(5):
        coordinate = port.coordinates([concept]).coordinate(concept)
        assert coordinate is not None
        seen.append(coordinate.status)

    assert seen == [ITEM_LIVING] * 5
    # 라이터 쪽 연결도 그대로 산다 — 읽기가 저장소를 잠그고 나가지 않는다.
    assert stage.ctx.projection().current_of(concept) is not None
