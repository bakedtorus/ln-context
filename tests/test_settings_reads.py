"""The settings files of the settings areas are read by lnsettings only.

The gate computes, with ``ast`` and without importing anything:

1. the modules in ``src`` that declare a :class:`~lnsettings.settings_area.SettingsArea` — each must stand in
   :data:`AREA_FILES` with the constant that names its file, so a new area names its file here;
2. the modules outside :mod:`lnsettings` that name one of those files — through its constant (imported, or the
   declaring module itself) or, for a file name no other file shares, as a string literal — and call ``json.load`` or
   ``json.loads``. Such a module reads a settings file itself instead of through the area's reader; there must be none.

"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Dict, List, Mapping, Set, Tuple

SRC = Path(__file__).resolve().parents[1] / "src"

# The declaring module (path under src) → the module-level constant that names its file.
AREA_FILES: Mapping[str, str] = {
    "lncontextservice/body_limit_policy.py": "BODY_LIMIT_FILE_NAME",
    "lncontextservice/confrontation_policy.py": "POLICY_FILE_NAME",
    "lncontextservice/designer_asking_policy.py": "POLICY_FILE_NAME",
    "lncontextservice/hooks/reminder_policy.py": "POLICY_FILE_NAME",
    "lncontextservice/operational_space/log_retention.py": "SETTINGS_FILE_NAME",
    "lncontextservice/search_settings.py": "SEARCH_SETTINGS_FILE_NAME",
    "lncontextservice/surface/role_gate.py": "ROLE_POLICY_NAME",
}
# Areas whose layers are not files (a host-handed mapping): nothing to read but through the area.
MAPPING_AREAS = frozenset({
    "lnhermes/plugin_settings.py",  # the Hermes plugin entry of config.yaml, fetched through Hermes
})
# Names other programs' files share (Claude Code's ``settings.json``): matched through the constant only.
SHARED_NAMES = frozenset({"settings.json"})


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _module_name(relative: str) -> str:
    return relative.removesuffix(".py").replace("/", ".")


def _declares_an_area(tree: ast.Module) -> bool:
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "SettingsArea"
               for node in ast.walk(tree))


def _constant_value(tree: ast.Module, name: str) -> str:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return node.value.value
    raise AssertionError(f"no string constant {name}")


def _reads_json(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("load", "loads"):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "json":
                return True
    return False


def _names_a_settings_file(relative: str, tree: ast.Module, constants: Mapping[Tuple[str, str], str],
                           literals: Set[str]) -> List[str]:
    found: List[str] = []
    for (module, constant), file_name in constants.items():
        if relative == module:
            found.append(file_name)
            continue
        dotted = _module_name(module)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == dotted \
                    and any(alias.name == constant for alias in node.names):
                found.append(file_name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in literals:
            found.append(node.value)
    return sorted(set(found))


def settings_file_readers() -> Dict[str, List[str]]:
    constants = {(module, constant): _constant_value(_tree(SRC / module), constant)
                 for module, constant in AREA_FILES.items()}
    literals = set(constants.values()) - SHARED_NAMES
    readers: Dict[str, List[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        if relative.startswith("lnsettings/"):
            continue
        tree = _tree(path)
        if not _reads_json(tree):
            continue
        named = _names_a_settings_file(relative, tree, constants, literals)
        if named:
            readers[relative] = named
    return readers


def test_every_settings_area_names_its_file_here() -> None:
    declaring = {path.relative_to(SRC).as_posix() for path in sorted(SRC.rglob("*.py"))
                 if not path.relative_to(SRC).as_posix().startswith("lnsettings/") and _declares_an_area(_tree(path))}
    assert declaring == set(AREA_FILES) | MAPPING_AREAS, (declaring ^ (set(AREA_FILES) | MAPPING_AREAS))


def test_no_module_reads_a_settings_file_but_through_lnsettings() -> None:
    readers = settings_file_readers()
    assert readers == {}


def test_the_gate_names_a_module_that_reads_a_settings_file_itself(tmp_path: Path) -> None:
    """The gate's refusal, made on a module the test writes: it names the file the module reads."""
    constants = {("lncontextservice/search_settings.py", "SEARCH_SETTINGS_FILE_NAME"): "search_settings.json",
                 ("lnother/settings_area.py", "SETTINGS_FILE_NAME"): "settings.json"}
    reading = ast.parse("import json\nfrom lncontextservice.search_settings import SEARCH_SETTINGS_FILE_NAME\n"
                        "def read(home):\n    return json.loads((home / SEARCH_SETTINGS_FILE_NAME).read_text())\n")
    literal = ast.parse("import json\ndef read(home):\n    return json.load(open(home / 'search_settings.json'))\n")
    claude = ast.parse("import json\ndef read(home):\n    return json.loads((home / 'settings.json').read_text())\n")
    literals = {"search_settings.json"}
    assert _reads_json(reading) and _names_a_settings_file("x.py", reading, constants, literals) == [
        "search_settings.json"]
    assert _names_a_settings_file("x.py", literal, constants, literals) == ["search_settings.json"]
    assert _names_a_settings_file("x.py", claude, constants, literals) == []
