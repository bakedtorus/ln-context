"""hook_gate — the text the ``ln-context-hook`` launcher runs before Python.

Two checks stand in front of every hook process:

* **the global gate** — only a hook command written with :data:`GLOBAL_FLAG` (the user-level hook groups the global
  layer writes) runs a hook module. A command without it is a project-level entry an earlier installer
  wrote into a repository's ``.claude/settings.json``; on a machine whose launcher carries this gate, the same hooks
  stand in the user settings, so that entry ends at once and the hooks never run twice.
* **the fast fail** — unless the module runs without a store (:func:`storeless_modules`), the launcher looks only at
  the two places store discovery looks: ``.ln_context`` at the hook's directory (``CLAUDE_PROJECT_DIR``
  when set, else the working directory) and at the working directory, then ``.ln_context`` beside the git common
  directory when git names one ending in ``/.git``. Nothing there means no store can be reached, so the launcher ends
  with 0 before Python starts. Any other git answer (a submodule, a separate git directory) is not judged here — the
  module runs and decides. An entry that is a dangling link still counts as present, so discovery reports it loudly.

The checks read neither stdin nor the environment beyond ``CLAUDE_PROJECT_DIR`` and ``PWD``/``%CD%``.

Module boundary: text builders only, given the storeless module names as an argument; :mod:`.launcher_wiring` computes
those names from the hook tables and :mod:`.wiring_intent` puts the text in front of the launcher's exec line.
"""

from __future__ import annotations

import importlib
import logging
from typing import Iterable, List, Tuple

logger = logging.getLogger(__name__)

# The word a user-level hook command carries right after the launcher name.
GLOBAL_FLAG = "--global"
# The marker a hook module sets when it runs without a store (its main passes without_store to run_hook).
STORELESS_MARK = "RUNS_WITHOUT_STORE"


def storeless_modules(modules: Iterable[str]) -> Tuple[str, ...]:
    """The hook modules among *modules* that declare :data:`STORELESS_MARK`."""
    found: List[str] = []
    for name in dict.fromkeys(modules):
        module = importlib.import_module(name)
        if getattr(module, STORELESS_MARK, False) is True:
            found.append(name)
    return tuple(dict.fromkeys(found))


def _sh_word(module: str) -> str:
    if not all(character.isalnum() or character in "._" for character in module):
        raise ValueError(f"a hook module name the launcher cannot match safely: {module!r}")
    return module


def sh_gate(storeless: Iterable[str]) -> str:
    """The POSIX launcher lines that stand between its comment and its ``exec`` line."""
    names = tuple(_sh_word(name) for name in storeless)
    passes = f'  {"|".join(names)}) ;;\n' if names else ""
    return (
        "# Only a hook command written with --global runs a module: the user settings carry the hooks;\n"
        "# an older project entry without it ends here, so the hooks never run twice.\n"
        f'if [ "$1" != "{GLOBAL_FLAG}" ]; then exit 0; fi\n'
        "shift\n"
        "# Fast fail: no .ln_context here or beside the git common directory means no store.\n"
        'case "$1" in\n'
        f"{passes}"
        "  *)\n"
        '    d="${CLAUDE_PROJECT_DIR:-$PWD}"\n'
        '    if [ ! -e "$d/.ln_context" ] && [ ! -L "$d/.ln_context" ] && [ ! -e "$PWD/.ln_context" ] '
        '&& [ ! -L "$PWD/.ln_context" ]; then\n'
        '      c=$(git -C "$d" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || exit 0\n'
        '      case "$c" in\n'
        '        */.git) m="${c%/.git}"; [ -e "$m/.ln_context" ] || [ -L "$m/.ln_context" ] || exit 0 ;;\n'
        "      esac\n"
        "    fi\n"
        "    ;;\n"
        "esac\n"
    )


def cmd_gate(storeless: Iterable[str]) -> str:
    """The Windows launcher lines in front of its command line (CRLF), ending with the arguments in ``LN_HOOK_ARGS``.

    Not run on Windows yet: it follows the POSIX gate line by line (전역 규칙 — 미시험 플랫폼도 초안은 만든다).
    """
    names = tuple(_sh_word(name) for name in storeless)
    lines = [
        "rem Only a hook command written with --global runs a module; fast fail.",
        f'if not "%~1"=="{GLOBAL_FLAG}" exit /b 0',
        "setlocal",
        'set "LN_HOOK_ARGS=%*"',
        f'set "LN_HOOK_ARGS=%LN_HOOK_ARGS:*{GLOBAL_FLAG} =%"',
        *(f'if "%~2"=="{name}" goto ln_hook_run' for name in names),
        'set "LN_HOOK_DIR=%CLAUDE_PROJECT_DIR%"',
        'if not defined LN_HOOK_DIR set "LN_HOOK_DIR=%CD%"',
        'if exist "%LN_HOOK_DIR%\\.ln_context" goto ln_hook_run',
        'if exist "%CD%\\.ln_context" goto ln_hook_run',
        'set "LN_HOOK_COMMON="',
        'for /f "delims=" %%c in (\'git -C "%LN_HOOK_DIR%" rev-parse --path-format=absolute --git-common-dir '
        "2^>nul') do set \"LN_HOOK_COMMON=%%c\"",
        "if not defined LN_HOOK_COMMON exit /b 0",
        'if /i not "%LN_HOOK_COMMON:~-5%"=="/.git" goto ln_hook_run',
        'if exist "%LN_HOOK_COMMON:~0,-5%\\.ln_context" goto ln_hook_run',
        "exit /b 0",
        ":ln_hook_run",
    ]
    return "".join(f"{line}\r\n" for line in lines)


__all__ = ["GLOBAL_FLAG", "STORELESS_MARK", "cmd_gate", "sh_gate", "storeless_modules"]
