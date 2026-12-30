"""정의의 명령의 이름 — 명령과, 명령을 안내하는 글이 함께 읽는 잎."""

from __future__ import annotations

from typing import Tuple

MODULE = "lncontextservice.stage_definition_cli"
VERB_EXPORT, VERB_PREVIEW, VERB_APPLY = "export", "preview", "apply"
COMMAND_LINES: Tuple[str, ...] = (
    f"python3 -m {MODULE} {VERB_EXPORT}",
    f"python3 -m {MODULE} {VERB_PREVIEW}",
    f"python3 -m {MODULE} {VERB_APPLY} --confirm <value>",
)

__all__ = ["COMMAND_LINES", "MODULE", "VERB_APPLY", "VERB_EXPORT", "VERB_PREVIEW"]
