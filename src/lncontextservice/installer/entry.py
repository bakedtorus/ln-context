"""entry — ``python -m lncontextservice.installer``: the ln-context service's part of the installation.

The global layer runs the service's steps only (:data:`~lncontextservice.installer.global_steps.GLOBAL_STEPS`); the
project layer is the same as the whole installation's (``project``). The whole installation is ``python -m
lninstaller``.
"""

from __future__ import annotations

from typing import Optional, Sequence

from lncontextservice.installer.global_steps import GLOBAL_STEPS
from lncontextservice.installer.project_layer import PROJECT_TITLE, next_layer, run_project
from lninstallbase.installer_names import CODEX_EXECUTABLE_ARGUMENT, INSTALLER_MODULE, PROJECT_VERB, REWIRE_ARGUMENT
from lninstallbase.installer_run import InstallerPlan, module_usage, run_installer

MODULE = "lncontextservice.installer"
TITLE = "ln-context service installer — the service's part of the global tools (once per machine)."
ACCEPTED = frozenset({REWIRE_ARGUMENT, CODEX_EXECUTABLE_ARGUMENT})

PLAN = InstallerPlan(
    global_title=TITLE, global_steps=GLOBAL_STEPS, accepted=ACCEPTED,
    usage=module_usage(MODULE, TITLE, (REWIRE_ARGUMENT, f"{CODEX_EXECUTABLE_ARGUMENT} PATH", PROJECT_VERB),
                       INSTALLER_MODULE),
    manual=next_layer, project_title=PROJECT_TITLE, project_layer=run_project)


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run_installer(PLAN, argv)


__all__ = ["PLAN", "main"]
