"""The draft doors' descriptions carry the fixed body cap and no query window.

The three doors that take a final body — ``create_draft``, ``modify_and_commit_draft`` and
``modify_and_commit_draft_as_verdict`` — say the body limit with the summary not counted, and none speaks of the query
window refusal or the former window-exceeded notice. The descriptions are read as a server advertises them before
it meets a store (default_catalog): that advertisement states the store's limit, 900 unless its body_limit.json sets
another, not a number; a catalog built on a store states that store's number (test_project_body_limit).
"""

from __future__ import annotations

import re

import pytest

from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontextservice.surface.tool_catalog import default_catalog

BODY_DOORS = ("create_draft", "modify_and_commit_draft", "modify_and_commit_draft_as_verdict")
# What the doors no longer say: the query window, its refusal and its notice.
WINDOW_WORDS = re.compile(r"query window|query_window|index window|body_over_index_window", re.IGNORECASE)


def _advertised() -> dict[str, str]:
    return {spec.name: spec.advertised()["description"] for spec in default_catalog()}


@pytest.mark.parametrize("door", BODY_DOORS)
def test_the_door_says_the_fixed_body_cap_with_the_summary_apart(door: str) -> None:
    description = _advertised()[door]
    assert (f"at most the store's body limit ({BODY_MAX_CHARS_DEFAULT} characters unless its body_limit.json sets "
            "another; a refusal names it in expected.max_chars) (the summary is not counted)") in description


@pytest.mark.parametrize("door", BODY_DOORS)
def test_the_door_says_nothing_of_a_query_window(door: str) -> None:
    assert WINDOW_WORDS.findall(_advertised()[door]) == []


def test_the_window_words_are_caught_where_they_stand() -> None:
    """The pattern bites: the removed wording is found in a text that carries it."""
    assert WINDOW_WORDS.findall("the query window refuses a body past it (body_over_index_window)") == [
        "query window", "body_over_index_window"]
