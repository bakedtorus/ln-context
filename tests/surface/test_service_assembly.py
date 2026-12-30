"""조립과 표면 예산 — **값의 소유자가 한 자리**라는 것이 이 시험의 전부다.

예산 아홉은 모듈 상수로 서고, 값을 안 주면 그 상수가 선다. 상수는 근거와
«미측정» 표식을 달고 있으므로 조용한 기본값이 아니다 — 어디서 온 숫자인지 값
옆이 답한다. 뜻 없는 값(음수·«무제한»으로 읽힐 0)은 여전히 loud로 거절한다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from surface_stage import CONCEPT, SurfaceStage, forget_index, stage_settings

from lncontext.body.corpus_assembly import build_ollama_embedder
from lncontextservice.confrontation_policy import ConfrontationPolicy
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontextservice.surface.surface_settings import (
    CARD_TOTAL_CHARS,
    EXPIRY_WINDOW_SECONDS,
    GRAPH_NODE_BUDGET,
    MAP_TOTAL_CHARS,
    PINPOINT_BUNDLE_CAP,
    QUOTE_TOTAL_CHARS,
    TODO_MAP_MAX_CHARS,
    TREE_NODE_BUDGET,
    SurfaceSettings,
)


def test_settings_stand_on_the_module_constants_when_nothing_is_given() -> None:
    """값을 안 주면 모듈 상수가 선다 — 그 상수가 값의 소유자다."""
    settings = SurfaceSettings()

    assert settings.expiry_window() == EXPIRY_WINDOW_SECONDS
    assert settings.pinpoint_bundle_cap() == PINPOINT_BUNDLE_CAP
    assert settings.card_total() == CARD_TOTAL_CHARS
    assert settings.map_total() == MAP_TOTAL_CHARS
    assert settings.tree_node_budget() == TREE_NODE_BUDGET
    assert settings.graph_node_budget() == GRAPH_NODE_BUDGET
    assert settings.todo_map_max_chars() == TODO_MAP_MAX_CHARS
    # 예산 객체는 잔액만 내보이므로 한 건의 허용치로 두 값을 함께 본다.
    # node당 인용 상한은 상수가 아니라 본문 상한이다 — 설정이 없으면 900.
    assert settings.body_max_chars() == BODY_MAX_CHARS_DEFAULT
    assert settings.quote_per_hit() == BODY_MAX_CHARS_DEFAULT
    assert settings.budget().allowance() == min(
        BODY_MAX_CHARS_DEFAULT, QUOTE_TOTAL_CHARS
    )


def test_a_given_value_overrides_the_constant_for_that_one_place() -> None:
    """준 값이 그 자리만 덮는다 — 나머지는 상수 그대로다."""
    settings = SurfaceSettings(card_total=17)

    assert settings.card_total() == 17
    assert settings.map_total() == MAP_TOTAL_CHARS


def test_the_two_stages_read_the_same_constants() -> None:
    """MCP 서버와 hermes가 같은 예산으로 답한다 — 값이 두 벌이 아니다."""
    from lnhermes.surface_registry import surface_settings as hermes_settings

    from lncontextservice.surface.server_environment import settings_from_environment

    server = settings_from_environment()
    hermes = hermes_settings()

    assert server.expiry_window() == hermes.expiry_window()
    assert server.todo_map_max_chars() == hermes.todo_map_max_chars()
    assert server.budget().allowance() == hermes.budget().allowance()


def test_the_injected_map_and_the_tool_map_cut_at_the_same_place() -> None:
    """훅의 지도 예산이 표면의 그 값이다 — 사본을 두지 않는다."""
    from lncontextservice.hooks.warm_supply import OPEN_WORK_MAX_CHARS

    assert OPEN_WORK_MAX_CHARS == TODO_MAP_MAX_CHARS


def test_settings_refuse_a_zero_placeholder() -> None:
    """0·음수를 «무제한»으로 읽는 관습을 만들지 않는다."""
    with pytest.raises(ValueError) as raised:
        stage_settings(quote_total=0)
    assert "quote_total" in str(raised.value)


def test_the_card_total_reads_zero_as_a_layer_that_is_absent() -> None:
    """0은 «무제한»이 아니라 **층 부재**라 뜻이 있다."""
    assert stage_settings(card_total=0).card_total() == 0
    assert stage_settings(card_total=1_500).card_total() == 1_500


def test_the_card_total_still_refuses_a_negative_placeholder() -> None:
    """음수는 읽을 뜻이 없다 — 0과 달리 여기서 올린다."""
    with pytest.raises(ValueError) as raised:
        stage_settings(card_total=-1)
    assert "card_total" in str(raised.value)


def test_the_confrontation_breadth_defaults_are_the_decided_values() -> None:
    """초안 대면의 유사도 칸 기본값 — 결정 0.7 이상 상위 10개, 최소 없음."""
    breadth = ConfrontationPolicy().breadth()
    assert breadth.cap_count() == 10
    assert breadth.clears(0.7)
    assert not breadth.clears(0.69)


def test_a_memory_store_is_refused_loudly(tmp_path: Path) -> None:
    """연결이 둘이라 «:memory:» 는 서로 다른 두 저장소가 된다."""
    with pytest.raises(ValueError) as raised:
        ServiceAssembly.open(
            database_path=":memory:",
            cache_path=str(tmp_path / "cache"),
            settings=stage_settings(),
        )
    assert "two separate stores" in str(raised.value)


def test_the_real_embedder_refuses_to_stand_without_a_host(
    tmp_path: Path,
) -> None:
    """임베더를 안 주면 접속처가 있어야 한다 — 주소를 지어내지 않는다.

    지어낸 주소는 어느 설정 파일에도 안 나타나고, «어디의 ollama에 붙어 있나»를
    코드로만 답하게 된다. 임베더를 주입하는 자리(시험·probe)는 이 인자가 필요
    없으므로 이 갈림은 실 배선에만 걸린다.
    """
    with pytest.raises(ValueError) as raised:
        ServiceAssembly.open(
            database_path=str(tmp_path / "vault.sqlite3"),
            cache_path=str(tmp_path / "cache"),
            settings=stage_settings(),
        )
    assert "embed_host" in str(raised.value)


def test_the_embedder_builder_has_no_default_host(tmp_path: Path) -> None:
    """조립 한 자리에도 기본 인자가 없다 — 자리 둘(캐시·접속처)이 필수다."""
    with pytest.raises(TypeError):
        build_ollama_embedder(str(tmp_path / "cache"))  # type: ignore[call-arg]


def test_startup_creates_the_storage_directory(tmp_path: Path) -> None:
    """첫 기동 bootstrap — 저장 디렉토리는 조립이 만든다.

    저장소는 프로젝트마다 새로 생기므로(«.ln_context/») 준비를 운용자에게
    미루면 첫 기동이 sqlite 즉사로 끝난다 — MCP 악수 이전이라 호스트 표면에는
    사유가 안 보인다(2026-08-12 실 배선 실측). DB와 임베딩 캐시 두 경로의
    부모가 함께 서야 한다.
    """
    home = tmp_path / ".ln_context" / "깊은" / "자리"
    assert not home.exists()
    stage = SurfaceStage(str(home / "vault.sqlite3"))
    try:
        assert home.is_dir()
        stage.number_of("첫 컨셉", CONCEPT)
    finally:
        stage.close()


def test_the_assembly_answers_whether_it_takes_writes(
    stage: SurfaceStage,
) -> None:
    """**비우기 전에 물어라** — 강등되면 표면이 넣기 전에 거절한다."""
    assert stage.assembly.accepts_writes() is True
    assert stage.write.accepts_writes() is True


def test_startup_fills_the_index_from_the_store(tmp_path: Path) -> None:
    """기동 콜드 채움 — 벡터가 프로세스와 함께 죽으므로 다시 채워야 한다."""
    path = str(tmp_path / "vault.sqlite3")
    first = SurfaceStage(path)
    try:
        first.number_of("남을 컨셉", CONCEPT)
        assert first.assembly.indexed() >= 1
    finally:
        first.close()

    second = SurfaceStage(path)
    try:
        # 새 프로세스의 색인은 비어서 뜨고, 조립이 판 열에서 다시 채운다.
        assert second.assembly.indexed() >= 1
        found = second.read.retrieve_nodes({"query_text": "남을 컨셉", "candidate_cosine_floor": -1})
        assert found["result"]["node_nos"], found
    finally:
        second.close()


def test_startup_fills_in_batches_not_one_round_trip_per_item(
    tmp_path: Path,
) -> None:
    """기동 채움의 왕복 수는 **조각 수**에 걸린다 — 항목 수가 아니라.

    실측: 항목마다 한 왕복이면 5,335항목 = 989.7초(왕복 고정비가
    비용의 전부)다. 이 시험은 그 회귀를 막는 자리다 — 항목이 여럿이어도 조각이
    한 묶음에 들면 임베딩은 **한 번**이다.

    ★색인이 파일로 살아 남으므로 콜드 자리를 **세워야** 이 물음이
    성립한다 — 안 지우면 화해가 대조만 하고 임베더를 아예 안 부른다(그 사실은
    아래 웜 확인이 함께 잰다).
    """
    path = str(tmp_path / "vault.sqlite3")
    first = SurfaceStage(path)
    try:
        for order in range(5):
            first.number_of(f"컨셉 {order}", CONCEPT)
    finally:
        first.close()
    forget_index(path)

    second = SurfaceStage(path)
    try:
        assert second.assembly.indexed() == 6  # 기본 세대 1 + 컨셉 5.
        assert second.embedder.calls == 1
    finally:
        second.close()

    warm = SurfaceStage(path)
    try:
        assert warm.assembly.indexed() == 6
        assert warm.embedder.calls == 0  # 웜 기동은 대조뿐이다.
    finally:
        warm.close()


def test_a_form_1_index_says_migration_pending_at_start_and_form_2_does_not(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """기동은 꼴 1 색인을 조용히 옛 꼴로 돌리지 않는다 — WARNING 한 줄이 «이행 대기»를 말한다."""
    import logging

    from lncontext.search.index_form import LEGACY_FORM, ONE_PIECE_FORM, write_index_form

    database = str(tmp_path / "vault.sqlite3")
    with caplog.at_level(logging.INFO, logger="lncontextservice.surface.service_assembly"):
        stage = SurfaceStage(database)
    try:
        assert stage.assembly.index_form() == LEGACY_FORM
        pending = [r for r in caplog.records if "migration pending" in r.getMessage()]
        assert len(pending) == 1 and pending[0].levelno == logging.WARNING
        assert "lninstaller" in pending[0].getMessage()
        directory = Path(stage.assembly._indexer.index_directory())  # noqa: SLF001 — the index the stage opened
    finally:
        stage.close()
    write_index_form(directory, ONE_PIECE_FORM)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="lncontextservice.surface.service_assembly"):
        again = SurfaceStage(database)
    try:
        assert again.assembly.index_form() == ONE_PIECE_FORM
        assert not [r for r in caplog.records if "migration pending" in r.getMessage()]
    finally:
        again.close()
