"""Installer verbs available to both full and direct installations."""
from typing import Sequence, TextIO

from lninstallbase.installer_names import PRUNE_INDEX_VERB, RECOVERY_VERB, RESTORE_VERB, STAGES_VERB


def _stages(argv: Sequence[str], sink: TextIO) -> int:
    from lncontextservice.stage_definition_cli import main as stages_main

    return stages_main(list(argv), sink=sink)


def _restore(argv: Sequence[str], sink: TextIO) -> int:
    from lncontext.archive.cli import main as archive_main

    return archive_main(["import", *argv], sink=sink)


def _recovery(argv: Sequence[str], sink: TextIO) -> int:
    from lncontext.recovery.cli import main as recovery_main

    return recovery_main(list(argv), sink=sink)


def _prune_index(argv: Sequence[str], sink: TextIO) -> int:
    from lncontextservice.installer.index_prune import main as prune_main

    return prune_main(list(argv), sink=sink)


STORE_COMMANDS = {STAGES_VERB: _stages, RESTORE_VERB: _restore, RECOVERY_VERB: _recovery,
                  PRUNE_INDEX_VERB: _prune_index}
