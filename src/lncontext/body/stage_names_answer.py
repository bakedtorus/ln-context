"""stage_names_answer — 모양이 제품과 같고 이름이 다른 chain 에 대한 사람의 답, 저장소 옆의 파일 하나.

설치기가 적고, 저장소를 옮기는 쪽(이행)과 옛 백업을 붓는 쪽이 이 자리 하나에서 읽는다.

모듈 경계: 표준 라이브러리와 파일 읽기만 쓴다. 답을 어떻게 쓰는지는 계획
(:func:`~lncontext.body.stage_definition_migration.plan_for_names`)이 진다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from lnportableio.text_file import read_text

ANSWER_FILE_NAME = "stage_names_answer.json"
ANSWER_KEY = "takes_product_chain"


class StageNamesAnswerUnreadable(ValueError):
    """답 파일이 있는데 꼴이 틀리다."""


def answer_beside(site: Path) -> Optional[bool]:
    """적힌 답 — 없으면 ``None``, 있는데 꼴이 틀리면 :class:`StageNamesAnswerUnreadable`(물은 적 없는 것으로 접지 않는다)."""
    path = site / ANSWER_FILE_NAME
    if not path.is_file():
        return None
    try:
        values = json.loads(read_text(path))
    except ValueError as broken:
        raise StageNamesAnswerUnreadable(f"{path} is not JSON: {broken}") from broken
    if not isinstance(values, dict) or not isinstance(values.get(ANSWER_KEY), bool):
        raise StageNamesAnswerUnreadable(f"{path} has to be {{\"{ANSWER_KEY}\": true or false}}")
    return bool(values[ANSWER_KEY])


__all__ = ["ANSWER_FILE_NAME", "ANSWER_KEY", "StageNamesAnswerUnreadable", "answer_beside"]
