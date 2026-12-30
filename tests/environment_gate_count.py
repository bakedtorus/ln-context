"""The counts behind the environment gate, read from the AST of the test tree.

Three counts, each a list of ``(line, kind)`` per file:

* :func:`hand_written_skips` — skips that judge the platform by hand instead of through the vocabulary: a
  ``skipif`` whose condition reads the platform (``os.name``, ``sys.platform``, ``hasattr(os, …)``,
  ``shutil.which`` …), a ``pytest.skip`` under an ``if`` that does, and any ``pytest.importorskip``.
* :func:`unguarded_platform_uses` — names that exist on one side only (POSIX: ``os.geteuid``, ``os.setsid``,
  ``signal.SIGKILL``, ``socket.AF_UNIX``, ``pass_fds``, ``fcntl`` …; Windows: ``msvcrt``, ``winreg``, ``_winapi``,
  ``ctypes.windll`` …), the fixed ``/tmp``, POSIX permission bits read from ``st_mode``, and symbolic links made
  by a test, used where no marker, ``skip_unless`` or platform branch stands over them.
* :func:`malformed_requirements` — an environment marker or ``skip_unless`` naming a name outside the vocabulary,
  or without a reason string.

A use stands under a guard when an enclosing test, class or module carries ``environment(…)`` whose names restrict
it to platforms where that use exists (or names its capability, ``symlink_privilege`` for links), when the
module or the enclosing function calls ``skip_unless`` with such names, when an enclosing ``if``, conditional
expression or ``while`` reads the platform, or when an enclosing ``try`` catches the ``AttributeError`` /
``ImportError`` a missing name raises (``OSError`` too, for links). Nothing is imported from the files read, so
names spelled in docstrings are not counted. The vocabulary files are not counted: judging the platform is
their work; nor is the sqlite closing gate, whose material is the fixed ``/tmp`` it looks for.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, FrozenSet, Iterator, List, Optional, Sequence, Set, Tuple

import environment_requirements as vocabulary

Finding = Tuple[int, str]

# The vocabulary and these counts judge the platform; the sqlite closing gate looks for the fixed /tmp itself
# what they name is their material, not a use.
NOT_COUNTED = frozenset({"environment_requirements.py", "environment_plugin.py", "environment_gate_count.py",
                         "test_sqlite_connection_closing_gate.py"})

PLATFORM_READ = re.compile(
    r"\bos\.name\b|\.name\s*[!=]=\s*['\"](?:nt|posix)['\"]|\bsys\.platform\b|\bplatform\.(?:system|machine|uname)\b"
    r"|\bhasattr\(\s*(?:os|socket|signal|select|subprocess|termios|fcntl|ctypes|msvcrt)\s*,"
    r"|\bshutil\.which\b|\bgeteuid\b|\bgetuid\b|\brunning_on_windows\b|\b(?:ON|IS)_(?:WINDOWS|POSIX)\b"
    r"|\bwindows_flag\b")


@dataclass(frozen=True)
class _UseKind:
    """A family of one-sided names: where they exist, and the capability that also covers them."""

    label: str
    platforms: FrozenSet[str]
    capability: Optional[str] = None
    caught_by: FrozenSet[str] = frozenset({"AttributeError", "ImportError", "ModuleNotFoundError"})


POSIX_USE = _UseKind("POSIX", vocabulary.POSIX_PLATFORMS)
WINDOWS_USE = _UseKind("Windows", vocabulary.WINDOWS_PLATFORMS)
SYMLINK_USE = _UseKind("symlink", vocabulary.POSIX_PLATFORMS, capability="symlink_privilege",
                       caught_by=frozenset({"OSError", "NotImplementedError"}))

_POSIX_ATTRIBUTES: Dict[str, FrozenSet[str]] = {
    "os": frozenset({
        "geteuid", "getuid", "getegid", "getgid", "setsid", "setpgid", "getpgid", "getpgrp", "getsid", "killpg",
        "waitid", "fork", "forkpty", "mkfifo", "WNOHANG", "WEXITED", "WNOWAIT", "P_PID", "O_NOFOLLOW",
    }),
    "signal": frozenset({
        "SIGKILL", "SIGSTOP", "SIGCONT", "SIGHUP", "SIGUSR1", "SIGUSR2", "SIGALRM", "SIGCHLD", "SIGQUIT",
        "SIGPIPE", "SIGTSTP", "SIGWINCH", "SIGTTIN", "SIGTTOU", "alarm", "setitimer", "pthread_kill",
        "pthread_sigmask", "siginterrupt", "ITIMER_REAL",
    }),
    "socket": frozenset({"AF_UNIX"}),
}
_WINDOWS_ATTRIBUTES: Dict[str, FrozenSet[str]] = {
    "ctypes": frozenset({"windll", "WinDLL", "WINFUNCTYPE", "WinError", "GetLastError"}),
    "signal": frozenset({"CTRL_C_EVENT", "CTRL_BREAK_EVENT"}),
    "subprocess": frozenset({"CREATE_NO_WINDOW", "CREATE_NEW_PROCESS_GROUP", "STARTUPINFO",
                             "CREATE_BREAKAWAY_FROM_JOB", "DETACHED_PROCESS"}),
    "os": frozenset({"startfile"}),
}
_POSIX_MODULES = frozenset({"pty", "fcntl", "termios", "resource", "pwd", "grp", "tty", "posix"})
_WINDOWS_MODULES = frozenset({"msvcrt", "winreg", "_winapi", "winsound"})
_POSIX_KEYWORDS = frozenset({"pass_fds", "preexec_fn"})


def _python_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" not in path.parts and path.name not in NOT_COUNTED:
            yield path


def _parents(tree: ast.AST) -> Dict[ast.AST, ast.AST]:
    parents: Dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _ancestors(node: ast.AST, parents: Dict[ast.AST, ast.AST]) -> Iterator[ast.AST]:
    while node in parents:
        node = parents[node]
        yield node


def _call_name(call: ast.Call) -> str:
    return ast.unparse(call.func)


def _reads_platform(expression: ast.expr) -> bool:
    return PLATFORM_READ.search(ast.unparse(expression)) is not None


def _docstrings(tree: ast.AST) -> Set[ast.AST]:
    found: Set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                found.add(first.value)
    return found


def _is_environment_marker(call: ast.Call) -> bool:
    return _call_name(call).endswith("mark.environment")


def _is_skip_unless(call: ast.Call) -> bool:
    return _call_name(call).split(".")[-1] == "skip_unless"


def _requirement_names(call: ast.Call) -> List[str]:
    return [arg.value for arg in call.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]


def _marker_calls(expression: ast.expr) -> Iterator[ast.Call]:
    for node in ast.walk(expression):
        if isinstance(node, ast.Call) and _is_environment_marker(node):
            yield node


def _module_names(tree: ast.Module) -> List[List[str]]:
    """The requirement sets the module itself stands under (``pytestmark``, top-level ``skip_unless``)."""
    sets: List[List[str]] = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "pytestmark" for target in statement.targets):
            sets.extend(_requirement_names(call) for call in _marker_calls(statement.value))
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) \
                and _is_skip_unless(statement.value):
            sets.append(_requirement_names(statement.value))
    return sets


def _scope_names(scope: ast.AST) -> List[List[str]]:
    """The requirement sets a function or class stands under (its markers, a ``skip_unless`` in its body)."""
    sets: List[List[str]] = []
    for decorator in getattr(scope, "decorator_list", []):
        sets.extend(_requirement_names(call) for call in _marker_calls(decorator))
    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for statement in ast.walk(scope):
            if isinstance(statement, ast.Call) and _is_skip_unless(statement):
                sets.append(_requirement_names(statement))
    return sets


def _covers(names: Sequence[str], kind: _UseKind) -> bool:
    known = [name for name in names if name in vocabulary.REQUIREMENTS]
    if not known:
        return False
    if kind.capability is not None and kind.capability in known:
        return True
    return vocabulary.platforms_of(known) <= kind.platforms


def _catches(handler: ast.ExceptHandler, kind: _UseKind) -> bool:
    if handler.type is None:
        return True
    caught = {ast.unparse(one).split(".")[-1] for one in
              (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])}
    return bool(caught & (kind.caught_by | {"Exception", "BaseException"}))


def _guarded(node: ast.AST, kind: _UseKind, parents: Dict[ast.AST, ast.AST], module_sets: List[List[str]]) -> bool:
    if any(_covers(names, kind) for names in module_sets):
        return True
    child = node
    for ancestor in _ancestors(node, parents):
        if isinstance(ancestor, (ast.If, ast.IfExp, ast.While)) and _reads_platform(ancestor.test):
            return True
        if isinstance(ancestor, ast.Try) and child in ancestor.body \
                and any(_catches(handler, kind) for handler in ancestor.handlers):
            return True
        if isinstance(ancestor, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and any(_covers(names, kind) for names in _scope_names(ancestor)):
            return True
        child = ancestor
    return False


def _uses(tree: ast.Module, docstrings: Set[ast.AST]) -> Iterator[Tuple[ast.AST, _UseKind, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            owner, name = node.value.id, node.attr
            if name in _POSIX_ATTRIBUTES.get(owner, frozenset()):
                yield node, POSIX_USE, f"{owner}.{name}"
            elif name in _WINDOWS_ATTRIBUTES.get(owner, frozenset()):
                yield node, WINDOWS_USE, f"{owner}.{name}"
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [alias.name.split(".")[0] for alias in node.names] if isinstance(node, ast.Import) \
                else [(node.module or "").split(".")[0]]
            for module in modules:
                if module in _POSIX_MODULES:
                    yield node, POSIX_USE, f"import {module}"
                elif module in _WINDOWS_MODULES:
                    yield node, WINDOWS_USE, f"import {module}"
        elif isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in _POSIX_KEYWORDS:
                    yield node, POSIX_USE, f"{keyword.arg}="
            called = _call_name(node)
            if called.endswith(".symlink_to") or called == "os.symlink":
                yield node, SYMLINK_USE, called.split(".")[-1]
            if called.split(".")[-1] == "S_IMODE":
                yield node, POSIX_USE, "S_IMODE"
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd) \
                and "st_mode" in ast.unparse(node.left) and isinstance(node.right, ast.Constant):
            yield node, POSIX_USE, "st_mode &"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings \
                and (node.value == "/tmp" or node.value.startswith("/tmp/")):
            yield node, POSIX_USE, "/tmp"


def _parsed(path: Path) -> ast.Module:
    return ast.parse(path.read_bytes().decode("utf-8"), filename=str(path))


def _name(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def hand_written_skips(root: Path) -> Dict[str, List[Finding]]:
    found: Dict[str, List[Finding]] = {}
    for path in _python_files(root):
        tree = _parsed(path)
        parents = _parents(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called = _call_name(node)
            kind: Optional[str] = None
            if called.endswith(".skipif") and node.args and _reads_platform(node.args[0]):
                kind = "skipif on the platform"
            elif called.endswith("importorskip"):
                kind = "importorskip"
            elif called in ("pytest.skip", "skip") and any(
                    isinstance(ancestor, (ast.If, ast.IfExp)) and _reads_platform(ancestor.test)
                    for ancestor in _ancestors(node, parents)):
                kind = "pytest.skip under a platform branch"
            if kind is not None:
                found.setdefault(_name(path, root), []).append((node.lineno, kind))
    return found


def unguarded_platform_uses(root: Path) -> Dict[str, List[Finding]]:
    found: Dict[str, List[Finding]] = {}
    for path in _python_files(root):
        tree = _parsed(path)
        parents = _parents(tree)
        module_sets = _module_names(tree)
        for node, kind, spelled in _uses(tree, _docstrings(tree)):
            if not _guarded(node, kind, parents, module_sets):
                found.setdefault(_name(path, root), []).append((getattr(node, "lineno", 0), f"{kind.label} {spelled}"))
    return {name: sorted(findings) for name, findings in found.items()}


def malformed_requirements(root: Path) -> Dict[str, List[Finding]]:
    found: Dict[str, List[Finding]] = {}
    for path in _python_files(root):
        for node in ast.walk(_parsed(path)):
            if not isinstance(node, ast.Call) or not (_is_environment_marker(node) or _is_skip_unless(node)):
                continue
            names = _requirement_names(node)
            unknown = [name for name in names if name not in vocabulary.REQUIREMENTS]
            reason = next((keyword.value for keyword in node.keywords if keyword.arg == "reason"), None)
            problem = None
            if not names or len(names) != len(node.args):
                problem = "names must be string constants"
            elif unknown:
                problem = f"unknown {', '.join(unknown)}"
            elif not (isinstance(reason, ast.Constant) and isinstance(reason.value, str) and reason.value.strip()) \
                    and not isinstance(reason, (ast.JoinedStr, ast.Name)):
                problem = "no reason"
            if problem is not None:
                found.setdefault(_name(path, root), []).append((node.lineno, problem))
    return found


def counts(found: Dict[str, List[Finding]]) -> Dict[str, int]:
    return {name: len(findings) for name, findings in found.items()}


__all__ = [
    "Finding",
    "PLATFORM_READ",
    "counts",
    "hand_written_skips",
    "malformed_requirements",
    "unguarded_platform_uses",
]
