"""The verb a test's concept sentence is written with.

A new concept's ``verb_text`` is one word. A test that tells its concepts apart by a sentence of several words gives that
sentence here: its last word is the verb, and the words before it are one condition on the verb.
"""

from __future__ import annotations

from typing import Any, Dict


def concept_verb_parts(sentence: str) -> Dict[str, Any]:
    """``verb_text`` of *sentence*, and ``verb_qualifier_texts`` when words stand before its last one."""
    *before, verb = sentence.split()
    return {"verb_text": verb, **({"verb_qualifier_texts": [" ".join(before)]} if before else {})}
