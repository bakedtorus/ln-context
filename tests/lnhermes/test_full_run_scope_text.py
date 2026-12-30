"""A review rests on the unit tests that prove each decision and the risks they miss, not on a full-suite run.

Clause M.057 carries one rule: for a text change, the unit tests are the tests that read the text plus a probe of its
effect. Clauses M.058, M.063 and M.079 no longer say that a review uses, or a reviewer runs, the full suite. Clause
M.043 (checking the returned counts) stays deleted to keep the warm-up budget.
"""

from __future__ import annotations

import re

from lncontextservice.plugin_skill import role_guidance, warm_up_manual

# 역할 항목은 역할을 선언할 때 나가는 역할 지침 한 자리에 있다.
_SUPPLIES = (("roles", role_guidance),)
_FULL_RUN = re.compile(r"full[- ]suite|full run|full regression|reviewer runs", re.IGNORECASE)


def _flat(value: str) -> str:
    return " ".join(value.split())


def _reviewer(manual: str) -> str:
    return _flat(manual.split("**Reviewer**", 1)[1].split("**Designer**", 1)[0])


def _implementer(manual: str) -> str:
    return _flat(manual.split("**Implementer and tester**", 1)[1])


def test_reviewer_evidence_is_one_rule_of_two_checks_on_every_supply() -> None:
    for _, supply in _SUPPLIES:
        reviewer = _reviewer(supply())
        # the review checks the tests the design names, not a unit test per decision.
        assert "Check only tests the design names as finishing conditions" in reviewer
        assert "a passing unit test per decision" not in reviewer
        assert "Write the commit and the test results in the body." in reviewer
        assert "A failure in an area this work does not touch: record it as a reflection on that area" in reviewer


def test_no_reviewer_clause_mentions_a_full_suite_run() -> None:
    for name, supply in _SUPPLIES:
        found = _FULL_RUN.findall(_reviewer(supply()))
        assert found == [], f"{name}: the reviewer section mentions a full-suite run: {found}"


def test_implementer_clause_no_longer_hands_the_full_suite_to_the_reviewer() -> None:
    for _, supply in _SUPPLIES:
        implementer = _implementer(supply())
        assert "never the full suite, even when asked to." in implementer
        assert "the reviewer runs it once" not in implementer
        assert "reviewer runs" not in implementer


def test_deleted_returned_counts_check_is_gone_and_the_steps_renumber() -> None:
    manual = _flat(warm_up_manual())
    assert "Check the returned `node_no`" not in manual
    assert "4. Run `export_to_backup` once" in manual
    assert "5. Run `export_to_backup`" not in manual
