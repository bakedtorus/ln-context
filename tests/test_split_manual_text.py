"""The skill's changing-records.md carries the split paragraph and the two doors of the cap refusal.


The cap paragraph no longer asks for a sibling that carries what differs: it names the two doors, ``replaces_no``
for a rewrite in place and ``split_node_by_chunks`` for an over-wide parent, and the paragraph that follows the
replacement one describes the split itself — the exact-partition check, the children shared out, the retirement of
the half that has to go.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOPIC = ROOT / "src/lncontext/skills/software-design/ln-context-plugin/references/changing-records.md"


def _section_2_2() -> str:
    return TOPIC.read_text(encoding="utf-8")


def test_the_cap_paragraph_names_the_two_doors_instead_of_a_sibling() -> None:
    section = _section_2_2()
    cap = next(line for line in section.splitlines() if line.startswith("- **A parent that already holds eight children"))
    assert "`replaces_no`" in cap
    assert "`split_node_by_chunks`" in cap and "`next_tool`" in cap
    assert "`requirements`" not in cap
    assert "sibling of that parent" not in cap


def test_the_split_paragraph_states_the_partition_check_and_the_children() -> None:
    section = _section_2_2()
    split = next(line for line in section.splitlines() if line.startswith("- **An over-wide or mixed node**"))
    assert "`split_node_by_chunks`" in split
    assert "character for character" in split
    assert "`chunks_not_partition`" in split and "`children_not_partition`" in split
    assert "`successor_child_nos`" in split and "`sibling_child_nos`" in split
    assert "`expected_body_text`" in split
    assert "`supersede_node_by_newer_leaf`" in split

