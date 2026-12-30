"""installer_names — the installer's command and argument names, gathered in one place.

The whole installation, the service's installer and the action lines that tell an agent what to run again read these
names here. A name written again where it is used goes stale the day it changes; a new installer argument is added
here and read from here.

Module boundary: standard library and :mod:`lninstallbase.installer_help_topics` (the topic table help_command checks).
"""

from __future__ import annotations

from typing import Tuple

# The whole installation's module — ``python -m lninstaller`` is the global layer, with PROJECT_VERB the project
# layer. Every line that tells someone to run the installer again names this module.
INSTALLER_MODULE = "lninstaller"

# The one verb that opens the project layer. No verb = the global layer.
PROJECT_VERB = "project"

# The help verb: alone it prints the first level, with a topic that topic's details.
HELP_VERB = "help"

# The verbs the installer runs on behalf of another command, with the same arguments.
STAGES_VERB = "stages"        # lncontextservice.stage_definition_cli — export, preview, apply
RESTORE_VERB = "restore"      # lncontext.archive.cli import — pours a backup into an empty store
RECOVERY_VERB = "recovery"    # lncontext.recovery.cli — add-source for the recovery merge
PRUNE_INDEX_VERB = "prune-index"  # lncontextservice.installer.index_prune — removes old index generations
DELEGATED_VERBS: Tuple[str, ...] = (STAGES_VERB, RESTORE_VERB, RECOVERY_VERB, PRUNE_INDEX_VERB)

# --- global layer -------------------------------------------------------------------------------------------------

# Rewrite the wiring with the interpreter and the source this run uses.
REWIRE_ARGUMENT = "--rewire"
# An explicit Codex CLI path instead of a PATH search.
CODEX_EXECUTABLE_ARGUMENT = "--codex-executable"

# --- project layer ------------------------------------------------------------------------------------------------

# 사람이 의도를 말하는 낱말 — 모두 명시적이고, 본 체크아웃이 아닌 자리에서는 하나가 반드시 온다.
USE_MAIN_STORE = "--use-main-store"
MAKE_OWN_STORE = "--make-own-store"
CHOICE_ARGUMENTS: Tuple[str, ...] = (USE_MAIN_STORE, MAKE_OWN_STORE)
# 셋째 말하기 — 경로 하나를 데리고 와서 그 저장소로 잇는 redirect 를 쓴다(:mod:`~lncontextservice.installer.use_store`).
USE_STORE = "--use-store"
# 등록부의 [different] 에 사람이 주는 답 — 둘 가운데 하나만 온다.
AS_NEW_COPY = "--as-new-copy"
MOVE_FROM_OLD_PLACE = "--move-from-old-place"
REGISTRY_ANSWERS: Tuple[str, ...] = (AS_NEW_COPY, MOVE_FROM_OLD_PLACE)
# 제품과 모양이 같은 chain 의 이름에 사람이 주는 답 — 낱말 하나를 데리고 온다.
STAGE_NAMES = "--stage-names"
STAGE_NAMES_PRODUCT = "product"
STAGE_NAMES_OWN = "own"
# 새 저장소가 고르는 정의의 template.
TEMPLATE_ARGUMENT = "--template"
STAGE_NAMES_ANSWERS: Tuple[str, ...] = (STAGE_NAMES_PRODUCT, STAGE_NAMES_OWN)


def help_command(topic: str) -> str:
    """The command that prints one help topic — every sentence that sends a reader to the installer's help builds it here.

    A topic outside the table is a ValueError, so a sentence cannot point at a topic that does not exist.
    """
    from lninstallbase.installer_help_topics import help_topic  # 표 하나를 읽는다 — 모듈 머리의 순환을 피한다.

    return f"python -m {INSTALLER_MODULE} {HELP_VERB} {help_topic(topic).name}"


__all__ = [
    "AS_NEW_COPY",
    "CHOICE_ARGUMENTS",
    "CODEX_EXECUTABLE_ARGUMENT",
    "DELEGATED_VERBS",
    "HELP_VERB",
    "INSTALLER_MODULE",
    "MAKE_OWN_STORE",
    "MOVE_FROM_OLD_PLACE",
    "PROJECT_VERB",
    "PRUNE_INDEX_VERB",
    "RECOVERY_VERB",
    "REGISTRY_ANSWERS",
    "RESTORE_VERB",
    "REWIRE_ARGUMENT",
    "STAGE_NAMES",
    "STAGE_NAMES_ANSWERS",
    "STAGE_NAMES_OWN",
    "STAGE_NAMES_PRODUCT",
    "STAGES_VERB",
    "TEMPLATE_ARGUMENT",
    "USE_MAIN_STORE",
    "USE_STORE",
    "help_command",
]
