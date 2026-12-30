"""stage_definition_step — the installer's step «stage definition»: a store that writes its stages as names is moved to
stage ids.

Two layers call it. The **project layer** moves the store this project reads, and takes the person's answer
(``--stage-names product`` or ``--stage-names own``) for a chain that has the product's shape under other names. The
**global layer** moves every direct store of the project registry that needs no answer, and says which project has to
answer. A store directory with an external marker (``connection.json`` or ``managed_by.json``) is another server's: it
is never opened here, and the line says why and what to do.

A store is copied before it is moved (:func:`~lncontextservice.surface.store_stage_migration.migrate_site`), and every
refusal leaves the store and its directory as they were.

A run that starts a store from a template or moves a store's definition carries, on that store's line, the material
for the person: :func:`stage_explanation_note` asks the agent to explain the store's stages before the first project
work and to ask whether they fit, one line per stage (its name, its place, the first sentence of its guide), and the
commands that export and change them. A place with no store yet — a first install without
``--template`` — is the first install too: its line carries the same request for the stages the first session will
begin the store with, the product definition, and how to begin with others; every run before the store
exists carries it. A run that changes the definition of a store that is there carries nothing, and nothing asks again
later — declare_roles carries no consultation notice.

Module boundary: :func:`stage_definition_outcome` takes one directory and the answer; the layers build the
list of directories and turn the outcome into their own line and its manual lines.
"""

from __future__ import annotations

import json
import logging
from contextlib import nullcontext
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from lncontext.body.definition_templates import DEFAULT_TEMPLATE, template_names, template_of
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.schema import install_schema
from lncontext.body.stage_definition_migration import MigrationRefused, NamesNeedAnAnswer
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME, ANSWER_KEY
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_ownership import StoreAlreadyOwnedError, store_ownership
from lncontext.store.store_qualification import DOMAIN_FILE_NAME, STORE_FILE_NAME, external_store_refusal
from lncontextservice.stage_definition_names import COMMAND_LINES
from lncontextservice.surface.stage_guides import stage_summaries
from lncontextservice.surface.store_stage_migration import MigrationChangedRecords, migrate_site
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.installer_names import (
    INSTALLER_MODULE,
    PROJECT_VERB,
    STAGE_NAMES,
    STAGES_VERB,
    STAGE_NAMES_OWN,
    STAGE_NAMES_PRODUCT,
    TEMPLATE_ARGUMENT,
)
from lninstallbase.installer_run import GLOBAL_LAYER, GlobalRun, GlobalStep, contained
from lncontextservice.access.project_registry_file import MODE_DIRECT
from lnportableio.replacing_file import DURABILITY_FILE, replace_text

logger = logging.getLogger(__name__)

WHERE = "stage definition"
STAGE_DEFINITION_STEP_NAME = WHERE


def offered_templates() -> Tuple[Tuple[str, ...], str]:
    """The templates a new store may begin with, and the one it begins with when none is named."""
    return template_names(), DEFAULT_TEMPLATE


def answer_of(given: Optional[str]) -> Optional[bool]:
    """The argument's word as the answer — ``None`` when nothing was said."""
    return None if given is None else given == STAGE_NAMES_PRODUCT


