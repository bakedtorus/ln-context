"""The skill's generations.md says how to go from the generations to the waiting work of one (it took over HOW_TO_USE 2.1).

The four calls of the manual are run as they are written, with real numbers for the two placeholders, and the words
beside them are those of the tool descriptions.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from surface_stage import CONCEPT, SurfaceStage

from lncontext.interface_text import ENGLISH, text
from lncontextservice.surface.tool_catalog import build_catalog

ROOT = Path(__file__).resolve().parents[2]
HEAD = "**Which generation, which concept.**"


def _paragraph_and_calls() -> Tuple[str, List[Tuple[str, str]]]:
    section = (ROOT / "src/lncontext/skills/software-design/ln-context-plugin/references/generations.md").read_text(encoding="utf-8")
    paragraphs = section.split("\n\n")
    [at] = [index for index, one in enumerate(paragraphs) if one.startswith(HEAD)]
    block = paragraphs[at + 1].strip().strip("`").strip()
    rows = [tuple(part.strip() for part in line.split("→", 1)) for line in block.splitlines()]
    return paragraphs[at], [(call, words) for call, words in rows]


def _call(written: str, numbers: Dict[str, int]) -> Tuple[str, Dict[str, Any]]:
    node = ast.parse(written, mode="eval").body
    assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args
    return node.func.id, {
        str(one.arg): numbers[one.value.id] if isinstance(one.value, ast.Name) else ast.literal_eval(one.value)
        for one in node.keywords
    }


def test_the_paragraph_and_the_words_are_those_of_the_descriptions() -> None:
    paragraph, calls = _paragraph_and_calls()
    assert paragraph == (
        "**Which generation, which concept.** When several generations are active — parallel worktrees, each with its "
        "own module — the map without an origin may show work of another one. Go down one level at a time and give the "
        "number you chose:"
    )
    names = {"division_names": '["generation"]', "decision_names": '["concept"]'}
    expected = []
    for row in ("generations", "concept_tree", "waiting_of_generation", "waiting_of_concept"):
        given = {"generations": ("division_names",), "concept_tree": ("decision_names",)}.get(row, ())
        rendered = text(f"tool.best_practice_examples.{row}", ENGLISH, **{one: names[one] for one in given})
        expected.append(tuple(re.split(r" {3,}", rendered, maxsplit=1)))
    assert calls == expected


def test_the_four_calls_answer_as_they_are_written(stage: SurfaceStage) -> None:
    numbers = {"GENERATION_NO": stage.generation(), "CONCEPT_NO": stage.number_of("컨셉", CONCEPT)}
    tools = {tool.name: tool for tool in build_catalog(stage.assembly)}
    answers = []
    for written, _ in _paragraph_and_calls()[1]:
        name, arguments = _call(written, numbers)
        answer = tools[name].call(arguments)
        assert answer["ok"], (written, answer)
        answers.append(answer["result"])
    generations, concepts, of_generation, of_concept = answers
    assert [row["node_no"] for row in generations["rows"]] == [numbers["GENERATION_NO"]]
    assert [row["node_no"] for row in concepts["rows"]] == [numbers["CONCEPT_NO"]]
    for result in (of_generation, of_concept):
        assert [row["node_no"] for row in result["ready_rows"]] == [numbers["CONCEPT_NO"]]

