"""claude_prompt_recall — the ``UserPromptSubmit`` command of Claude Code: its host name only."""

from lncontextservice.hooks.prompt_recall import answer_prompt_submit
from lncontextservice.caller_names import CLAUDE_NAMESPACE

if __name__ == "__main__":
    raise SystemExit(answer_prompt_submit(CLAUDE_NAMESPACE))