def stage_definition_outcome(
    site: Path, answer: Optional[bool] = None, template: Optional[str] = None,
) -> InstallOutcome:
    """One store directory (module doc)."""
    where = f"{WHERE} {site}"
    external = external_store_refusal(site)
    if external is not None:
        logger.warning("stage definition — %s why=external_store", external)
        return InstallOutcome.skipped(where, external)
    if template is not None:
        return _started_from(where, site, template)
    if not (site / STORE_FILE_NAME).is_file():
        # 저장소가 아직 없는 처음 설치 — 첫 세션이 세울 제품 정의의 stage 를 설명하게 한다.
        note = first_install_stage_explanation_note(site)
        if (site / DOMAIN_FILE_NAME).is_file():
            # 막지 않는다 — 저장소는 첫 세션이나 template 이 세우고, 그때의 stage 는 그 정의의 것이다.
            logger.warning("stage definition — %s is beside a store that is not there yet; it is not read", site / DOMAIN_FILE_NAME)
            return InstallOutcome.skipped(
                where,
                f"no store file here; {DOMAIN_FILE_NAME} names stages and a new store does not read it. Ask the person "
                f"which stages this project wants: the new store begins with the default ones, or with "
                f"{TEMPLATE_ARGUMENT} <name>, and {'; '.join(COMMAND_LINES)} change them afterwards",
            ).with_manual(note)
        return InstallOutcome.skipped(where, "no store file here").with_manual(note)
    try:
        # The answer is the person's choice the next migration reads, so it is written only while this process owns
        # the store; a refused ownership leaves no answer file behind. migrate_site's own hold counts.
        with store_ownership(str(site / STORE_FILE_NAME)) if answer is not None else nullcontext():
            if answer is not None:
                _write_answer(site, answer)
            result = migrate_site(site, answer)
    except StoreAlreadyOwnedError as owned:
        logger.error("stage definition — the stages of %s were not moved: %s why=store_owned", site, owned)
        return InstallOutcome.failure(
            where, "the stages of this store were not moved: another process has it open; nothing was changed",
            cause=str(owned), action="end the session or server that has this store open, then run this command again")
    except NamesNeedAnAnswer as asked:
        logger.warning("stage definition — %s needs an answer: %s", site, asked)
        return InstallOutcome.different(
            where, "the stages of this store are not moved yet — it is the person's to say what they are",
            cause=str(asked),
            action=(
                f"ask the person: are these the product's stages under other names, or this store's own stages? Then "
                f"run `python3 -m {INSTALLER_MODULE} {PROJECT_VERB} {STAGE_NAMES} {STAGE_NAMES_PRODUCT}` (the product's, "
                f"so a merge with a store of the product's chain sees the same stages) or `… {STAGE_NAMES} "
                f"{STAGE_NAMES_OWN}` (its own) in that project; the answer cannot be changed afterwards"
            ),
        )
    except MigrationChangedRecords as changed:
        return InstallOutcome.failure(
            where, "the stages of this store were not moved, because moving them would change its records; nothing was "
            "changed", cause=str(changed),
            action="do not edit this store; this is a defect of ln-context, so report it with this run's log",
        )
    except MigrationRefused as refused:
        logger.error("stage definition — %s not moved: %s", site, refused)
        return InstallOutcome.failure(
            where, "the stages of this store were not moved; nothing was changed", cause=str(refused),
            action="correct what the cause names in this store's domain.json, then run this command again",
        )
    if not result.moved:
        return InstallOutcome.unchanged(where, "the store keeps its stage definition")
    domain_note = (
        f"; {DOMAIN_FILE_NAME} here is no longer read — the store holds the definition" if (site / DOMAIN_FILE_NAME).is_file()
        else ""
    )
    return InstallOutcome.wrote(
        where, f"{len(result.stage_names)} stages moved to ids; the store as it was is {result.copy}{domain_note}"
    ).with_manual(stage_explanation_note(site))


def _started_from(where: str, site: Path, template: str) -> InstallOutcome:
    """A new store with the definition of *template*; a store that has one is refused."""
    try:
        chosen = template_of(template)
    except KeyError as unknown:
        return InstallOutcome.failure(
            where, "the store was not started from a template", cause=str(unknown.args[0]),
            action=f"run this command again with {TEMPLATE_ARGUMENT} and one of: {', '.join(template_names())}",
        )
    if (site / STORE_FILE_NAME).exists():
        return InstallOutcome.failure(
            where, "the store was not started from a template: it has a definition already",
            cause="a template is what a new store begins with",
            action=f"change the definition there is: {'; '.join(COMMAND_LINES)}",
        )
    # A new store is written, so this process owns it while it does.
    try:
        with store_ownership(str(site / STORE_FILE_NAME)):
            connection = open_database(str(site / STORE_FILE_NAME))
            try:
                install_schema(connection, chosen.definition)
            finally:
                connection.close()
    except StoreAlreadyOwnedError as owned:
        logger.error("stage definition — %s why=store_owned", owned)
        return InstallOutcome.failure(
            where, "the store was not started from a template: another process owns it", cause=str(owned),
            action="end the process that has this store open, then run this command again")
    logger.info("stage definition — %s started from the template %s", site, template)
    return InstallOutcome.wrote(where, f"a new store with the definition of the template {template}").with_manual(
        stage_explanation_note(site))


