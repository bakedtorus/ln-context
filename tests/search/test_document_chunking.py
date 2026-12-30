"""DocumentChunking 공개 계약 — heading 경계 ⊕ 겹침 계약.

공개-IF 시험(테스트 SSOT): ``pieces``·``narrowed``만 본다. ★핵심은
**겹침 계약**이다 — *길이 ``L ≤ W·O``인 단위는 반드시 어느 한 조각에 온전히
들어간다*. 이건 취향이 아니라 유도된 성질이라 시험이 지킨다.
"""

from lncontext.search.document_chunking import DocumentChunking


def test_text_without_headings_is_one_piece() -> None:
    pieces = DocumentChunking(window=100).pieces("형식 없는 짧은 글")
    assert len(pieces) == 1
    assert pieces[0].region() == ""
    assert pieces[0].text() == "형식 없는 짧은 글"


def test_headings_split_into_sections() -> None:
    text = "# 첫\n앞 내용\n\n# 둘\n뒤 내용\n"
    pieces = DocumentChunking(window=100).pieces(text)
    assert [p.region() for p in pieces] == ["첫", "둘"]
    assert "앞 내용" in pieces[0].text()
    assert "뒤 내용" in pieces[1].text()


def test_place_is_the_heading_trail() -> None:
    """자리 라벨은 제목 **계보**다 — `## 결과`만으론 무엇의 결과인지 모른다."""
    text = "# 설계\n\n## 결과\n표\n\n### 세부\n값\n"
    places = [p.region() for p in DocumentChunking(window=200).pieces(text)]
    assert places == ["설계", "설계 > 결과", "설계 > 결과 > 세부"]


def test_lead_text_before_the_first_heading_is_kept() -> None:
    pieces = DocumentChunking(window=100).pieces("머리말\n\n# 절\n본문\n")
    assert [p.region() for p in pieces] == ["", "절"]
    assert pieces[0].text().strip() == "머리말"


def test_blank_sections_are_dropped() -> None:
    assert DocumentChunking().pieces("   \n\n  ") == []


def test_repeated_headings_get_distinct_places() -> None:
    """라벨이 겹치면 색인 키가 겹쳐 앞엣것이 조용히 사라진다."""
    text = "# 예\n하나\n\n# 예\n둘\n"
    places = [p.region() for p in DocumentChunking(window=100).pieces(text)]
    assert places == ["예", "예 #2"]


def test_long_section_is_split_with_part_labels() -> None:
    text = "# 긴 절\n" + "가" * 500
    pieces = DocumentChunking(window=100, overlap=0.2).pieces(text)
    assert len(pieces) > 1
    assert pieces[0].region() == f"긴 절 (1/{len(pieces)})"
    assert all(len(p.text()) <= 100 for p in pieces)


def test_overlap_keeps_short_units_whole() -> None:
    """★계약: ``L ≤ W·O``인 단위는 **어느 한 조각에 온전히** 들어간다.

    경계마다 그 자리를 가로지르는 표식을 심고, 전부 어느 조각 안에 통째로
    들어가는지 본다(실측된 실패 모드를 조각 층에서 그대로 재현).
    """
    window, overlap = 100, 0.2
    unit = "X" * int(window * overlap)          # 보장 길이(20자)
    body = ("가" * 70 + unit + "나" * 70) * 4
    pieces = DocumentChunking(window, overlap).pieces(body)
    assert sum(p.text().count(unit) for p in pieces) >= 4


def test_no_overlap_would_break_a_straddling_unit() -> None:
    """겹침 0이면 경계에 걸린 단위가 **어느 조각에도** 온전히 없다(대조군)."""
    unit = "X" * 20
    body = "가" * 90 + unit + "나" * 90
    pieces = DocumentChunking(window=100, overlap=0.0).pieces(body)
    assert not any(unit in p.text() for p in pieces)
    kept = DocumentChunking(window=100, overlap=0.2).pieces(body)
    assert any(unit in p.text() for p in kept)


def test_narrowed_cuts_smaller() -> None:
    text = "가" * 400
    wide = DocumentChunking(window=200, overlap=0.2).pieces(text)
    narrow = DocumentChunking(window=200, overlap=0.2).narrowed().pieces(text)
    assert len(narrow) > len(wide)
    assert all(len(p.text()) <= 100 for p in narrow)


def test_windows_stop_when_the_end_is_covered() -> None:
    """앞 창이 이미 끝을 덮었으면 뒤 창은 순전히 중복이라 안 만든다."""
    pieces = DocumentChunking(window=100, overlap=0.2).pieces("가" * 150)
    assert len(pieces) == 2
    assert pieces[-1].text().endswith("가")


# --- sections: 인용의 단위 ----------------------------------

def test_sections_stop_at_headings_and_do_not_window() -> None:
    """★인용의 단위는 **절**이다 — 창을 넘어도 절은 하나로 남는다."""
    text = "# 절\n" + ("가" * 500)
    chunking = DocumentChunking(window=100)
    assert len(chunking.pieces(text)) > 1
    sections = chunking.sections(text)
    assert [s.region() for s in sections] == ["절"]
    assert len(sections[0].text()) == len(text)


def test_sections_number_repeated_lineages() -> None:
    """라벨이 겹치면 앵커가 둘을 못 가른다 — 여기서 미리 번호를 준다."""
    text = "# 예\n하나\n\n# 예\n둘\n"
    regions = [s.region() for s in DocumentChunking().sections(text)]
    assert regions == ["예", "예 #2"]


def test_sections_keep_the_lead_before_the_first_heading() -> None:
    sections = DocumentChunking().sections("머리말\n\n# 절\n본문\n")
    assert [s.region() for s in sections] == ["", "절"]
