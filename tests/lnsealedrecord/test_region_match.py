"""RegionMatch 공개 계약 — 검색 히트의 개념적 관측.

값객체 전용 공개-IF 시험(테스트 SSOT: 객체당 자기 시험 — 스토어를 통한 간접
재시험 아님). 생성자 + 6 공개 read(path/region/content_hash/captured_at/score/is_stale)
가 넣은 값을 그대로 돌려주는지만 본다(내부 필드 미접촉).
"""

from lnsealedrecord.region_match import RegionMatch


def _match(is_stale: bool = False) -> RegionMatch:
    return RegionMatch("a.py", "설계 > 결과", "h1", 100.0, 0.75, is_stale)


def test_path_is_reported() -> None:
    assert _match().path() == "a.py"


def test_region_is_the_place_that_matched() -> None:
    """★맞은 대목의 자리 — 소환의 답이 *입구*이려면 절까지 짚어야 한다."""
    assert _match().region() == "설계 > 결과"


def test_content_hash_is_reported() -> None:
    assert _match().content_hash() == "h1"


def test_captured_at_is_the_past_point_label() -> None:
    assert _match().captured_at() == 100.0


def test_score_is_reported() -> None:
    assert _match().score() == 0.75


def test_is_stale_false_by_construction() -> None:
    assert _match(is_stale=False).is_stale() is False


def test_is_stale_true_is_carried() -> None:
    assert _match(is_stale=True).is_stale() is True
