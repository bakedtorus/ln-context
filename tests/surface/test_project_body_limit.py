"""프로젝트의 본문 상한 — 저장소 옆 body_limit.json 하나가 쓰기 상한·설명·스키마·질의 상한·node당 인용 상한을 정한다.


* 읽기: 파일이 없으면 900, 있으면 그 값, 범위 밖·정수 아님·모르는 키는 기본값으로 접지 않고 크게 멈춘다.
  막아야 하는 입력을 시험이 직접 써 넣고 거절과 조립이 서지 않음을 단언한다.
* 표면: 3000으로 올린 저장소에서 3000자 본문이 서고 3001자가 그 값으로 거절되며, 설명과 스키마가 3000을
  싣고, 질의 상한이 요지 상한 + 1 + 3000이며, 인용이 3000자에서 잘린다. 설정이 없으면 같은 자리가 900이다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage

from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT, GIST_MAX_CHARS
from lncontext.interface_text import REFUSAL_FIX_ARGUMENT
from lncontextservice.body_limit_policy import BODY_LIMIT_FILE_NAME, read_body_max_chars
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontextservice.surface.tool_catalog import build_catalog
from lnsettings.layered_policy import LayeredPolicyError

RAISED = 3000


def _write_limit(database: Path, content: object) -> Path:
    database.parent.mkdir(parents=True, exist_ok=True)
    place = database.parent / BODY_LIMIT_FILE_NAME
    place.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return place


def _only_fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    faults = answer["rejection"]["faults"]
    assert len(faults) == 1, faults
    fault: Dict[str, Any] = faults[0]
    return fault


# ------------------------------------------------------------ 읽기


def _design_parent(stage: SurfaceStage) -> int:
    """본문 상한을 재는 초안의 자리 — concept 아래 structure 다(concept 의 초안은 그 전용 문으로만 열린다)."""
    found: int | None = getattr(stage, "design_parent_for_limits", None)
    if found is None:
        found = stage.number_of("상한을 재는 자리", CONCEPT)
        setattr(stage, "design_parent_for_limits", found)
    return found


def test_no_file_reads_the_unset_limit_of_900(tmp_path: Path) -> None:
    assert read_body_max_chars(str(tmp_path / "store.sqlite3")) == BODY_MAX_CHARS_DEFAULT == 900


def test_a_store_that_is_not_a_file_reads_900() -> None:
    assert read_body_max_chars(":memory:") == 900
    assert read_body_max_chars(None) == 900


def test_the_file_beside_the_store_sets_the_limit(tmp_path: Path) -> None:
    database = tmp_path / "store.sqlite3"
    _write_limit(database, {"body_max_chars": RAISED})
    assert read_body_max_chars(str(database)) == RAISED


def test_the_window_itself_is_the_largest_limit(tmp_path: Path) -> None:
    database = tmp_path / "store.sqlite3"
    _write_limit(database, {"body_max_chars": EMBED_CONTEXT_WINDOW_TOKENS})
    assert read_body_max_chars(str(database)) == EMBED_CONTEXT_WINDOW_TOKENS


@pytest.mark.parametrize("content", [
    {"body_max_chars": 0},
    {"body_max_chars": EMBED_CONTEXT_WINDOW_TOKENS + 1},
    {"body_max_chars": "3000"},
    {"body_max_chars": 3000.5},
    {"body_max_chars": True},
    {"body_chars": 3000},
    "[3000]",
    "{not json",
])
def test_a_broken_file_stops_loudly_naming_the_layer_and_place(tmp_path: Path, content: object) -> None:
    database = tmp_path / "store.sqlite3"
    place = _write_limit(database, content)
    with pytest.raises(LayeredPolicyError) as raised:
        read_body_max_chars(str(database))
    assert str(place) in str(raised.value)


def test_a_broken_file_stops_the_assembly_and_a_mended_one_opens_it(tmp_path: Path) -> None:
    """방어가 발화하면 조립이 서지 않고, 고친 파일로 다음 기동이 선다 — 제어 가능한 실패다."""
    database = tmp_path / "limit.sqlite3"
    _write_limit(database, {"body_max_chars": EMBED_CONTEXT_WINDOW_TOKENS + 1})
    with pytest.raises(LayeredPolicyError):
        SurfaceStage(str(database))
    _write_limit(database, {"body_max_chars": RAISED})
    stage = SurfaceStage(str(database))
    try:
        assert stage.assembly.surface_settings().body_max_chars() == RAISED
    finally:
        stage.close()


# ------------------------------------------------------------ 표면


@pytest.fixture()
def raised(tmp_path: Path) -> Iterator[SurfaceStage]:
    database = tmp_path / "raised.sqlite3"
    _write_limit(database, {"body_max_chars": RAISED})
    built = SurfaceStage(str(database), settings=SurfaceSettings(retrieve_candidate_floor=-1.0))
    try:
        yield built
    finally:
        built.close()


def test_a_raised_store_takes_a_body_at_its_limit(raised: SurfaceStage) -> None:
    opened = raised.draft("올린 상한의 컨셉", STRUCTURE, _design_parent(raised), body="나" * RAISED)
    assert opened["ok"], opened


def test_a_raised_store_refuses_one_past_its_limit_with_its_value(raised: SurfaceStage) -> None:
    fault = _only_fault(raised.draft("넘는 컨셉", STRUCTURE, _design_parent(raised), body="나" * (RAISED + 1)))
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "body_text"
    assert fault["expected"] == {"max_chars": RAISED}
    assert fault["actual"] == RAISED + 1


@pytest.mark.parametrize("door", ["modify_and_commit_draft", "modify_and_commit_draft_as_verdict"])
def test_the_edited_commits_of_a_raised_store_take_its_limit(raised: SurfaceStage, door: str) -> None:
    opened = raised.draft("고칠 컨셉", STRUCTURE, _design_parent(raised))
    assert opened["ok"], opened
    refused = getattr(raised.write, door)({
        "draft_no": opened["result"]["draft_no"], "parent_no": _design_parent(raised),
        "summary_text": "고칠 컨셉", "body_text": "나" * (RAISED + 1), "stage_name": STRUCTURE,
    })
    assert _only_fault(refused)["expected"] == {"max_chars": RAISED}


def test_the_catalog_of_a_raised_store_advertises_its_limit(raised: SurfaceStage) -> None:
    catalog = {spec.name: spec for spec in build_catalog(raised.assembly)}
    for name in ("create_draft", "modify_and_commit_draft", "modify_and_commit_draft_as_verdict"):
        spec = catalog[name]
        assert spec.shape.json_schema()["properties"]["body_text"]["maxLength"] == RAISED, name
        flat = " ".join(spec.description.split())
        assert f"standing on its own, {RAISED} characters at most" in flat, name
        assert "900 characters at most" not in flat, name


def test_the_query_cap_and_the_quote_cap_follow_the_raised_limit(raised: SurfaceStage) -> None:
    settings = raised.assembly.surface_settings()
    assert settings.body_max_chars() == RAISED
    assert settings.query_chars_cap() == GIST_MAX_CHARS + 1 + RAISED
    assert settings.quote_per_hit() == RAISED


def test_a_body_past_the_quote_cap_is_cut_at_the_store_limit(tmp_path: Path) -> None:
    """node당 인용 상한은 본문 상한을 따른다 — 상한 이전의 긴 node는 상한에서 prefix가 된다."""
    database = tmp_path / "quote.sqlite3"
    _write_limit(database, {"body_max_chars": RAISED})
    stage = SurfaceStage(str(database), settings=SurfaceSettings(retrieve_candidate_floor=-1.0))
    try:
        from surface_stage import before_the_body_cap

        with before_the_body_cap():
            committed = stage.plant("상한 이전의 긴 컨셉", CONCEPT, body="다" * (RAISED + 500))
        assert committed["ok"], committed
        answer = stage.read.get_nodes({"node_nos": [committed["result"]["node_no"]]})
        item = answer["result"]["entries"][0]["item"]
        assert item["body_state"] == "prefix"
        assert item["body_chars_shown"] == RAISED
    finally:
        stage.close()


def test_a_store_without_the_file_keeps_900_everywhere(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "plain.sqlite3"), settings=SurfaceSettings(retrieve_candidate_floor=-1.0))
    try:
        settings = stage.assembly.surface_settings()
        assert (settings.body_max_chars(), settings.quote_per_hit()) == (900, 900)
        assert settings.query_chars_cap() == GIST_MAX_CHARS + 1 + 900
        assert _only_fault(stage.draft("넘는 컨셉", STRUCTURE, _design_parent(stage), body="나" * 901))[
            "expected"] == {"max_chars": 900}
        catalog = {spec.name: spec for spec in build_catalog(stage.assembly)}
        assert "standing on its own, 900 characters at most" in " ".join(catalog["create_draft"].description.split())
    finally:
        stage.close()


# ------------------------------------------------------------ 저장소 전의 광고


def test_the_storeless_catalog_states_no_one_stores_number() -> None:
    """Hermes 등록과 PendingStore가 쓰는 카탈로그는 한 프로세스가 여러 저장소를 나르므로 수를 짓지 않는다."""
    from lncontextservice.surface.tool_catalog import default_catalog

    catalog = {spec.name: spec for spec in default_catalog()}
    for name in ("create_draft", "modify_and_commit_draft", "modify_and_commit_draft_as_verdict"):
        spec = catalog[name]
        assert "maxLength" not in spec.shape.json_schema()["properties"]["body_text"], name
        flat = " ".join(spec.description.split())
        assert "at most the store's body limit (900 characters unless its body_limit.json sets another" in flat, name
        assert "900 characters at most" not in flat, name
    for name in ("create_draft", "retrieve_nodes", "get_nodes"):
        flat = " ".join(catalog[name].description.split())
        assert "at most the store's body limit in characters each" in flat, name


def test_the_hermes_registration_states_no_one_stores_number() -> None:
    from lnhermes.surface_doors import SurfaceDoors

    class _Host:
        def __init__(self) -> None:
            self.given: Dict[str, Any] = {}

        def register_tool(self, **one: Any) -> None:
            self.given[one["name"]] = one

    host = _Host()
    SurfaceDoors().register_all(host)
    body = host.given["create_draft"]["schema"]["parameters"]["properties"]["body_text"]
    assert "maxLength" not in body
    assert "at most the store's body limit" in " ".join(str(host.given["create_draft"]["description"]).split())


def test_storeless_draft_text_shapes_covers_every_body_taking_door() -> None:
    """storeless_draft_text_shapes populates every DraftTextShapes field without a body_text maxLength."""
    from lncontextservice.surface.write_shapes import storeless_draft_text_shapes

    shapes = storeless_draft_text_shapes()
    assert shapes.body_max_chars is None
    for shape in (
        shapes.create_draft,
        shapes.modify_and_commit_draft,
        shapes.modify_and_commit_draft_as_verdict,
    ):
        assert "maxLength" not in shape.json_schema()["properties"]["body_text"], shape.surface()
