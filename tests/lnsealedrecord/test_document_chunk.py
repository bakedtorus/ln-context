"""DocumentChunk 공개 계약 — 자리·원문·해시·부분 라벨.

값객체 전용 공개-IF 시험(테스트 SSOT): 생성자 + region/text/content_hash +
라벨을 갈아 새 조각을 내는 part/repeated만 본다(내부 미접근).
"""

from lnsealedrecord.document_chunk import DocumentChunk


def test_carries_place_and_text() -> None:
    chunk = DocumentChunk("설계 > 결과", "본문이다")
    assert chunk.region() == "설계 > 결과"
    assert chunk.text() == "본문이다"


def test_hash_follows_text_not_place() -> None:
    """해시는 **원문의** 파생값이다 — 자리가 달라도 같은 글은 같은 해시."""
    here = DocumentChunk("가", "같은 글")
    there = DocumentChunk("나", "같은 글")
    assert here.content_hash() == there.content_hash()
    assert here.content_hash() != DocumentChunk("가", "다른 글").content_hash()


def test_part_marks_which_piece_of_the_section() -> None:
    """부분임이 라벨에 보인다 — 전체인 척하지 않는다."""
    part = DocumentChunk("설계", "절 전체").part(2, 3, "가운데 토막")
    assert part.region() == "설계 (2/3)"
    assert part.text() == "가운데 토막"


def test_part_without_a_place_is_just_the_marker() -> None:
    part = DocumentChunk("", "머리말").part(1, 2, "앞 토막")
    assert part.region() == "(1/2)"


def test_repeated_label_is_distinguished() -> None:
    """같은 제목이 되풀이돼도 라벨이 갈린다(색인 키가 겹치면 유실)."""
    again = DocumentChunk("예", "두 번째 예").repeated(2)
    assert again.region() == "예 #2"
    assert again.text() == "두 번째 예"
