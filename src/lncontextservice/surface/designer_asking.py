"""설계자가 사람에게 올리는 법 — 역할 선언의 답이 싣는 정책의 값과 글.

쥔 역할이 설계자의 stage를 쓰면 정책의 두 값과 그 값의 글을 싣는다. stage 의 안내 글과 따로라 사용자 지정 글과
template 의 저장소도 같은 글을 받고, 정책이 바뀌어도 안내 글의 digest 는 그대로다. 앞의 문장은 값과 상관없이 언제나 나간다.

모듈 경계: 정책과 정의와 쥔 역할을 명시 인자로 받는다. 파일을 읽지 않고, 문맥에 한 번만 싣는 일은 부르는 쪽의 장부가 진다.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, Mapping

from lncontext.body.designer_stages import designer_stages
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.role_table import RoleSet
from lncontext.interface_text import text
from lncontextservice.designer_asking_policy import DesignerAskingPolicy

# 선언의 답이 싣는 칸.
DESIGNER_ASKING_POLICY = "designer_asking_policy"


def designs(process: ProcessDefinition, roles: RoleSet) -> bool:
    """쥔 역할이 설계자의 stage 를 하나라도 쓰는가 — 아니면 정책을 읽을 일이 없다."""
    return bool(set(roles.writes) & set(designer_stages(process)))


def asking_text(policy: DesignerAskingPolicy) -> str:
    """언제나 지킬 문장, 언제 올리나의 문장, 무엇을 인가로 보나의 문장 — 이 차례다."""
    return " ".join((
        text("tool.designer_asking_policy.always"),
        text(f"tool.designer_asking_policy.ask_when.{policy.ask_when}"),
        text(f"tool.designer_asking_policy.approval_when.{policy.approval_when}"),
    ))


def asking_row(policy: DesignerAskingPolicy) -> Dict[str, Any]:
    """응답이 싣는 꼴 — 두 값과 글."""
    return {"ask_when": policy.ask_when, "approval_when": policy.approval_when, "text": asking_text(policy)}


def asking_address(row: Mapping[str, Any]) -> str:
    """문맥의 장부가 이 글을 기억하는 자리 — 값이 바뀌면 다시 나간다."""
    content = f"{row['ask_when']}\n{row['approval_when']}\n{row['text']}"
    return "designer_asking_policy:" + hashlib.sha256(content.encode("utf-8")).hexdigest()


__all__ = ["DESIGNER_ASKING_POLICY", "asking_address", "asking_row", "asking_text", "designs"]
