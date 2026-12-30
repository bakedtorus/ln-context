"""SearchableCorpus 공개 계약 — 물러남·삭제의 표면 지도.

과녁: **표의 첫 두 줄을 재현한다** — 물러남(대체됨)은 recall·대면에서 «제외»
⊥ **조기 은퇴**(후계 없는 닫힘)는 «남음». 배제의 조건은 «닫혔는가»가 아니라
«후계가 섰는가»다(마지막).

그리고 그 배제가 **색인 철거만으로는 완성되지 않는다**는 것 — 축어 몫은
색인 밖에서 도므로, 색인을 통째로 비운 상태에서도 물러난 몸체가 답에 없어야 한다.
"""

from __future__ import annotations

from read_stage import ReadStage
from write_stage import CONCEPT, REFLECTION, STRUCTURE

from lncontext.body.schema import ROOT_ITEM_NO


def _supersede(
    stage: ReadStage, parent: int, target: int, knot: int, gist: str, body: str
) -> int:
    successor = stage.write.plant(gist, STRUCTURE, parent, body=body)
    stage.write.supersede(target, successor, knot)
    return successor


def test_the_withdrawn_leaves_the_population_and_the_successor_takes_it() -> None:
    # 첫 줄: 물러남 → recall·대면에서 제외 · 후계가 그 자리에 선다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant(
        "구조 베타", STRUCTURE, concept, body="베타 구조설계 고유낱말 제타"
    )
    knot = stage.knot_under(design)
    successor = _supersede(
        stage, concept, design, knot, "구조 감마", "감마 구조설계 본문"
    )

    rows = stage.corpus.rows()
    assert design not in rows
    assert successor in rows
    assert stage.corpus.is_searchable(design) is False
    assert stage.corpus.withdrawn_of(design) == successor
    # 구 노드는 삭제된 것이 아니다 — 사라진 것은 검색 표면의 자리뿐.
    assert stage.write.ctx.projection().current_of(design) is not None


def test_the_verbatim_share_also_misses_the_withdrawn_with_an_empty_index(
) -> None:
    # ★§2.1의 «나머지 절반»: 색인을 통째로 비워 축어 몫만 돌게 해도 물러난
    #   몸체는 답에 없다. 색인 철거만으로 배제가 완성된다면 이 시험이 진다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant(
        "구조 베타", STRUCTURE, concept, body="베타 구조설계 고유낱말 제타"
    )
    knot = stage.knot_under(design)
    _supersede(stage, concept, design, knot, "구조 감마", "감마 구조설계 본문")
    stage.strip_index()

    report = stage.recall.build("고유낱말 제타", stage.budget(), card_total=0)

    assert stage.indexer.covered() == 0        # 벡터 몫은 통째로 비었다.
    assert design not in report.numbers()
    assert report.population() > 0             # 볼 것은 있었다.


def test_early_retirement_stays_in_the_population() -> None:
    # 둘째 줄: 조기 은퇴(후계 없는 닫힘)는 **남는다** — 유사 시도와 대면한다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)

    rows = stage.corpus.rows()
    assert design in rows                       # 닫혔지만 물러나지 않았다.
    assert knot in rows                         # 매듭 자신도 모집단이다.
    assert stage.corpus.withdrawn_of(design) is None


def test_the_project_root_is_never_part_of_the_population() -> None:
    # §2.3: 루트는 표면에서 숨긴다 — 세 창구(rows·population·is_searchable)의
    # 답이 갈리면 «모집단이 무엇인가»가 자리마다 달라진다.
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)

    assert ROOT_ITEM_NO not in stage.corpus.rows()
    assert stage.corpus.is_searchable(ROOT_ITEM_NO) is False
    # 기본 세대 + 컨셉 = 2. 숨는 것은 루트 하나뿐이고 세대는 정상 항목이다.
    assert stage.corpus.population() == 2


def test_the_scope_narrows_the_population_by_tag_and_by_chain() -> None:
    # 스코프는 prefilter다 — 모집단 계수 자체가 좁혀진다.
    from lncontext.body.scope_filter import ScopeFilter

    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    other = stage.plant("컨셉 오메가", CONCEPT)
    process = stage.write.ctx.process_definition()

    by_tag = ScopeFilter(process, "시험", stage_tags=[CONCEPT])
    by_chain = ScopeFilter(process, "시험", under=concept)

    assert set(stage.corpus.rows(by_tag)) == {concept, other}
    assert set(stage.corpus.rows(by_chain)) == {design}
    assert stage.corpus.population(by_tag) == 2
    # 스코프 값은 **걸린 축만** 든다 — 안 걸린 축은 키조차 없다.
    scope = by_tag.scope().as_dict()
    assert scope["stage_names"] == [CONCEPT]
    assert REFLECTION not in scope["stage_names"]
    assert "under_no" not in scope and "period" not in scope
    assert by_chain.scope().as_dict() == {"under_no": concept}
