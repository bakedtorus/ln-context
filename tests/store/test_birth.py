"""Birth 공개 계약 — 순서 비교·동등·해시.

Birth는 불투명 comparable 값객체. 내부 서수는 은닉이라 시험도 *비교·해시*라는 공개
행동으로만 말한다(테스트 SSOT). 발급 순번의 대소 = "무엇이 먼저 태어났나".
"""

from lncontext.store.birth import Birth


def test_earlier_ordinal_precedes_later() -> None:
    assert Birth(1) < Birth(2)


def test_same_ordinal_is_equal() -> None:
    assert Birth(5) == Birth(5)


def test_different_ordinal_not_equal() -> None:
    assert Birth(1) != Birth(2)


def test_equal_births_share_hash() -> None:
    assert hash(Birth(7)) == hash(Birth(7))


def test_usable_in_set_dedup() -> None:
    assert len({Birth(1), Birth(1), Birth(2)}) == 2


def test_sorts_by_birth_order() -> None:
    assert sorted([Birth(3), Birth(1), Birth(2)]) == [
        Birth(1), Birth(2), Birth(3),
    ]


def test_reflected_greater_than_works() -> None:
    # >= 는 뺐지만 파이썬 반사 비교가 > 를 __lt__로 커버한다.
    assert Birth(2) > Birth(1)


def test_not_equal_to_non_birth() -> None:
    assert Birth(1) != 1


def test_ordinal_flattens_at_persistence_seam() -> None:
    # durable birth 컬럼 저장을 위한 명시적 serialize 경계.
    # 비교·정체성은 은닉이나 영속 seam은 서수를 평탄화해야 저장·정렬한다.
    assert Birth(9).ordinal_for_storage() == 9
    earlier, later = Birth(3), Birth(8)
    assert earlier.ordinal_for_storage() < later.ordinal_for_storage()
