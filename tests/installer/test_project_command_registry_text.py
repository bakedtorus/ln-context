"""The project command's two manuals say it writes the store's registry row: ``help project`` and the
global layer's last paragraph."""

from __future__ import annotations

from lncontextservice.installer.project_layer import next_layer
from lninstallbase.installer_help_topics import help_topic
from lninstallbase.locations import InstallerLocations


def test_help_project_lists_the_registry_row_among_what_it_writes() -> None:
    details = help_topic("project").details()
    writes = " ".join(details[details.index("What it writes:"):].split("\n\n", 1)[0].split())
    row = writes.split("project_registry.json", 1)[1]
    assert "the project's name and store directory" in row


def test_the_global_layer_s_last_paragraph_lists_the_registry_row() -> None:
    text = " ".join("\n".join(next_layer(InstallerLocations.from_runtime())).split())
    row = text.split(" 6) ", 1)[1].split("Away from the main checkout", 1)[0]
    assert "project_registry.json" in row
