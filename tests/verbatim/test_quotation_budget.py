"""QuotationBudget 공개 계약 — 인용이 차지할 자리의 예산.

공개-IF 시험: ``allowance``·``spend``만 본다. ★두 상한이 **함께** 걸리는 것과,
쓴 만큼만 줄어드는 것(허용치가 아니라 소비량)이 계약이다.
"""

from lncontext.verbatim.quotation_budget import (
    PER_QUOTE_LIMIT,
    TOTAL_LIMIT,
    QuotationBudget,
)


def test_default_limits_are_the_contract_values() -> None:
    assert (PER_QUOTE_LIMIT, TOTAL_LIMIT) == (420, 2000)
    assert QuotationBudget().allowance() == 420


def test_per_quote_cap_holds_even_with_room_to_spare() -> None:
    assert QuotationBudget(per_quote=100, total=1000).allowance() == 100


def test_total_cap_shrinks_the_last_allowance() -> None:
    budget = QuotationBudget(per_quote=100, total=250)
    budget.spend(100)
    budget.spend(100)
    assert budget.allowance() == 50


def test_exhausted_budget_allows_nothing() -> None:
    budget = QuotationBudget(per_quote=100, total=100)
    budget.spend(100)
    assert budget.allowance() == 0


def test_only_what_was_used_is_charged() -> None:
    """짧은 절이 뒤 순위의 몫을 가져가지 않는다."""
    budget = QuotationBudget(per_quote=100, total=300)
    budget.spend(10)
    assert budget.allowance() == 100
    budget.spend(10)
    budget.spend(10)
    assert budget.allowance() == 100


def test_overspending_does_not_go_negative() -> None:
    budget = QuotationBudget(per_quote=100, total=100)
    budget.spend(500)
    assert budget.allowance() == 0
