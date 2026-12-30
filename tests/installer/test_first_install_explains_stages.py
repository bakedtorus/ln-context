"""Review evidence for the stage explanation chain.

At the first install the agent is asked to explain the store's stages to the person. The installer puts the request in the
manual section of a run that starts a store from a template or moves a store's definition. A first install of a project
without ``--template`` starts no store (the first session does, with the default definition), so its run carries no
request, and declare_roles no longer carries the notice either: the default first install is explained nowhere.

The case below is that default first install. It was a strict xfail until the design had a run with no store
yet ask for the explanation of the stages the first session begins the store with; it now passes as it is.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.output_sections import MANUAL_TITLE, RESULTS_TITLE

HEAD = "explain this store's stages to the person and ask whether they fit the project:"


def test_a_first_install_without_a_template_asks_that_the_stages_be_explained(tmp_path: Path) -> None:
    site = tmp_path / "project"
    site.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(site), check=True, capture_output=True)
    sink = io.StringIO()

    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")

    text = sink.getvalue()
    assert code == 0, text
    after = text.partition(f"\n{RESULTS_TITLE}\n")[2].partition(f"\n{MANUAL_TITLE}\n")[2]
    assert HEAD in after, after
