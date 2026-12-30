"""정의의 명령 — 내보내기, 미리 보기, 적용과 작업 사본."""

from __future__ import annotations

import copy
import io
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.body_assembly import attach_body_context
from lncontext.body.stage_definition import is_role_id, is_stage_id
from lncontext.interface_text import ROOT_NODE_NO
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontextservice import stage_definition_cli as cli
from lncontextservice.surface.stage_definition_doors import StageDefinitionDoors
from lncontextservice.surface.stage_guides import digest_of

pytestmark = pytest.mark.ids_in_text

Document = Dict[str, Any]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / STORE_DIRECTORY_NAME).mkdir(parents=True)
    return root


@pytest.fixture
def database(project: Path) -> str:
    return str(project / STORE_DIRECTORY_NAME / "store.sqlite3")


@pytest.fixture
def stage(database: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(database)
    try:
        yield built
    finally:
        built.close()


@pytest.fixture
def doors(stage: SurfaceStage, database: str) -> StageDefinitionDoors:
    return StageDefinitionDoors(lambda: attach_body_context(database), lambda: 1234.5)


def row(document: Document, stage_id: str) -> Dict[str, Any]:
    return next(one for one in document["stages"] if one["id"] == stage_id)


def edited(doors: StageDefinitionDoors, change: Callable[[Document], None]) -> Document:
    document: Document = copy.deepcopy(doors.export()["document"])
    change(document)
    return document


def kinds(answer: Dict[str, Any]) -> List[str]:
    assert answer["ok"] is False, answer
    return [one["kind"] for one in answer["faults"]]


def applied(doors: StageDefinitionDoors, document: Document, by: str = "린") -> Dict[str, Any]:
    seen = doors.preview(document)
    assert seen["ok"] and seen["confirmation"], seen
    answer = doors.apply(seen["document"], seen["confirmation"], by)
    assert answer["ok"], answer
    return answer


# ------------------------------------------------------------ 왕복


def test_what_was_exported_changes_nothing(doors: StageDefinitionDoors) -> None:
    exported = doors.export()
    assert exported["revision_no"] == 1
    seen = doors.preview(exported["document"])
    assert (seen["ok"], seen["confirmation"], seen["difference"]) == (True, None, {})


def test_the_file_holds_ids_and_names_apart_and_points_by_id(doors: StageDefinitionDoors) -> None:
    concept = row(doors.export()["document"], ids.CONCEPT_ID)
    assert (concept["id"], concept["name"]) == (ids.CONCEPT_ID, "concept")
    assert concept["children"] == [ids.STRUCTURE_ID, ids.CONCEPT_ID]
    assert concept["guide"]["source"] == "follows" and "{stg_" in concept["guide"]["text"]


def test_a_rename_is_previewed_by_name_and_stands_without_a_restart(
    doors: StageDefinitionDoors, stage: SurfaceStage,
) -> None:
    concept = stage.number_of("컨셉", CONCEPT)

    def rename(document: Document) -> None:
        row(document, ids.CONCEPT_ID)["name"] = "결정"

    document = edited(doors, rename)
    assert doors.preview(document)["difference"] == {"renamed_stages": [["concept", "결정"]]}
    answer = applied(doors, document)
    assert answer["revision_no"] == 2 and answer["document"]["revision_no"] == 2
    assert stage.read.get_nodes({"node_nos": [concept]})["result"]["entries"][0]["item"]["stage_tag"] == "결정"
    ctx = attach_body_context(stage.assembly.database_path())
    try:
        latest = ctx.stage_definitions().latest()
        assert latest is not None and latest.applied_by == "린" and latest.applied_at == 1234.5
        assert ctx.stage_definitions().revision(1).definition.names_by_stage_id()[ids.CONCEPT_ID] == "concept"
    finally:
        ctx.close()


def test_a_new_stage_and_a_new_role_get_their_ids_in_the_file(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    def add(document: Document) -> None:
        document["stages"].append({
            "id": "new:note", "name": "note", "kind": None, "recursive": True, "reliability": "unconfirmed",
            "retired": None, "children": ["new:note", "new:closing"],
            "guide": {"source": "custom", "text": "A note. {new:closing} closes it.", "base_digest": ""},
        })
        document["stages"].append({
            "id": "new:closing", "name": "note_reflection", "kind": None, "recursive": False, "reliability": None,
            "retired": None, "children": [], "guide": {"source": "follows", "text": "", "base_digest": ""},
        })
        row(document, ids.PROJECT_ID)["children"].append("new:note")
        document["roles"].append({
            "id": "new:clerk", "name": "clerk", "writes": ["new:note", "new:closing"], "confronts": [],
            "todo": ["new:note"], "orders_work": False,
        })

    document = edited(doors, add)
    seen = doors.preview(document)
    assert seen["ok"], seen
    filled = seen["document"]
    note = next(one for one in filled["stages"] if one["name"] == "note")
    closing = next(one for one in filled["stages"] if one["name"] == "note_reflection")
    clerk = next(one for one in filled["roles"] if one["name"] == "clerk")
    assert is_stage_id(note["id"]) and is_stage_id(closing["id"]) and is_role_id(clerk["id"])
    assert note["children"] == [note["id"], closing["id"]] and clerk["writes"] == [note["id"], closing["id"]]
    assert note["guide"]["text"] == f"A note. {{{closing['id']}}} closes it."
    assert row(filled, ids.PROJECT_ID)["children"][-1] == note["id"]
    assert seen["difference"]["added_stages"] == ["note", "note_reflection"]
    # 채운 파일을 다시 미리 보면 같은 확인값이다 — 식별자가 다시 만들어지지 않는다.
    again = doors.preview(filled)
    assert again["confirmation"] == seen["confirmation"] and again["document"] == filled

    assert doors.apply(filled, again["confirmation"], "린")["ok"]
    assert stage.write.declare_roles({"role_names": ["clerk"]})["ok"]
    written = stage.plant("적어 둘 것", "note", ROOT_NODE_NO)
    assert written["ok"], written
    leaves = stage.read.get_unresolved_leaves({})["result"]
    assert [one["node_no"] for one in leaves["entries"]] == [written["result"]["node_no"]]


# ------------------------------------------------------------ 확인값


def test_a_change_in_between_refuses_the_apply_and_nothing_changes(doors: StageDefinitionDoors) -> None:
    first = edited(doors, lambda document: row(document, ids.CONCEPT_ID).update(name="결정"))
    seen = doors.preview(first)
    applied(doors, edited(doors, lambda document: row(document, ids.IDEA_ID).update(name="구상")))
    answer = doors.apply(first, seen["confirmation"], "린")
    assert kinds(answer) == ["revision_behind"]
    assert doors.export()["revision_no"] == 2
    assert row(doors.export()["document"], ids.CONCEPT_ID)["name"] == "concept"


def test_a_file_edited_after_its_preview_is_not_applied(doors: StageDefinitionDoors) -> None:
    document = edited(doors, lambda one: row(one, ids.CONCEPT_ID).update(name="결정"))
    confirmation = doors.preview(document)["confirmation"]
    row(document, ids.CONCEPT_ID)["name"] = "방향"
    assert kinds(doors.apply(document, confirmation, "린")) == ["confirmation_differs"]
    assert doors.export()["revision_no"] == 1


def test_a_file_of_another_store_is_refused(doors: StageDefinitionDoors) -> None:
    document = edited(doors, lambda one: one.update(store_id="another"))
    assert kinds(doors.preview(document)) == ["other_store"]


# ------------------------------------------------------------ 거절


def _drop(stage_id: str) -> Callable[[Document], None]:
    def change(document: Document) -> None:
        document["stages"] = [one for one in document["stages"] if one["id"] != stage_id]
        for one in document["stages"]:
            one["children"] = [child for child in one["children"] if child != stage_id]
        for role in document["roles"]:
            for key in ("writes", "confronts", "todo"):
                role[key] = [one for one in role[key] if one != stage_id]

    return change


def test_a_stage_left_out_in_silence_is_refused(doors: StageDefinitionDoors) -> None:
    answer = doors.preview(edited(doors, _drop(ids.PROBE_REFLECTION_ID)))
    assert "stage_left_out" in kinds(answer)
    fault = next(one for one in answer["faults"] if one["kind"] == "stage_left_out")
    assert fault["names"] == ["probe_reflection"]


def test_an_id_this_store_never_gave_is_refused(doors: StageDefinitionDoors) -> None:
    def add(document: Document) -> None:
        document["stages"].append({
            "id": "stg_0000000000", "name": "stranger", "kind": None, "recursive": False, "reliability": None,
            "retired": None, "children": [], "guide": {"source": "follows", "text": "", "base_digest": ""},
        })

    assert "unknown_id" in kinds(doors.preview(edited(doors, add)))


def test_a_name_another_stage_had_is_not_used_again(doors: StageDefinitionDoors) -> None:
    applied(doors, edited(doors, lambda one: row(one, ids.CONCEPT_ID).update(name="결정")))
    answer = doors.preview(edited(doors, lambda one: row(one, ids.IDEA_ID).update(name="concept")))
    assert kinds(answer) == ["name_used_before"]
    # 그 stage 자신은 제 옛 이름으로 돌아갈 수 있다.
    back = doors.preview(edited(doors, lambda one: row(one, ids.CONCEPT_ID).update(name="concept")))
    assert back["ok"] and back["difference"] == {"renamed_stages": [["결정", "concept"]]}


def test_a_chain_out_of_place_is_refused_with_its_stage(doors: StageDefinitionDoors) -> None:
    answer = doors.preview(edited(doors, lambda one: row(one, ids.REFLECTION_ID).update(children=[ids.IDEA_ID])))
    assert answer["ok"] is False and answer["faults"]


@pytest.mark.parametrize("change, kind", [
    (lambda one: one.update(stages="nothing"), "file_form"),
    (lambda one: one["stages"][1].pop("guide"), "file_form"),
    (lambda one: one["stages"][1].update(extra=1), "file_form"),
    (lambda one: one.update(revision_no="1"), "file_form"),
    (lambda one: one["stages"][1].update(kind="bright"), "definition_form"),
    (lambda one: one["stages"][1]["guide"].update(source="elsewhere"), "guide_source"),
])
def test_a_file_of_the_wrong_form_is_refused(doors: StageDefinitionDoors, change: Any, kind: str) -> None:
    assert kinds(doors.preview(edited(doors, change))) == [kind]


# ------------------------------------------------------------ 안내 문구


def test_a_text_edited_while_it_follows_is_refused(doors: StageDefinitionDoors) -> None:
    answer = doors.preview(edited(doors, lambda one: row(one, ids.IDEA_ID)["guide"].update(text="우리의 글")))
    assert kinds(answer) == ["text_edited_while_following"] and answer["faults"][0]["names"] == ["idea"]


def _custom(stage_id: str, text: str) -> Callable[[Document], None]:
    return lambda document: row(document, stage_id)["guide"].update(source="custom", text=text)


def test_a_custom_text_names_stages_by_their_names_now(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    seen = doors.preview(edited(doors, _custom(ids.IDEA_ID, f"초안은 {{{ids.CONCEPT_ID}}}로 익는다.")))
    assert seen["difference"]["texts"] == [
        {"stage": "idea", "change": "custom", "text": f"초안은 {{{ids.CONCEPT_ID}}}로 익는다."},
    ]
    assert doors.apply(seen["document"], seen["confirmation"], "린")["ok"]
    applied(doors, edited(doors, lambda one: row(one, ids.CONCEPT_ID).update(name="결정")))
    declared = stage.write.declare_roles({"role_names": ["designer"]})["result"]
    guide = next(one for one in declared["stage_guides"] if one["stage_names"] == ["idea"])
    assert guide == {"stage_names": ["idea"], "source_tag": "custom", "text": "초안은 결정로 익는다."}


def test_a_custom_text_that_names_no_stage_of_this_store_is_refused(doors: StageDefinitionDoors) -> None:
    answer = doors.preview(edited(doors, _custom(ids.IDEA_ID, "{stg_0000000000}로 간다")))
    assert kinds(answer) == ["text_names_unknown_stage"]


def test_a_custom_text_says_when_its_base_moved(
    doors: StageDefinitionDoors, stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lncontextservice.surface import stage_guides

    applied(doors, edited(doors, _custom(ids.IDEA_ID, "우리의 글")))
    assert "base_changed_texts" not in doors.preview(doors.export()["document"])
    real = stage_guides.followed_template
    monkeypatch.setattr(
        stage_guides, "followed_template",
        lambda process, one: "제품의 새 글" if one == ids.IDEA_ID else real(process, one),
    )
    assert doors.preview(doors.export()["document"])["base_changed_texts"] == ["idea"]
    declared = stage.write.declare_roles({"role_names": ["designer"]})["result"]
    guide = next(one for one in declared["stage_guides"] if one["stage_names"] == ["idea"])
    assert guide["base_changed_flag"] is True and guide["text"] == "우리의 글"


def test_a_followed_text_changes_with_the_product_without_a_revision(
    doors: StageDefinitionDoors, stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lncontextservice.surface import stage_guides

    exported = doors.export()["document"]
    real = stage_guides.followed_template
    for module in (stage_guides,):
        monkeypatch.setattr(
            module, "followed_template",
            lambda process, one: "제품의 새 글" if one == ids.IDEA_ID else real(process, one),
        )
    declared = stage.write.declare_roles({"role_names": ["designer"]})["result"]
    guide = next(one for one in declared["stage_guides"] if one["stage_names"] == ["idea"])
    assert (guide["source_tag"], guide["text"]) == ("follows", "제품의 새 글")
    assert doors.export()["revision_no"] == 1
    # 제품이 바뀌기 전에 내보낸 파일의 글은 «고친 글»이 아니다.
    assert digest_of(row(exported, ids.IDEA_ID)["guide"]["text"]) == row(exported, ids.IDEA_ID)["guide"]["base_digest"]


def test_a_text_goes_back_to_following(doors: StageDefinitionDoors) -> None:
    applied(doors, edited(doors, _custom(ids.IDEA_ID, "우리의 글")))
    back = doors.preview(edited(doors, lambda one: row(one, ids.IDEA_ID)["guide"].update(source="follows", text="")))
    assert back["difference"] == {"texts": [{"stage": "idea", "change": "follows the product again"}]}


# ------------------------------------------------------------ 닿는 node


def test_the_preview_counts_the_open_nodes_a_retirement_reaches(doors: StageDefinitionDoors, stage: SurfaceStage) -> None:
    concept = stage.number_of("컨셉", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, concept)
    behaviour = stage.number_of("동작", "behaviour", structure)
    stage.number_of("구현", "implementation", behaviour)

    def retire(document: Document) -> None:
        row(document, ids.INTEGRATION_ID)["retired"] = {"decision_no": concept, "goes_to": None}

    seen = doors.preview(edited(doors, retire))
    assert seen["difference"]["retired_stages"] == [{"stage": "integration", "decision_no": concept, "goes_to": None}]
    assert seen["affected"]["open_nodes_no_longer_closable"]["implementation"] == 1


def test_the_preview_names_a_stage_no_role_writes(doors: StageDefinitionDoors) -> None:
    def unwrite(document: Document) -> None:
        for role in document["roles"]:
            role["writes"] = [one for one in role["writes"] if one != ids.PROBE_ID]

    assert doors.preview(edited(doors, unwrite))["unwritten_stages"] == ["probe"]


# ------------------------------------------------------------ 명령


def run(project: Path, *arguments: str) -> tuple[int, Dict[str, Any]]:
    out = io.StringIO()
    code = cli.main([*arguments[:1], "--project", str(project), *arguments[1:]], sink=out)
    return code, json.loads(out.getvalue())


def test_the_three_commands_go_round(project: Path, stage: SurfaceStage) -> None:
    path = project / STORE_DIRECTORY_NAME / cli.FILE_NAME
    assert run(project, "export") == (0, {"ok": True, "file": str(path), "revision_no": 1})
    path.write_text(re.sub('"name": "concept"', '"name": "결정"', path.read_text(encoding="utf-8")), encoding="utf-8")
    # 사람이 고친 파일은 다시 내보내기가 덮지 않는다.
    code, refused = run(project, "export")
    assert code == 1 and refused["faults"][0]["kind"] == "file_edited"
    assert '"결정"' in path.read_text(encoding="utf-8")

    code, seen = run(project, "preview")
    assert code == 0 and seen["difference"] == {"renamed_stages": [["concept", "결정"]]}
    code, wrong = run(project, "apply", "--confirm", "0" * 32)
    assert code == 1 and wrong["faults"][0]["kind"] == "confirmation_differs"
    code, done = run(project, "apply", "--confirm", seen["confirmation"], "--by", "린")
    assert code == 0 and done["revision_no"] == 2
    # 적용이 파일을 새 판의 사본으로 고쳐 쓰므로 이제 내보내기가 덮는다.
    assert json.loads(path.read_text(encoding="utf-8"))["revision_no"] == 2
    assert run(project, "export")[0] == 0


def test_a_command_without_a_store_or_a_readable_file_says_so(tmp_path: Path, project: Path, stage: SurfaceStage) -> None:
    code, absent = run(tmp_path / "nowhere", "export")
    assert code == 1 and absent["faults"][0]["kind"] in ("store_absent", "store_not_reached")
    code, unread = run(project, "preview")
    assert code == 1 and unread["faults"][0]["kind"] == "file_unreadable"
    (project / STORE_DIRECTORY_NAME / cli.FILE_NAME).write_text("{", encoding="utf-8")
    assert run(project, "preview")[1]["faults"][0]["kind"] == "file_not_json"
    (project / STORE_DIRECTORY_NAME / cli.FILE_NAME).write_text("{}", encoding="utf-8")
    assert run(project, "preview")[1]["faults"][0]["kind"] == "file_not_a_stage_definition"
    # 읽을 수 없는 파일도 덮지 않는다.
    assert run(project, "export")[1]["faults"][0]["kind"] == "file_edited"
