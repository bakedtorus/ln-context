"""The dependency direction between the top-level packages of src (the lnctx split).

:data:`ALLOWED` names, for every package under ``src/``, the other ln packages it may import. The gate reads every
import of every module with ``ast`` — lazy imports inside functions and ``TYPE_CHECKING`` blocks included; nothing is
imported — and fails on three things:

* an import of an ln package the importing package's row does not allow (the file, the line and the imported name
  are in the message);
* a package under ``src/`` without a row, or a row without a package;
* a row that allows a package nothing imports any more — the table follows the code down, so a dependency that left
  cannot come back unseen.

The violation case is a success test: it builds a throwaway ``src/`` with a forbidden import and asserts
that the gate names that package, file, line and import, and that the clean tree it builds passes.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"

# Which ln packages each package may import. lnportableio and lnprofilehome are the base every side may read. The service
# (lncontextservice) stands on the core (lncontext), never the other way. lninstallbase is the installer framework, and
# only lninstaller, the whole installation, imports the module installers.
ALLOWED: dict[str, frozenset[str]] = {
    "lncontext": frozenset({"lnmpmc", "lnportableio", "lnsealedrecord"}),
    "lncontextservice": frozenset({"lncontext", "lninstallbase", "lnmpmc", "lnportableio", "lnprofilehome",
                                   "lnsealedrecord", "lnservicepattern", "lnsettings"}),
    "lnhermes": frozenset({"lncontext", "lncontextservice", "lninstallbase", "lnsettings"}),
    "lninstallbase": frozenset({"lnportableio"}),
    # lninstaller also runs the core's restore and recovery commands on their behalf.
    "lninstaller": frozenset({"lncontext", "lncontextservice", "lninstallbase"}),
    "lnmpmc": frozenset(),
    "lnportableio": frozenset(),
    "lnprofilehome": frozenset({"lnportableio"}),
    "lnsealedrecord": frozenset({"lnportableio"}),
    "lnservicepattern": frozenset({"lnmpmc"}),
    "lnsettings": frozenset({"lnportableio"}),
}

# Named crossings the rows do not allow, each held only until the step its reason names. A crossing
# here that the code no longer makes is a fault, and so is one the row already allows: either way the step has landed
# and the entry goes.
INTERIM_CROSSINGS: dict[tuple[str, str], str] = {}


@dataclass(frozen=True)
class CrossImport:
    """One import of another top-level package of src."""

    package: str
    path: str
    line: int
    imported: str

    @property
    def target(self) -> str:
        return self.imported.split(".")[0]


def packages_of(src: Path) -> set[str]:
    return {path.name for path in src.iterdir() if path.is_dir() and (path / "__init__.py").is_file()}


def cross_imports(src: Path) -> list[CrossImport]:
    packages = packages_of(src)
    found: list[CrossImport] = []
    for package in sorted(packages):
        for path in sorted((src / package).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    top = name.split(".")[0]
                    if top in packages and top != package:
                        found.append(CrossImport(package, path.relative_to(src).as_posix(), node.lineno, name))
    return found


def gate_faults(src: Path, allowed: dict[str, frozenset[str]],
                interim: dict[tuple[str, str], str] | None = None) -> list[str]:
    """Every way the tree under ``src`` disagrees with ``allowed`` and ``interim``, one sentence each; empty when it agrees."""
    interim = interim or {}
    packages = packages_of(src)
    faults = [f"{package}: a package under src without a row in ALLOWED" for package in sorted(packages - set(allowed))]
    faults += [f"{package}: a row in ALLOWED without a package under src" for package in sorted(set(allowed) - packages)]
    imports = cross_imports(src)
    for crossing in imports:
        if (crossing.path, crossing.imported) in interim:
            continue
        if crossing.package in allowed and crossing.target not in allowed[crossing.package]:
            faults.append(f"{crossing.package} may not import {crossing.target}: {crossing.path}:{crossing.line} "
                          f"imports {crossing.imported} (allowed: {sorted(allowed[crossing.package])})")
    made = {(crossing.path, crossing.imported): crossing for crossing in imports}
    for (path, imported), reason in sorted(interim.items()):
        interim_crossing = made.get((path, imported))
        if interim_crossing is None:
            faults.append(f"{path} no longer imports {imported} — remove the interim crossing ({reason})")
        elif interim_crossing.target in allowed.get(interim_crossing.package, frozenset()):
            faults.append(f"{path} imports {imported}, which the row of {interim_crossing.package} already allows — remove the "
                          f"interim crossing ({reason})")
    used = {(crossing.package, crossing.target) for crossing in imports if (crossing.path, crossing.imported) not in interim}
    for package, targets in sorted(allowed.items()):
        for target in sorted(targets - {target for (source, target) in used if source == package}):
            if package in packages:
                faults.append(f"{package}: ALLOWED lets it import {target}, which nothing in it imports — lower the row")
    return faults


INSTALLER_PACKAGE = "installer"


def installer_crossings(src: Path) -> list[str]:
    """Every import of one module installer by another, one sentence each.

    A module installer is the ``installer`` package of a top-level package (``lncontextservice.installer`` …). It stands on
    lninstallbase and may read any module the rows allow, but never another module's installer: only lninstaller, the
    whole installation, composes them.
    """
    faults: list[str] = []
    for crossing in cross_imports(src):
        parts = Path(crossing.path).parts
        imported = crossing.imported.split(".")
        if (len(parts) > 2 and parts[1] == INSTALLER_PACKAGE and len(imported) > 1
                and imported[1] == INSTALLER_PACKAGE):
            faults.append(f"{parts[0]}.{INSTALLER_PACKAGE} may not import another module's installer: "
                          f"{crossing.path}:{crossing.line} imports {crossing.imported}")
    return faults


def test_no_module_installer_imports_another() -> None:
    assert installer_crossings(SRC) == []


def test_the_installer_check_names_one_installer_importing_another(tmp_path: Path) -> None:
    src = tmp_path / "src"
    for package in ("lnone", "lntwo"):
        _write(src / package / "__init__.py", "")
        _write(src / package / "installer" / "__init__.py", "")
        _write(src / package / "installer" / "steps.py", "STEPS = ()\n")
    _write(src / "lnone" / "installer" / "uses.py", "from lntwo.steps_library import VALUE\n")
    assert installer_crossings(src) == []

    _write(src / "lnone" / "installer" / "crossing.py", "def late():\n    from lntwo.installer.steps import STEPS\n"
                                                         "    return STEPS\n")
    assert installer_crossings(src) == [
        "lnone.installer may not import another module's installer: lnone/installer/crossing.py:2 imports "
        "lntwo.installer.steps",
    ]


def test_every_package_imports_only_what_its_row_allows() -> None:
    assert gate_faults(SRC, ALLOWED, INTERIM_CROSSINGS) == []


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_the_gate_names_a_forbidden_import_and_passes_the_clean_tree(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "lnbase" / "__init__.py", "")
    _write(src / "lnbase" / "leaf.py", "VALUE = 1\n")
    _write(src / "lncore" / "__init__.py", "")
    _write(src / "lncore" / "user.py", "from lnbase.leaf import VALUE\n")
    rows = {"lnbase": frozenset(), "lncore": frozenset({"lnbase"})}
    assert gate_faults(src, rows) == []

    _write(src / "lnbase" / "upward.py", "def late():\n    from lncore.user import VALUE\n    return VALUE\n")
    assert gate_faults(src, rows) == [
        "lnbase may not import lncore: lnbase/upward.py:2 imports lncore.user (allowed: [])",
    ]


def test_the_gate_names_a_missing_row_and_a_row_wider_than_the_code(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "lnbase" / "__init__.py", "")
    _write(src / "lnnew" / "__init__.py", "")
    rows = {"lnbase": frozenset({"lnnew"}), "lngone": frozenset()}

    assert gate_faults(src, rows) == [
        "lnnew: a package under src without a row in ALLOWED",
        "lngone: a row in ALLOWED without a package under src",
        "lnbase: ALLOWED lets it import lnnew, which nothing in it imports — lower the row",
    ]


def test_an_interim_crossing_passes_while_it_is_made_and_is_named_once_it_is_not(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _write(src / "lnbase" / "__init__.py", "")
    _write(src / "lnbase" / "leaf.py", "VALUE = 1\n")
    _write(src / "lncore" / "__init__.py", "")
    _write(src / "lnbase" / "upward.py", "from lncore import user\n")
    _write(src / "lncore" / "user.py", "from lnbase.leaf import VALUE\n")
    rows = {"lnbase": frozenset(), "lncore": frozenset({"lnbase"})}
    interim = {("lnbase/upward.py", "lncore"): "until the split"}
    assert gate_faults(src, rows, interim) == []

    (src / "lnbase" / "upward.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert gate_faults(src, rows, interim) == [
        "lnbase/upward.py no longer imports lncore — remove the interim crossing (until the split)",
    ]


def test_an_interim_crossing_the_row_already_allows_is_named(tmp_path: Path) -> None:
    """A crossing held as interim after the rows came to allow it is a fault the gate names."""
    src = tmp_path / "src"
    _write(src / "lnbase" / "__init__.py", "")
    _write(src / "lnbase" / "leaf.py", "VALUE = 1\n")
    _write(src / "lncore" / "__init__.py", "")
    _write(src / "lncore" / "user.py", "from lnbase.leaf import VALUE\n")
    rows = {"lnbase": frozenset(), "lncore": frozenset({"lnbase"})}
    assert gate_faults(src, rows, {}) == []

    interim = {("lncore/user.py", "lnbase.leaf"): "until the split"}
    assert gate_faults(src, rows, interim) == [
        "lncore/user.py imports lnbase.leaf, which the row of lncore already allows — remove the interim crossing "
        "(until the split)",
        "lncore: ALLOWED lets it import lnbase, which nothing in it imports — lower the row",
    ]