def _stage_explanation_head(project: Path, definition: StageDefinition) -> Tuple[str, ...]:
    """The request and one line per stage of *definition*."""
    return (
        f"Before the first project work in {project}, explain this store's stages to the person and ask whether they "
        "fit the project:",
        *(f"  {one.name} ({one.place}) — {one.first_sentence}" for one in stage_summaries(definition)),
    )


def stage_explanation_note(site: Path) -> Tuple[str, ...]:
    """The manual lines for a store whose definition this run set (module doc)."""
    connection = open_database(str(site / STORE_FILE_NAME))
    try:
        latest = StageDefinitionStore(connection).latest()
    finally:
        connection.close()
    if latest is None:
        raise RuntimeError(f"{site / STORE_FILE_NAME} holds no stage definition after this step set one")
    project = site.parent
    command = f"python -m {INSTALLER_MODULE} {STAGES_VERB}"
    head = _stage_explanation_head(project, latest.definition)
    logger.info("stage definition — %s: the stages are explained to the person (%d stages)", site, len(head) - 1)
    return (
        *head,
        f"Full guides: {command} export --project {project}",
        f"To change them: {command} preview --project {project}, then {command} apply --project {project} "
        "--confirm <value>",
    )


def first_install_stage_explanation_note(site: Path) -> Tuple[str, ...]:
    """The manual lines for a place with no store yet: the stages the first session begins it with."""
    project = site.parent
    head = _stage_explanation_head(project, PRODUCT_DEFINITION)
    logger.info("stage definition — %s: no store yet; the stages it will begin with are explained (%d stages)", site,
                len(head) - 1)
    return (
        *head,
        f"To begin with other stages: python -m {INSTALLER_MODULE} {PROJECT_VERB} {TEMPLATE_ARGUMENT} <name> (one of: "
        f"{', '.join(template_names())})",
        f"After the store exists, change them with {STAGES_VERB} preview, then {STAGES_VERB} apply",
    )


def _write_answer(site: Path, answer: bool) -> None:
    """The person's answer beside the store — the side that moves the store reads it."""
    replace_text(site / ANSWER_FILE_NAME, json.dumps({ANSWER_KEY: answer}), durability=DURABILITY_FILE, mode=0o600)


def stage_definition_outcomes(sites: Sequence[Path]) -> Tuple[InstallOutcome, ...]:
    """One outcome per directory; another failure of one is its own line and the next runs."""
    def produce_for(site: Path) -> Callable[[], InstallOutcome]:
        return lambda: stage_definition_outcome(site)

    return tuple(contained(f"{WHERE} {site}", produce_for(site)) for site in sites)


def direct_sites(registry_directory: Optional[Path]) -> List[Path]:
    """The store directories of the registry's direct lines, each once."""
    from lncontextservice.access.project_registry import ProjectRegistry

    if registry_directory is None:
        return []
    found: List[Path] = []
    for entry in ProjectRegistry(registry_directory).entries():
        if entry.mode == MODE_DIRECT and entry.store_directory:
            site = Path(entry.store_directory).resolve()
            if site not in found:
                found.append(site)
    return found


def _global_outcomes(run: GlobalRun) -> Tuple[InstallOutcome, ...]:
    return stage_definition_outcomes(direct_sites(run.registry_directory))


STAGE_DEFINITION_STEP = GlobalStep(WHERE, _global_outcomes, separated=True)

__all__ = [
    "GLOBAL_LAYER",
    "STAGE_DEFINITION_STEP",
    "STAGE_DEFINITION_STEP_NAME",
    "answer_of",
    "direct_sites",
    "first_install_stage_explanation_note",
    "offered_templates",
    "stage_definition_outcome",
    "stage_explanation_note",
    "stage_definition_outcomes",
]
